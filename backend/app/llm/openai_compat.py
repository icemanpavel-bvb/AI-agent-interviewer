"""Облачные модели через OpenAI-совместимый API (D-013): Groq, OpenRouter, Gemini, Mistral,
Cerebras, GitHub Models, OpenAI и GigaChat API.

POST {base_url}/chat/completions с ключом в заголовке Authorization. Только стандартная
библиотека. Прокси берётся из переменных окружения (HTTPS_PROXY), как и у urllib в целом.

JSON: сначала просим response_format {"type": "json_object"}; если сервис или модель его
не поддерживает (ошибка 400 про response_format), запоминаем и дальше полагаемся на промпт
(«Верни только JSON») и разбор в complete_json.

GigaChat API: ключ из личного кабинета — это «ключ авторизации», по нему раз в 30 минут
получаем токен доступа (OAuth, scope GIGACHAT_API_PERS для физлиц).

Ключи никогда не попадают в ответы API, журналы и сообщения об ошибках.
"""

from __future__ import annotations

import json
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import uuid

from app.llm.base import ChatResult, LLMUnavailable

GIGACHAT_OAUTH_URL = "https://ngw.devices.sberbank.ru:9443/api/v2/oauth"
# Повторы при 429 (лимит, часто временная перегрузка у бесплатных моделей): пауза в секундах
# перед каждой следующей попыткой; Retry-After от сервиса учитывается, но не дольше MAX_WAIT.
RATE_LIMIT_BACKOFF = (2.0,)  # одна короткая пауза: дальше выручает следующая модель (D-014)
MAX_WAIT = 15.0


