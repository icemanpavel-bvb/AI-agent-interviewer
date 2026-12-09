"""PDF-версия протокола (ФТ-05). Строится из того же словаря, что и JSON.

В PDF печатаются версия протокола и content_hash — по ним видно, что PDF и JSON одной версии.
Шрифт DejaVu лежит в app/reporting/fonts (кириллица, свободная лицензия): так PDF собирается
одинаково на Linux, macOS и Windows без системных шрифтов.
"""

from __future__ import annotations

from pathlib import Path

from fpdf import FPDF

FONTS = Path(__file__).parent / "fonts"

ENDED_BY = {
    "complete": "раскрыт",
    "followup_limit": "лимит уточнений",
    "question_limit": "лимит 20 вопросов на интервью",
    "dont_know": "«не знаю»",
    "off_topic": "ответы не по теме",
    "stopped": "интервью прервано",
    "llm_failed": "сбой модели — нужна ручная проверка",
    "not_asked": "не задан",
}
PROBE = {"covered": "есть", "partial": "частично", "missing": "нет", "unknown": "—"}


class _PDF(FPDF):
    def __init__(self, footer_text: str) -> None:
        super().__init__(format="A4")
        self.footer_text = footer_text
        self.add_font("DejaVu", "", str(FONTS / "DejaVuSans.ttf"))
        self.add_font("DejaVu", "B", str(FONTS / "DejaVuSans-Bold.ttf"))
        self.set_auto_page_break(True, margin=18)
        self.set_margins(16, 16, 16)

    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("DejaVu", "", 7)
        self.set_text_color(120)
        self.cell(0, 5, f"{self.footer_text} · стр. {self.page_no()}", align="C")
        self.set_text_color(0)


def protocol_pdf(protocol: dict, *, compress: bool = True) -> bytes:
    sc = protocol["scenario"]
    version, digest = protocol.get("protocol_version", 1), protocol.get("content_hash", "")
    pdf = _PDF(f"Протокол v{version} · {digest[:16]}")
    pdf.set_compression(compress)
    pdf.set_title(f"Протокол интервью — {sc['title']}")
    pdf.set_subject(f"version={version}; sha256={digest}")
    pdf.add_page()
    w = pdf.epw

    def h(text: str, size: int = 13) -> None:
        pdf.ln(2)
        pdf.set_font("DejaVu", "B", size)
        pdf.multi_cell(w, 6, text)
        pdf.set_font("DejaVu", "", 10)

    def p(text: str, size: int = 10, gray: bool = False) -> None:
        pdf.set_font("DejaVu", "", size)
        if gray:
            pdf.set_text_color(90)
        pdf.multi_cell(w, 5, text)
        pdf.set_text_color(0)

    h(f"Протокол интервью: {sc['title']}", 15)
    ctx = protocol.get("context") or {}
    meta = [
        f"Версия протокола: {version}; контрольная сумма SHA-256: {digest}",
        f"Сценарий: {sc['id']}, версия {sc.get('version') or '—'}",
        f"Интервью: {protocol.get('started_at') or '—'} — {protocol.get('finished_at') or '—'}"
        + (" (прервано досрочно)" if protocol.get("stopped_early") else ""),
    ]
    if ctx.get("candidate"):
        meta.insert(0, f"Кандидат: {ctx['candidate']}; вакансия: {ctx.get('vacancy', '—')}")
    consent = protocol.get("consent") or {}
    if consent.get("status"):
        meta.append(f"Согласие кандидата: {consent['status']} ({consent.get('at')})")
    for line in meta:
        p(line, 9, gray=True)
    p("Оценка предварительная: её проверяет рекрутер; решение принимает только он.", 9, gray=True)

    scores = protocol.get("scores") or []
    if scores:
        h("Предварительная оценка по критериям")
        for s in scores:
            scale = "/".join(s.get("scale") or []) or "—"
            value = s["score"] if s.get("score") is not None else "—"
            pdf.set_font("DejaVu", "B", 10)
            pdf.multi_cell(
                w,
                5,
                f"{s['name']} (вес {s.get('weight', 0)}%): {value} "
                f"по шкале {scale} — {s.get('status_label', s['status'])}",
            )
            if s.get("justification"):
                p(f"Обоснование: {s['justification']}")
            for q in s.get("quotes") or []:
                p(f"«{q}»", 9, gray=True)
            if s.get("note"):
                p(s["note"], 9, gray=True)
            pdf.ln(1)

    corrections = protocol.get("corrections") or []
    if corrections:
        h("История исправлений")
        for c in corrections:
            p(
                f"{c['at']} · {c['author']}: {c['criterion_id']} {c.get('old_score')} → "
                f"{c.get('new_score')}. Причина: {c['reason']}",
                9,
            )

    h("Вопросы и ответы")
    for i, q in enumerate(protocol.get("questions") or [], 1):
        if not q.get("asked"):
            continue
        pdf.set_font("DejaVu", "B", 10)
        pdf.multi_cell(w, 5, f"{i}. {q['text']}")
        for a in q.get("answers") or []:
            p(f"Ответ: {a}")
        for pr in q.get("probes") or []:
            quote = f" — «{pr['quote']}»" if pr.get("quote") else ""
            p(f"• {pr['text']}: {PROBE.get(pr['status'], pr['status'])}{quote}", 9, gray=True)
        p(
            f"Итог вопроса: {ENDED_BY.get(q.get('ended_by'), q.get('ended_by') or '—')}"
            + ("; нужна ручная проверка" if q.get("needs_manual_check") else ""),
            9,
            gray=True,
        )
        pdf.ln(1)

    llm = protocol.get("llm") or {}
    h("Параметры анализа", 11)
    p(
        f"Модель: {llm.get('model', '—')}; вызовов: {llm.get('calls', 0)}; "
        f"идентификаторы трассировки — в JSON-версии протокола.",
        9,
        gray=True,
    )
    return bytes(pdf.output())
