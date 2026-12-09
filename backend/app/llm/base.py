"""LLM Gateway: единый интерфейс к моделям и вызов с ответом строго по JSON-схеме.

Код синхронный: так проще в CLI и тестах; в FastAPI вызывается из обычных (def) эндпоинтов
или через run_in_threadpool. Внешних зависимостей нет — только pydantic.
"""

from __future__ import annotations

import json
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    """Модель так и не вернула корректный ответ."""


class LLMUnavailable(LLMError):
    """Модель недоступна (Ollama не запущена, нет модели, таймаут): ход нужно повторить позже."""


@dataclass
class ChatResult:
    text: str
    prompt_tokens: int | None = None
    cached_tokens: int | None = None
    output_tokens: int | None = None


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class LLMCall:
    """Запись журнала вызовов (без текста — в нём могут быть ПДн).

    НФТ-04: у каждой попытки анализа — успешной и неуспешной — свой trace_id, время запуска,
    модель, версия промпта и результат либо ошибка. Связь с откликом и версией сценария
    добавляет сессия (runner.trace_context).
    """

    purpose: str
    model: str
    prompt_version: str
    latency_ms: int
    valid_json: bool
    attempts: int
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    trace_id: str = field(default_factory=lambda: uuid.uuid4().hex)
    started_at: str = field(default_factory=_now)
    error: str = ""  # "" — успех; иначе категория и краткая причина, без текста ответов


class LLMProvider(Protocol):
    model: str

    def chat(
        self, messages: list[dict[str, str]], *, json_schema: dict | None = None
    ) -> ChatResult:
        """Один запрос к модели. json_schema — ограничить ответ этой схемой."""
        ...


def extract_json(text: str) -> str:
    """Вырезает JSON-объект из ответа (модели иногда оборачивают его в ```json ... ```)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise ValueError("в ответе нет JSON-объекта")
    return text[start : end + 1]


def complete_json(
    provider: LLMProvider,
    messages: list[dict[str, str]],
    schema: type[T],
    *,
    purpose: str,
    prompt_version: str,
    log: list[LLMCall] | None = None,
    retries: int = 2,
) -> T:
    """Вызов модели с ответом по схеме: разбор, проверка Pydantic, повтор с текстом ошибки.

    Если модель так и не вернула корректный JSON, а провайдер — цепочка моделей (у него есть
    advance()), тот же запрос уходит следующей модели (D-014).
    """
    started = time.monotonic()
    started_at = _now()
    prompt_tokens = output_tokens = None
    error = ""
    total = 0
    while True:
        try:
            parsed, attempts, error, prompt_tokens, output_tokens = _try_model(
                provider, messages, schema, retries
            )
        except LLMUnavailable as e:
            _log(
                log,
                purpose,
                provider,
                prompt_version,
                started,
                False,
                total + 1,
                None,
                None,
                started_at=started_at,
                error=f"unavailable: {str(e)[:200]}",
            )
            raise
        total += attempts
        if parsed is not None:
            _log(
                log,
                purpose,
                provider,
                prompt_version,
                started,
                True,
                total,
                prompt_tokens,
                output_tokens,
                started_at=started_at,
            )
            return parsed
        advance = getattr(provider, "advance", None)
        if not (advance and advance(f"{purpose}: не вернула корректный JSON")):
            break
    _log(
        log,
        purpose,
        provider,
        prompt_version,
        started,
        False,
        total,
        prompt_tokens,
        output_tokens,
        started_at=started_at,
        error=f"invalid_json: {error[:200]}",
    )
    raise LLMError(f"{purpose}: модель не вернула корректный JSON ({error})")


def _try_model(provider, messages, schema, retries):
    """До retries+1 попыток на текущей модели. Возвращает (результат или None, попыток, ошибка, токены)."""
    attempt_messages = list(messages)
    prompt_tokens = output_tokens = None
    error = ""
    for attempt in range(1, retries + 2):
        result = provider.chat(attempt_messages, json_schema=schema.model_json_schema())
        prompt_tokens, output_tokens = result.prompt_tokens, result.output_tokens
        try:
            parsed = schema.model_validate_json(extract_json(result.text))
        except (ValidationError, ValueError, json.JSONDecodeError) as e:
            error = str(e)[:300]
            # Испорченный ответ модели обратно не отправляем: он съедает контекст (4096 токенов),
            # а обрезанный JSON модель всё равно не допишет. Просим ответить заново и короче.
            truncated = "{" in result.text and not result.text.rstrip().endswith("}")
            hint = (
                "Предыдущий ответ оборвался. Ответь заново, цитаты делай короче."
                if truncated
                else f"Ответ не соответствует схеме: {error}. Верни только корректный JSON."
            )
            attempt_messages = [*messages, {"role": "user", "content": hint}]
            continue
        return parsed, attempt, "", prompt_tokens, output_tokens
    return None, retries + 1, error, prompt_tokens, output_tokens


def _log(
    log,
    purpose,
    provider,
    version,
    started,
    ok,
    attempts,
    p_tokens,
    o_tokens,
    *,
    started_at: str,
    error: str = "",
) -> None:
    if log is None:
        return
    log.append(
        LLMCall(
            started_at=started_at,
            error=error,
            purpose=purpose,
            model=getattr(provider, "model", "?"),
            prompt_version=version,
            latency_ms=int((time.monotonic() - started) * 1000),
            valid_json=ok,
            attempts=attempts,
            prompt_tokens=p_tokens,
            output_tokens=o_tokens,
        )
    )
