"""Фоновые задачи для GUI — всё, что ходит в сеть, уезжает из потока интерфейса."""

from __future__ import annotations

from PySide6.QtCore import QObject, QRunnable, Signal

from ..config import Settings
from ..probe import MediaInfo, probe


class ProbeSignals(QObject):
    done = Signal(object)  # MediaInfo
    failed = Signal(str)


class ProbeTask(QRunnable):
    """Разбор ссылки без скачивания."""

    def __init__(self, url: str, settings: Settings):
        super().__init__()
        self.url = url
        self.settings = settings
        self.signals = ProbeSignals()

    def run(self) -> None:  # noqa: D102 — вызывается пулом
        try:
            info: MediaInfo = probe(self.url, self.settings)
        except Exception as exc:
            self.signals.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.signals.done.emit(info)
