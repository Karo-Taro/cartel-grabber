"""Настройки приложения: загрузка, сохранение, значения по умолчанию."""

from __future__ import annotations

import json
import os
import shutil
from dataclasses import asdict, dataclass, fields
from pathlib import Path

APP_NAME = "cartel_grabber"


def _default_config_dir() -> Path:
    env = os.environ.get("CARTEL_GRABBER_HOME")
    if env:
        return Path(env)
    base = os.environ.get("APPDATA") or os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base) / APP_NAME
    return Path.home() / f".{APP_NAME}"


def _default_output_dir() -> Path:
    env = os.environ.get("CARTEL_GRABBER_OUTPUT")
    if env:
        return Path(env)
    downloads = Path.home() / "Downloads"
    if downloads.is_dir():
        return downloads / "CartelGrabber"
    return Path.home() / "CartelGrabber"


CONFIG_DIR = _default_config_dir()
CONFIG_PATH = CONFIG_DIR / "config.json"


@dataclass
class Settings:
    """Всё, что влияет на поведение загрузчика."""

    # --- куда и как складывать ---
    output_dir: str = str(_default_output_dir())
    output_template: str = "%(title).180B [%(id)s].%(ext)s"
    playlist_template: str = "%(playlist_title).120B/%(playlist_index)03d - %(title).150B [%(id)s].%(ext)s"

    # --- качество ---
    quality: str = "1080p"
    merge_format: str = "mp4"

    # --- сеть ---
    concurrency: int = 2
    fragment_concurrency: int = 4
    retries: int = 10
    rate_limit: str = ""  # например "2M" — пусто значит без ограничения
    proxy: str = ""
    socket_timeout: int = 30

    # --- доступ к приватному контенту ---
    cookies_from_browser: str = ""  # chrome | firefox | edge | brave | opera | vivaldi
    cookies_file: str = ""

    # --- дополнительные дорожки ---
    write_subs: bool = False
    write_auto_subs: bool = False
    sub_langs: str = "ru,en"
    embed_subs: bool = False
    embed_thumbnail: bool = True
    embed_metadata: bool = True
    write_thumbnail: bool = False
    sponsorblock: bool = False

    # --- прочее ---
    ffmpeg_location: str = ""
    use_archive: bool = False
    ignore_errors: bool = True
    keep_history: bool = True

    # ------------------------------------------------------------------ #

    @property
    def output_path(self) -> Path:
        return Path(self.output_dir).expanduser()

    @property
    def archive_path(self) -> Path:
        return CONFIG_DIR / "archive.txt"

    @property
    def history_path(self) -> Path:
        return CONFIG_DIR / "history.db"

    def ensure_dirs(self) -> None:
        self.output_path.mkdir(parents=True, exist_ok=True)
        CONFIG_DIR.mkdir(parents=True, exist_ok=True)

    def resolved_ffmpeg(self) -> str:
        """Путь к ffmpeg: из настроек, иначе из PATH, иначе пусто."""
        if self.ffmpeg_location and Path(self.ffmpeg_location).exists():
            return self.ffmpeg_location
        found = shutil.which("ffmpeg")
        return str(Path(found).parent) if found else ""

    def to_dict(self) -> dict:
        return asdict(self)

    # ------------------------------------------------------------------ #

    @classmethod
    def load(cls, path: Path | None = None) -> "Settings":
        path = path or CONFIG_PATH
        if not path.exists():
            return cls()
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return cls()
        known = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in raw.items() if k in known})

    def save(self, path: Path | None = None) -> Path:
        path = path or CONFIG_PATH
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(self.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        return path

    def replace(self, **kwargs) -> "Settings":
        """Копия настроек с изменёнными полями (пустые значения игнорируются)."""
        known = {f.name for f in fields(self)}
        data = self.to_dict()
        for key, value in kwargs.items():
            if key in known and value is not None:
                data[key] = value
        return Settings(**data)


def ffmpeg_available(settings: Settings | None = None) -> bool:
    settings = settings or Settings()
    return bool(settings.resolved_ffmpeg())