class OpenAICompatProvider:
    def __init__(
        self,
        model: str,
        base_url: str,
        api_key: str,
        *,
        provider: str = "openai",
        temperature: float = 0.0,
        max_tokens: int = 4000,
        timeout: float = 60.0,
        json_mode: bool = True,
        ca_file: str | None = None,
        gigachat_scope: str = "GIGACHAT_API_PERS",
    ) -> None:
        self.model = model
        self.url = base_url.rstrip("/")
        self.provider = provider
        self._api_key = api_key
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.json_mode = json_mode
        self.reasoning = True
        self.gigachat_scope = gigachat_scope
        self._ssl = ssl.create_default_context(cafile=ca_file) if ca_file else None
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = threading.Lock()

    def __repr__(self) -> str:  # без ключа
        return f"OpenAICompatProvider({self.provider}, {self.model})"

    # ---------- запросы ----------

    def chat(
        self,
        messages: list[dict[str, str]],
        *,
        json_schema: dict | None = None,
        options: dict | None = None,
    ) -> ChatResult:
        body: dict = {
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": (options or {}).get("num_predict", self.max_tokens),
            "stream": False,
        }
        if json_schema is not None and self.json_mode:
            body["response_format"] = {"type": "json_object"}
        if self.provider == "openrouter" and self.reasoning:
            # Модели с «размышлением» (Nemotron и др.): думать коротко и не присылать рассуждения —
            # нам нужен только JSON. Модели без рассуждений этот параметр игнорируют.
            body["reasoning"] = {"effort": "low", "exclude": True}
        while True:  # необязательные параметры, которые сервис не принял, убираем по одному
            try:
                data = self._post_with_retry(body)
                break
            except _BadRequest as e:
                detail = e.detail.lower()
                if "response_format" in body and "response_format" in detail:
                    self.json_mode = False  # модель не умеет json_object — дальше без него
                    body.pop("response_format")
                elif "reasoning" in body and "reasoning" in detail:
                    self.reasoning = False
                    body.pop("reasoning")
                else:
                    raise LLMUnavailable(
                        f"{self._name}: запрос отклонён (400): {e.detail}"
                    ) from None
        choices = data.get("choices") or [{}]
        usage = data.get("usage") or {}
        return ChatResult(
            text=(choices[0].get("message") or {}).get("content") or "",
            prompt_tokens=usage.get("prompt_tokens"),
            output_tokens=usage.get("completion_tokens"),
        )

    def ping(self) -> tuple[bool, str]:
        """Проверка ключа без генерации: GET /models."""
        try:
            self._request("GET", "/models", None, timeout=10)
        except (_BadRequest, _RateLimited) as e:
            return False, f"{self._name}: {e.detail}"
        except LLMUnavailable as e:
            return False, str(e)
        return True, "ok"

    # ---------- внутреннее ----------

    @property
    def _name(self) -> str:
        return f"{self.provider} ({self.model})"

    def _post_with_retry(self, body: dict) -> dict:
        """POST /chat/completions; при 429 ждём и повторяем (D-013)."""
        for wait in (*RATE_LIMIT_BACKOFF, None):
            try:
                return self._request("POST", "/chat/completions", body)
            except _RateLimited as e:
                if wait is None:
                    raise LLMUnavailable(self._explain(429, e.detail)) from None
                time.sleep(min(e.retry_after or wait, MAX_WAIT))
        raise AssertionError("недостижимо")

    def _request(self, method: str, path: str, body: dict | None, timeout: float | None = None):
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        request = urllib.request.Request(
            f"{self.url}{path}",
            data=data,
            method=method,
            headers={
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Authorization": f"Bearer {self._bearer()}",
            },
        )
        try:
            with urllib.request.urlopen(
                request, timeout=timeout or self.timeout, context=self._ssl
            ) as response:
                return json.loads(response.read() or b"{}")
        except urllib.error.HTTPError as e:
            detail = self._hide(e.read().decode("utf-8", "replace")[:300])
            if e.code == 400:
                raise _BadRequest(detail) from None
            if e.code == 429:
                raise _RateLimited(detail, _retry_after(e.headers.get("Retry-After"))) from None
            if e.code == 401 and self.provider == "gigachat":
                self._token = None  # токен истёк раньше срока — получим новый при следующем ходе
            raise LLMUnavailable(self._explain(e.code, detail)) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError) as e:
            raise LLMUnavailable(f"{self._name}: нет связи с {self.url}: {e}") from None
        except json.JSONDecodeError as e:
            raise LLMUnavailable(f"{self._name}: ответ сервиса не JSON") from e

    def _explain(self, code: int, detail: str) -> str:
        if code in (401, 403):
            hint = (
                "ключ не принят или сервис недоступен из вашего региона"
                if code == 403
                else "ключ не принят — проверьте llm_keys.json"
            )
        elif code == 404:
            hint = "модель не найдена — проверьте её имя в llm_keys.json"
        elif code == 429:
            hint = (
                "модель перегружена или исчерпан лимит бесплатного тарифа — "
                "отправьте ответ ещё раз через минуту или выберите другую модель"
            )
        else:
            hint = "сервис временно недоступен"
        return f"{self._name}: {hint} (HTTP {code}). {detail}".strip()

    def _hide(self, text: str) -> str:
        return text.replace(self._api_key, "***") if self._api_key else text

    def _bearer(self) -> str:
        if self.provider != "gigachat":
            return self._api_key
        with self._token_lock:
            if self._token and time.time() < self._token_expires - 60:
                return self._token
            self._token, self._token_expires = self._gigachat_token()
            return self._token

    def _gigachat_token(self) -> tuple[str, float]:
        request = urllib.request.Request(
            GIGACHAT_OAUTH_URL,
            data=urllib.parse.urlencode({"scope": self.gigachat_scope}).encode(),
            method="POST",
            headers={
                "Content-Type": "application/x-www-form-urlencoded",
                "Accept": "application/json",
                "RqUID": str(uuid.uuid4()),
                "Authorization": f"Basic {self._api_key}",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=15, context=self._ssl) as response:
                data = json.loads(response.read())
        except urllib.error.HTTPError as e:
            raise LLMUnavailable(
                f"GigaChat: ключ авторизации не принят (HTTP {e.code}) — проверьте llm_keys.json"
            ) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError, ssl.SSLError) as e:
            raise LLMUnavailable(
                f"GigaChat: не удалось получить токен: {e}. Если ошибка сертификата — "
                "укажите ca_file с корневым сертификатом Минцифры (см. README)"
            ) from None
        expires = float(data.get("expires_at", 0))
        if expires > 1e12:  # миллисекунды
            expires /= 1000
        return data["access_token"], expires or time.time() + 1500


def _retry_after(value: str | None) -> float | None:
    try:
        return float(value) if value else None
    except ValueError:
        return None  # бывает дата вместо секунд — тогда своя пауза


class _RateLimited(Exception):
    def __init__(self, detail: str, retry_after: float | None) -> None:
        super().__init__(detail)
        self.detail = detail
        self.retry_after = retry_after


class _BadRequest(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail
