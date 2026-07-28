"""Очередь загрузок: несколько ссылок параллельно, с отменой и прогрессом."""

from __future__ import annotations

import itertools
import threading
import time
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from enum import Enum

from .config import Settings
from .downloader import DownloadResult, Progress, download
from .formats import normalize_quality
from .history import History


class JobStatus(str, Enum):
    QUEUED = "в очереди"
    RUNNING = "качается"
    PROCESSING = "обработка"
    DONE = "готово"
    ERROR = "ошибка"
    CANCELLED = "отменено"

    @property
    def is_final(self) -> bool:
        return self in (JobStatus.DONE, JobStatus.ERROR, JobStatus.CANCELLED)


@dataclass
class Job:
    id: int
    url: str
    quality: str
    playlist: bool = False
    playlist_items: str = ""
    status: JobStatus = JobStatus.QUEUED
    percent: float = 0.0
    speed: float | None = None
    eta: int | None = None
    title: str = ""
    filepath: str = ""
    error: str = ""
    created_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)

    @property
    def cancelled(self) -> bool:
        return self._cancel.is_set()

    def snapshot(self) -> "Job":
        """Копия без блокировок — для отдачи в UI."""
        return Job(
            id=self.id, url=self.url, quality=self.quality, playlist=self.playlist,
            playlist_items=self.playlist_items, status=self.status, percent=self.percent,
            speed=self.speed, eta=self.eta, title=self.title, filepath=self.filepath,
            error=self.error, created_at=self.created_at, finished_at=self.finished_at,
        )


class JobQueue:
    """Пул воркеров поверх ThreadPoolExecutor.

    Ссылки добавляются в любой момент, результаты пишутся в историю,
    состояние всех задач читается через jobs().
    """

    def __init__(self, settings: Settings, history: History | None = None):
        self.settings = settings
        self.history = history if history is not None else (History(settings=settings) if settings.keep_history else None)
        self._lock = threading.RLock()
        self._jobs: dict[int, Job] = {}
        self._futures: dict[int, Future] = {}
        self._ids = itertools.count(1)
        self._log: deque[str] = deque(maxlen=2000)
        self._pool = ThreadPoolExecutor(
            max_workers=max(1, settings.concurrency),
            thread_name_prefix="grabber",
        )
        self._closed = False

    # ------------------------------------------------------------------ #
    # постановка задач

    def add(
        self,
        url: str,
        quality: str | None = None,
        *,
        playlist: bool = False,
        playlist_items: str = "",
    ) -> Job:
        url = url.strip()
        if not url:
            raise ValueError("Пустая ссылка")
        if self._closed:
            raise RuntimeError("Очередь уже остановлена")

        job = Job(
            id=next(self._ids),
            url=url,
            quality=normalize_quality(quality or self.settings.quality),
            playlist=playlist,
            playlist_items=playlist_items,
        )
        with self._lock:
            self._jobs[job.id] = job
            self._futures[job.id] = self._pool.submit(self._run, job)
        return job

    def add_many(
        self,
        urls,
        quality: str | None = None,
        *,
        playlist: bool = False,
        playlist_items: str = "",
    ) -> list[Job]:
        return [
            self.add(u, quality, playlist=playlist, playlist_items=playlist_items)
            for u in _clean_urls(urls)
        ]

    # ------------------------------------------------------------------ #
    # управление

    def cancel(self, job_id: int) -> bool:
        with self._lock:
            job = self._jobs.get(job_id)
            future = self._futures.get(job_id)
        if job is None or job.status.is_final:
            return False
        job._cancel.set()
        # Если ещё не стартовала — снимаем сразу, воркер её даже не увидит.
        if future is not None and future.cancel():
            with self._lock:
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
        return True

    def cancel_all(self) -> int:
        with self._lock:
            ids = [j.id for j in self._jobs.values() if not j.status.is_final]
        return sum(1 for jid in ids if self.cancel(jid))

    def clear_finished(self) -> int:
        with self._lock:
            done = [jid for jid, j in self._jobs.items() if j.status.is_final]
            for jid in done:
                self._jobs.pop(jid, None)
                self._futures.pop(jid, None)
        return len(done)

    def shutdown(self, wait: bool = True) -> None:
        self._closed = True
        self.cancel_all()
        self._pool.shutdown(wait=wait, cancel_futures=True)

    # ------------------------------------------------------------------ #
    # чтение состояния

    def jobs(self) -> list[Job]:
        with self._lock:
            return [j.snapshot() for j in sorted(self._jobs.values(), key=lambda j: j.id)]

    def get(self, job_id: int) -> Job | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return job.snapshot() if job else None

    def drain_log(self) -> list[str]:
        """Забирает накопленные строки лога и очищает буфер."""
        with self._lock:
            lines = list(self._log)
            self._log.clear()
        return lines

    @property
    def active_count(self) -> int:
        with self._lock:
            return sum(1 for j in self._jobs.values() if not j.status.is_final)

    def wait(self, timeout: float | None = None) -> bool:
        """Ждёт завершения всех текущих задач. True — успели в таймаут."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while self.active_count:
            if deadline is not None and time.monotonic() > deadline:
                return False
            time.sleep(0.2)
        return True

    # ------------------------------------------------------------------ #
    # воркер

    def _run(self, job: Job) -> DownloadResult:
        if job.cancelled:
            with self._lock:
                job.status = JobStatus.CANCELLED
                job.finished_at = time.time()
            return DownloadResult(url=job.url, ok=False, error="Отменено до старта")

        with self._lock:
            job.status = JobStatus.RUNNING

        def on_progress(p: Progress) -> None:
            with self._lock:
                job.percent = p.percent
                job.speed = p.speed
                job.eta = p.eta
                if p.status == "processing":
                    job.status = JobStatus.PROCESSING
                elif p.status == "downloading":
                    job.status = JobStatus.RUNNING

        def on_log(line: str) -> None:
            with self._lock:
                self._log.append(f"[{job.id}] {line}")

        result = download(
            job.url,
            self.settings,
            quality=job.quality,
            playlist=job.playlist,
            playlist_items=job.playlist_items,
            on_progress=on_progress,
            on_log=on_log,
            should_cancel=job._cancel.is_set,
        )

        with self._lock:
            job.finished_at = time.time()
            job.title = result.title or job.title
            job.filepath = result.filepath
            if job.cancelled:
                job.status = JobStatus.CANCELLED
                job.error = "Отменено пользователем"
            elif result.ok:
                job.status = JobStatus.DONE
                job.percent = 100.0
            else:
                job.status = JobStatus.ERROR
                job.error = result.error

        if self.history is not None and not job.cancelled:
            try:
                self.history.record(result)
            except Exception:  # история не должна ронять загрузку
                pass
        return result


def _clean_urls(urls) -> list[str]:
    """Принимает список или многострочный текст, отдаёт чистые ссылки."""
    if isinstance(urls, str):
        urls = urls.splitlines()
    seen: list[str] = []
    for raw in urls:
        url = str(raw).strip().strip('"').strip("'")
        if url and not url.startswith("#") and url not in seen:
            seen.append(url)
    return seen
