"""Разбор ссылки без скачивания: метаданные, список форматов, плейлисты."""

from __future__ import annotations

from dataclasses import dataclass, field

from .config import Settings


@dataclass
class FormatRow:
    """Одна строка таблицы форматов."""

    format_id: str
    ext: str
    resolution: str
    fps: float | None
    vcodec: str
    acodec: str
    filesize: int | None
    tbr: float | None
    note: str

    @property
    def kind(self) -> str:
        if self.vcodec != "none" and self.acodec != "none":
            return "video+audio"
        if self.vcodec != "none":
            return "video"
        if self.acodec != "none":
            return "audio"
        return "?"

    @property
    def size_human(self) -> str:
        return human_size(self.filesize)


@dataclass
class MediaInfo:
    """Нормализованный результат разбора ссылки."""

    url: str
    video_id: str = ""
    title: str = ""
    uploader: str = ""
    duration: float | None = None
    thumbnail: str = ""
    extractor: str = ""
    webpage_url: str = ""
    is_live: bool = False
    is_playlist: bool = False
    playlist_count: int = 0
    entries: list["MediaInfo"] = field(default_factory=list)
    formats: list[FormatRow] = field(default_factory=list)

    @property
    def duration_human(self) -> str:
        return human_duration(self.duration)

    def best_video_formats(self) -> list[FormatRow]:
        rows = [f for f in self.formats if f.vcodec != "none"]
        return sorted(rows, key=lambda f: (_height_of(f.resolution), f.tbr or 0), reverse=True)

    def best_audio_formats(self) -> list[FormatRow]:
        rows = [f for f in self.formats if f.vcodec == "none" and f.acodec != "none"]
        return sorted(rows, key=lambda f: f.tbr or 0, reverse=True)


def probe(url: str, settings: Settings | None = None, *, flat_playlist: bool = True) -> MediaInfo:
    """Достаёт информацию по ссылке, ничего не скачивая.

    flat_playlist=True — для плейлистов возвращает только список записей без
    похода в каждое видео (быстро). False — полный разбор каждой записи.
    """
    from yt_dlp import YoutubeDL

    settings = settings or Settings()
    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "noprogress": True,
        "socket_timeout": settings.socket_timeout,
        "extract_flat": "in_playlist" if flat_playlist else False,
    }
    if settings.proxy:
        opts["proxy"] = settings.proxy
    if settings.cookies_file:
        opts["cookiefile"] = settings.cookies_file
    if settings.cookies_from_browser:
        opts["cookiesfrombrowser"] = (settings.cookies_from_browser,)

    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)

    if info is None:
        raise RuntimeError(f"Не удалось разобрать ссылку: {url}")
    return _to_media_info(info, url)


def _to_media_info(info: dict, url: str) -> MediaInfo:
    entries = info.get("entries")
    if entries is not None:
        children = [
            _to_media_info(e, e.get("webpage_url") or e.get("url") or url)
            for e in entries
            if isinstance(e, dict)
        ]
        return MediaInfo(
            url=url,
            video_id=str(info.get("id") or ""),
            title=info.get("title") or "Плейлист",
            uploader=info.get("uploader") or info.get("channel") or "",
            extractor=info.get("extractor_key") or "",
            webpage_url=info.get("webpage_url") or url,
            is_playlist=True,
            playlist_count=info.get("playlist_count") or len(children),
            entries=children,
        )

    return MediaInfo(
        url=url,
        video_id=str(info.get("id") or ""),
        title=info.get("title") or "",
        uploader=info.get("uploader") or info.get("channel") or "",
        duration=info.get("duration"),
        thumbnail=info.get("thumbnail") or "",
        extractor=info.get("extractor_key") or "",
        webpage_url=info.get("webpage_url") or url,
        is_live=bool(info.get("is_live")),
        formats=[_to_format_row(f) for f in (info.get("formats") or []) if isinstance(f, dict)],
    )


def _to_format_row(f: dict) -> FormatRow:
    width, height = f.get("width"), f.get("height")
    resolution = f.get("resolution") or (f"{width}x{height}" if width and height else "audio only")
    return FormatRow(
        format_id=str(f.get("format_id") or ""),
        ext=f.get("ext") or "",
        resolution=resolution,
        fps=f.get("fps"),
        vcodec=f.get("vcodec") or "none",
        acodec=f.get("acodec") or "none",
        filesize=f.get("filesize") or f.get("filesize_approx"),
        tbr=f.get("tbr"),
        note=f.get("format_note") or "",
    )


def _height_of(resolution: str) -> int:
    if "x" in resolution:
        try:
            return int(resolution.split("x")[-1])
        except ValueError:
            return 0
    return 0


def human_size(num: int | float | None) -> str:
    if not num:
        return "—"
    value = float(num)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024 or unit == "TB":
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} B"
        value /= 1024
    return f"{value:.1f} TB"


def human_duration(seconds: float | None) -> str:
    if not seconds:
        return "—"
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def human_speed(bytes_per_sec: float | None) -> str:
    if not bytes_per_sec:
        return "—"
    return f"{human_size(bytes_per_sec)}/s"
