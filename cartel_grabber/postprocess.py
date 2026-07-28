"""Обёртки над ffmpeg/ffprobe для операций поверх уже скачанного файла."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

from .config import Settings

CREATE_NO_WINDOW = 0x08000000  # чтобы на Windows не мигало консолью


class FfmpegMissing(RuntimeError):
    """ffmpeg не найден ни в настройках, ни в PATH."""


def _binary(name: str, settings: Settings | None = None) -> str:
    settings = settings or Settings()
    location = settings.resolved_ffmpeg()
    if location:
        for filename in (f"{name}.exe", name):
            candidate = Path(location) / filename
            if candidate.exists():
                return str(candidate)
    found = shutil.which(name)
    if not found:
        raise FfmpegMissing(
            f"{name} не найден. Установи ffmpeg и добавь в PATH "
            f"или укажи путь в настройках (ffmpeg_location)."
        )
    return found


def _run(args: list[str]) -> subprocess.CompletedProcess:
    kwargs: dict = {"capture_output": True, "text": True, "encoding": "utf-8", "errors": "replace"}
    if hasattr(subprocess, "CREATE_NO_WINDOW"):
        kwargs["creationflags"] = CREATE_NO_WINDOW
    result = subprocess.run(args, **kwargs)
    if result.returncode != 0:
        tail = (result.stderr or "").strip().splitlines()[-5:]
        raise RuntimeError("ffmpeg завершился с ошибкой:\n" + "\n".join(tail))
    return result


def media_info(path: str | Path, settings: Settings | None = None) -> dict:
    """ffprobe → словарь с format и streams."""
    args = [
        _binary("ffprobe", settings),
        "-v", "quiet",
        "-print_format", "json",
        "-show_format", "-show_streams",
        str(path),
    ]
    result = _run(args)
    return json.loads(result.stdout or "{}")


def duration(path: str | Path, settings: Settings | None = None) -> float:
    info = media_info(path, settings)
    try:
        return float(info.get("format", {}).get("duration", 0.0))
    except (TypeError, ValueError):
        return 0.0


def remux(src: str | Path, dst: str | Path, settings: Settings | None = None) -> Path:
    """Меняет контейнер без перекодирования (mkv → mp4 и т.п.)."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run([
        _binary("ffmpeg", settings), "-y", "-i", str(src),
        "-c", "copy", "-movflags", "+faststart", str(dst),
    ])
    return dst


def extract_audio(
    src: str | Path,
    dst: str | Path,
    *,
    codec: str = "mp3",
    bitrate: str = "320k",
    settings: Settings | None = None,
) -> Path:
    """Вытаскивает звуковую дорожку в отдельный файл."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    args = [_binary("ffmpeg", settings), "-y", "-i", str(src), "-vn"]
    if codec in ("flac", "wav"):
        args += ["-c:a", "flac" if codec == "flac" else "pcm_s16le"]
    else:
        args += ["-c:a", {"mp3": "libmp3lame", "m4a": "aac", "opus": "libopus"}.get(codec, codec),
                 "-b:a", bitrate]
    args.append(str(dst))
    _run(args)
    return dst


def trim(
    src: str | Path,
    dst: str | Path,
    *,
    start: float = 0.0,
    end: float | None = None,
    reencode: bool = False,
    settings: Settings | None = None,
) -> Path:
    """Вырезает отрезок. reencode=False — быстро, но режет по ключевым кадрам."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    args = [_binary("ffmpeg", settings), "-y", "-ss", str(start)]
    if end is not None:
        args += ["-to", str(end)]
    args += ["-i", str(src)]
    args += ["-c:v", "libx264", "-crf", "18", "-c:a", "aac"] if reencode else ["-c", "copy"]
    args.append(str(dst))
    _run(args)
    return dst


def thumbnail(
    src: str | Path,
    dst: str | Path,
    *,
    at: float = 1.0,
    settings: Settings | None = None,
) -> Path:
    """Снимает один кадр в картинку."""
    dst = Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    _run([
        _binary("ffmpeg", settings), "-y", "-ss", str(at), "-i", str(src),
        "-frames:v", "1", "-q:v", "2", str(dst),
    ])
    return dst
