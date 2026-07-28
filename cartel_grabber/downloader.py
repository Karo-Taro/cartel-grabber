"""Движок загрузки: одна ссылка → один файл (или один плейлист)."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .config import Settings
from .formats import build_ydl_opts, normalize_quality


class DownloadCancelled(Exception):
    """Пользователь отменил загрузку — пробрасывается из progress-хука."""


@dataclass
class Progress:
    """Снимок состояния загрузки в конкретный момент."""

    status: str = "queued"  # queued | downloading | processing | finished | error
    percent: float = 0.0
    downloaded_bytes: int = 0
    total_bytes: int | None = None
    speed: float | None = None
    eta: int | None = None
    filename: str = ""
    fragment: str = ""


@dataclass
class DownloadResult:
    url: str
    ok: bool
    title: str = ""
    filepath: str = ""
    filesize: int = 0
    quality: str = ""
    extractor: str = ""
    error: str = ""
    elapsed: float = 0.0
    files: list[str] = field(default_factory=list)


ProgressCallback = Callable[[Progress], None]
LogCallback = Callable[[str], None]


def download(
    url: str,
    settings: Settings,
    *,
    quality: str | None = None,
    playlist: bool = False,
    playlist_items: str = "",
    on_progress: ProgressCallback | None = None,
    on_log: LogCallback | None = None,
    should_cancel: Callable[[], bool] | None = None,
) -> DownloadResult:
    """Скачивает ссылку и возвращает результат.

    Исключения yt-dlp не пробрасываются наружу — они превращаются в
    DownloadResult(ok=False, error=...), чтобы очередь не падала целиком.
    """
    from yt_dlp import YoutubeDL
    from yt_dlp.utils import DownloadError

    quality = normalize_quality(quality or settings.quality)
    started = time.monotonic()
    progress = Progress()

    def emit(p: Progress) -> None:
        if on_progress:
            on_progress(p)

    last_error: list[str] = []

    def log(message: str) -> None:
        if message.startswith(("✖", "⚠")):
            last_error.append(message.lstrip("✖⚠ "))
        if on_log:
            on_log(message)

    def progress_hook(d: dict) -> None:
        if should_cancel and should_cancel():
            raise DownloadCancelled(url)

        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes") or 0
            progress.status = "downloading"
            progress.downloaded_bytes = done
            progress.total_bytes = total
            progress.percent = round(done / total * 100, 1) if total else 0.0
            progress.speed = d.get("speed")
            progress.eta = d.get("eta")
            progress.filename = d.get("filename") or progress.filename
            frag_i, frag_n = d.get("fragment_index"), d.get("fragment_count")
            progress.fragment = f"{frag_i}/{frag_n}" if frag_i and frag_n else ""
            emit(progress)
        elif status == "finished":
            progress.status = "processing"
            progress.percent = 100.0
            progress.filename = d.get("filename") or progress.filename
            emit(progress)

    def postprocessor_hook(d: dict) -> None:
        if d.get("status") == "started":
            log(f"ffmpeg: {d.get('postprocessor', '')}")

    opts = build_ydl_opts(
        quality,
        settings,
        is_playlist=playlist,
        extra={
            "progress_hooks": [progress_hook],
            "postprocessor_hooks": [postprocessor_hook],
            "logger": _YdlLogger(log),
        },
    )
    if playlist and playlist_items:
        opts["playlist_items"] = playlist_items

    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadCancelled:
        progress.status = "error"
        emit(progress)
        return DownloadResult(url=url, ok=False, quality=quality, error="Отменено пользователем",
                              elapsed=time.monotonic() - started)
    except DownloadError as exc:
        progress.status = "error"
        emit(progress)
        return DownloadResult(url=url, ok=False, quality=quality, error=_clean_error(str(exc)),
                              elapsed=time.monotonic() - started)
    except Exception as exc:  # сеть, права на файл, битый ffmpeg — что угодно
        progress.status = "error"
        emit(progress)
        return DownloadResult(url=url, ok=False, quality=quality, error=f"{type(exc).__name__}: {exc}",
                              elapsed=time.monotonic() - started)

    if info is None:
        reason = last_error[-1] if last_error else "ссылка недоступна или удалена"
        return DownloadResult(url=url, ok=False, quality=quality,
                              error=_clean_error(reason),
                              elapsed=time.monotonic() - started)

    files = _collect_files(info)
    primary = files[0] if files else ""
    size = Path(primary).stat().st_size if primary and Path(primary).exists() else 0

    progress.status = "finished"
    progress.percent = 100.0
    emit(progress)

    return DownloadResult(
        url=url,
        ok=True,
        title=info.get("title") or "",
        filepath=primary,
        filesize=size,
        quality=quality,
        extractor=info.get("extractor_key") or "",
        elapsed=time.monotonic() - started,
        files=files,
    )


def _collect_files(info: dict) -> list[str]:
    """Достаёт итоговые пути из info-dict (плоско, включая плейлисты)."""
    files: list[str] = []

    def walk(node: dict) -> None:
        for entry in node.get("entries") or []:
            if isinstance(entry, dict):
                walk(entry)
        for req in node.get("requested_downloads") or []:
            path = req.get("filepath") or req.get("_filename")
            if path and path not in files:
                files.append(path)

    walk(info)
    return files


def _clean_error(message: str) -> str:
    """Убирает шумный префикс yt-dlp из текста ошибки."""
    for prefix in ("ERROR: ", "\x1b[0;31mERROR:\x1b[0m "):
        if message.startswith(prefix):
            message = message[len(prefix):]
    return message.strip()


class _YdlLogger:
    """Переадресует вывод yt-dlp в наш колбэк."""

    def __init__(self, sink: LogCallback):
        self._sink = sink

    def debug(self, msg: str) -> None:
        if msg.startswith("[debug] "):
            return
        self._sink(msg)

    def info(self, msg: str) -> None:
        self._sink(msg)

    def warning(self, msg: str) -> None:
        self._sink(f"⚠ {msg}")

    def error(self, msg: str) -> None:
        self._sink(f"✖ {msg}")
