"""Пресеты качества → селекторы форматов и постпроцессоры yt-dlp."""

from __future__ import annotations

from .config import Settings

# Пресеты видео: имя → максимальная высота (None = брать лучшее что есть)
VIDEO_PRESETS: dict[str, int | None] = {
    "best": None,
    "2160p": 2160,
    "1440p": 1440,
    "1080p": 1080,
    "720p": 720,
    "480p": 480,
    "360p": 360,
}

# Пресеты аудио: имя → (кодек для ffmpeg, качество)
AUDIO_PRESETS: dict[str, tuple[str, str]] = {
    "audio-mp3": ("mp3", "320"),
    "audio-m4a": ("m4a", "0"),
    "audio-opus": ("opus", "0"),
    "audio-flac": ("flac", "0"),
    "audio-wav": ("wav", "0"),
}

QUALITY_CHOICES: list[str] = list(VIDEO_PRESETS) + list(AUDIO_PRESETS)

DEFAULT_SPONSORBLOCK_CATEGORIES = ["sponsor", "selfpromo", "interaction"]


class UnknownQuality(ValueError):
    """Передан пресет, которого нет в списке."""


def is_audio_only(quality: str) -> bool:
    return quality in AUDIO_PRESETS


def normalize_quality(quality: str | None, fallback: str = "1080p") -> str:
    """Приводит пресет к каноническому виду. '1080', '1080P' → '1080p'."""
    if not quality:
        return fallback
    q = quality.strip().lower()
    if q in VIDEO_PRESETS or q in AUDIO_PRESETS:
        return q
    if q.isdigit() and f"{q}p" in VIDEO_PRESETS:
        return f"{q}p"
    if q in ("mp3", "m4a", "opus", "flac", "wav"):
        return f"audio-{q}"
    raise UnknownQuality(
        f"Неизвестный пресет качества: {quality!r}. Доступны: {', '.join(QUALITY_CHOICES)}"
    )


def build_format_selector(quality: str) -> str:
    """Строит строку -f для yt-dlp.

    Порядок попыток для видео: mp4+m4a → любые video+audio → готовый
    прогрессивный поток → вообще что угодно. Так мы не падаем на сайтах,
    где раздельных дорожек нет.
    """
    quality = normalize_quality(quality)

    if is_audio_only(quality):
        return "bestaudio/best"

    height = VIDEO_PRESETS[quality]
    if height is None:
        return "bestvideo*+bestaudio/best"

    h = f"[height<={height}]"
    return (
        f"bestvideo*{h}[ext=mp4]+bestaudio[ext=m4a]/"
        f"bestvideo*{h}+bestaudio/"
        f"best{h}/"
        f"bestvideo*+bestaudio/best"
    )


def build_postprocessors(quality: str, settings: Settings) -> list[dict]:
    """Собирает цепочку постпроцессоров под выбранный пресет."""
    quality = normalize_quality(quality)
    pps: list[dict] = []

    if is_audio_only(quality):
        codec, preferred_quality = AUDIO_PRESETS[quality]
        pp = {"key": "FFmpegExtractAudio", "preferredcodec": codec}
        if preferred_quality != "0":
            pp["preferredquality"] = preferred_quality
        pps.append(pp)
    else:
        if settings.embed_subs and (settings.write_subs or settings.write_auto_subs):
            pps.append({"key": "FFmpegEmbedSubtitle", "already_have_subtitle": False})

    if settings.sponsorblock:
        pps.append(
            {
                "key": "SponsorBlock",
                "categories": DEFAULT_SPONSORBLOCK_CATEGORIES,
                "when": "after_filter",
            }
        )
        pps.append(
            {
                "key": "ModifyChapters",
                "remove_sponsor_segments": DEFAULT_SPONSORBLOCK_CATEGORIES,
            }
        )

    if settings.embed_metadata:
        pps.append({"key": "FFmpegMetadata", "add_metadata": True, "add_chapters": True})

    if settings.embed_thumbnail:
        pps.append({"key": "EmbedThumbnail", "already_have_thumbnail": False})

    return pps


def build_ydl_opts(
    quality: str,
    settings: Settings,
    *,
    is_playlist: bool = False,
    extra: dict | None = None,
) -> dict:
    """Полный словарь опций для yt_dlp.YoutubeDL."""
    quality = normalize_quality(quality)
    settings.ensure_dirs()

    template = settings.playlist_template if is_playlist else settings.output_template
    opts: dict = {
        "format": build_format_selector(quality),
        "outtmpl": {"default": str(settings.output_path / template)},
        "postprocessors": build_postprocessors(quality, settings),
        "retries": settings.retries,
        "fragment_retries": settings.retries,
        "concurrent_fragment_downloads": max(1, settings.fragment_concurrency),
        "socket_timeout": settings.socket_timeout,
        # Для плейлиста «пропускать битые» — то что надо. Для одиночной ссылки
        # это только прячет причину: yt-dlp вернёт None вместо внятной ошибки.
        "ignoreerrors": settings.ignore_errors and is_playlist,
        "noprogress": True,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": not is_playlist,
        "windowsfilenames": True,
        "restrictfilenames": False,
        "trim_file_name": 200,
        "overwrites": False,
        "continuedl": True,
    }

    if not is_audio_only(quality):
        opts["merge_output_format"] = settings.merge_format

    # Обложку надо сначала скачать, иначе EmbedThumbnail нечего вшивать.
    if settings.embed_thumbnail or settings.write_thumbnail:
        opts["writethumbnail"] = True

    if settings.write_subs or settings.write_auto_subs:
        opts["writesubtitles"] = settings.write_subs
        opts["writeautomaticsub"] = settings.write_auto_subs
        opts["subtitleslangs"] = [s.strip() for s in settings.sub_langs.split(",") if s.strip()]

    if settings.rate_limit:
        opts["ratelimit"] = _parse_rate(settings.rate_limit)
    if settings.proxy:
        opts["proxy"] = settings.proxy
    if settings.cookies_file:
        opts["cookiefile"] = settings.cookies_file
    if settings.cookies_from_browser:
        opts["cookiesfrombrowser"] = (settings.cookies_from_browser,)
    if settings.use_archive:
        opts["download_archive"] = str(settings.archive_path)

    ffmpeg = settings.resolved_ffmpeg()
    if ffmpeg:
        opts["ffmpeg_location"] = ffmpeg

    if extra:
        opts.update(extra)
    return opts


def _parse_rate(value: str) -> int | None:
    """'2M' → 2097152, '500K' → 512000, '1024' → 1024."""
    value = value.strip().upper().rstrip("B")
    if not value:
        return None
    multipliers = {"K": 1024, "M": 1024**2, "G": 1024**3}
    if value[-1] in multipliers:
        try:
            return int(float(value[:-1]) * multipliers[value[-1]])
        except ValueError:
            return None
    try:
        return int(float(value))
    except ValueError:
        return None
