"""Фоновые проверки (раз в SWEEP_INTERVAL_SECONDS): напоминания по отложенным откликам (ФТ-08),
истёкшие ссылки (ФТ-02), повтор несформированных протоколов (Т-03). Обычный поток, без
внешних зависимостей; при нескольких процессах сервера дубли исключает dedupe_key уведомлений.
"""

from __future__ import annotations

import logging
import threading

log = logging.getLogger("app.jobs")


class Sweeper:
    def __init__(self, interval: int, job) -> None:
        self.interval = interval
        self.job = job
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        if self.interval <= 0:
            return
        self._thread = threading.Thread(target=self._run, name="sweeper", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                done = self.job()
                if any(done.values()):
                    log.info("фоновые проверки: %s", done)
            except Exception:  # фоновая задача не должна падать навсегда
                log.exception("фоновые проверки завершились ошибкой")

    def stop(self) -> None:
        self._stop.set()
