"""LLM-шаг: короткий уточняющий вопрос по недостающим пунктам (или пояснение вопроса).

В промпт уходит только начало ответа (а не весь ответ) — так шаг быстрый даже после
длинного ответа. Если модель не ответила или реплика не прошла проверку (оценки,
пересказ эталона, слишком длинная) — используется запасная фраза без подсказок.
"""

from __future__ import annotations

import re

from pydantic import BaseModel

from app.interview.guardrails import output_is_safe
from app.llm.base import LLMCall, LLMError, LLMProvider, complete_json
from app.llm.prompts import load_prompt, render
from app.reporting.validators import hint_terms
from app.schemas.scenario import Question

PROMPT_VERSION = "v5"
MAX_WORDS = 40
RESUME_CHARS = 1200
EXCERPT_CHARS = 400

FALLBACK = "Можете дополнить ответ? Раскрыто ещё не всё, о чём спрашивает вопрос."

# Правила для двух режимов (D-010): в проверке знаний нельзя называть недостающий факт —
# это подсказка; в собеседовании «правильного ответа» нет, тему можно назвать прямо.
MODE_RULES = {
    "knowledge": (
        "- Это проверка знаний. НЕ называй недостающий факт, термин или формулу — иначе ты подскажешь "
        "ответ. Спроси, как человек понимает этот аспект темы.\n"
        "  Плохо: «Упомянуто ли в ответе, что кросс-валидация делит данные на k частей?» — подсказка "
        "и третье лицо.\n"
        "  Плохо: «Вы знаете, что итоговая оценка — это произведение двух величин?» — подсказка.\n"
        "  Хорошо: «Как именно при кросс-валидации данные используются для обучения и проверки?»"
    ),
    "interview": (
        "- Это собеседование: можно прямо назвать, о чём рассказать подробнее "
        "(сроки, роль, инструменты, результат).\n"
        "  Плохо: «Упомянуто ли в ответе, какую роль вы играли в проекте?» — третье лицо.\n"
        "  Хорошо: «Расскажите, пожалуйста, что в этом проекте вы делали лично и каким был результат?»"
    ),
}

# Наводящая форма: о человеке в третьем лице («Упомянуто ли в ответе…») или вопрос «да/нет»
# с готовым ответом внутри («Упомянули ли вы, что…», «Знаете ли вы, что…») — D-010, D-012.
_LEADING = re.compile(
    r"^\s*(упомянут\w*|указан\w*|есть ли в ответе|в ответе)"
    r"|\b(упомян|указ|назв|отмет|учл|учит|знает)\w*\s+ли\b"
    r"|\bли\s+вы\b[^?]*\bчто\b",
    re.IGNORECASE,
)


def fallback_text(missing: list[str], *, reveal_topics: bool) -> str:
    """Запасное уточнение. В собеседовании можно назвать, о чём рассказать (это не подсказка ответа);
    в проверке знаний темы пунктов не называем — они часто содержат сам ответ."""
    if reveal_topics and missing:
        topics = " и ".join(m.split(";")[0].strip() for m in missing[:2])
        return f"Уточните, пожалуйста: {topics}?"
    if missing:
        n = len(missing)
        word = "аспект" if n == 1 else "аспекта" if n < 5 else "аспектов"
        return f"Можете дополнить ответ? Пока не раскрыт{'о' if n > 1 else ''} ещё {n} {word} вопроса — перечитайте его формулировку."
    return FALLBACK


class FollowupOutput(BaseModel):
    question: str


def make_followup(
    provider: LLMProvider,
    question: Question,
    answers: list[str],
    missing: list[str],
    *,
    reveal_topics: bool = False,
    log: list[LLMCall] | None = None,
    resume: str = "",
) -> str:
    prompt = load_prompt("followup", PROMPT_VERSION)
    excerpt = " ".join("\n".join(answers).split())[:EXCERPT_CHARS]
    user = render(
        prompt.user,
        question=question.text,
        answer_excerpt=excerpt or "—",
        missing="\n".join(f"- {m}" for m in missing),
        # ФТ-03: уточнение может опереться на резюме; только в собеседовании.
        resume=" ".join(resume.split())[:RESUME_CHARS] if reveal_topics and resume else "—",
    )
    system = render(
        prompt.system, mode_rules=MODE_RULES["interview" if reveal_topics else "knowledge"]
    )
    messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
    fallback = fallback_text(missing, reveal_topics=reveal_topics)
    for attempt in range(2):
        try:
            text = complete_json(
                provider,
                messages,
                FollowupOutput,
                purpose="followup",
                prompt_version=prompt.tag,
                log=log,
            ).question.strip()
        except LLMError:
            return fallback
        problem = _problem(text, question, answers, missing, reveal_topics)
        if not problem:
            return text
        if attempt == 0 and problem.startswith("—"):
            # Одна повторная попытка с объяснением, что не так (D-012); дальше — заготовка.
            messages = [
                *messages,
                {
                    "role": "user",
                    "content": f"Не подходит: {problem[1:].strip()} Задай другой вопрос.",
                },
            ]
            continue
        return fallback
    return fallback


def _problem(
    text: str, question: Question, answers: list[str], missing: list[str], reveal_topics: bool
) -> str:
    """Что не так с уточнением; пустая строка — подходит. «—» в начале — можно попросить переписать."""
    if len(text.split()) > MAX_WORDS or "?" not in text:
        return "format"
    if not output_is_safe(text, question.reference_answer, question.text):
        return "unsafe"
    if _LEADING.search(text):
        return "— вопрос с готовым ответом («Упомянули ли вы, что…»). Спроси открыто: «Как…», «Почему…», «Что…»."
    if not reveal_topics:
        terms = hint_terms(text, missing, question.text, " ".join(answers))
        if terms:
            return f"— это подсказка, человек ещё не называл: {', '.join(sorted(terms))}. Не называй эти слова."
    return ""
