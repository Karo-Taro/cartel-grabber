"""Командный интерфейс Cartel Grabber."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from . import __version__
from .config import CONFIG_PATH, Settings, ffmpeg_available
from .downloader import Progress, download
from .formats import QUALITY_CHOICES, UnknownQuality
from .history import History
from .probe import human_size, human_speed, probe
from .queue import JobQueue, JobStatus


# --------------------------------------------------------------------------- #
# аргументы


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cartel-grabber",
        description="Загрузчик видео и аудио на базе yt-dlp",
    )
    parser.add_argument("--version", action="version", version=f"Cartel Grabber {__version__}")
    sub = parser.add_subparsers(dest="command")

    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("-o", "--output-dir", help="Куда складывать файлы")
    common.add_argument("-q", "--quality", choices=QUALITY_CHOICES, help="Пресет качества")
    common.add_argument("--cookies-from-browser", help="chrome | firefox | edge | brave | opera")
    common.add_argument("--cookies-file", help="Путь к cookies.txt")
    common.add_argument("--proxy", help="http://host:port или socks5://host:port")
    common.add_argument("--rate-limit", help="Ограничение скорости, например 2M")

    p_get = sub.add_parser("get", parents=[common], help="Скачать одну или несколько ссылок")
    p_get.add_argument("urls", nargs="+", help="Ссылки или путь к файлу со списком (@list.txt)")
    p_get.add_argument("--playlist", action="store_true", help="Качать плейлист целиком")
    p_get.add_argument("--items", default="", help="Номера элементов плейлиста, например 1-5,8")
    p_get.add_argument("-j", "--jobs", type=int, help="Сколько загрузок параллельно")
    p_get.add_argument("--subs", action="store_true", help="Скачать субтитры")
    p_get.add_argument("--embed-subs", action="store_true", help="Вшить субтитры в файл")
    p_get.add_argument("--no-thumbnail", action="store_true", help="Не вшивать обложку")
    p_get.add_argument("--sponsorblock", action="store_true", help="Вырезать спонсорские вставки")

    p_probe = sub.add_parser("probe", parents=[common], help="Показать инфо по ссылке без скачивания")
    p_probe.add_argument("url")
    p_probe.add_argument("--formats", action="store_true", help="Вывести таблицу форматов")

    p_hist = sub.add_parser("history", help="История загрузок")
    p_hist.add_argument("-n", "--limit", type=int, default=20)
    p_hist.add_argument("--search", default="", help="Поиск по названию/ссылке")
    p_hist.add_argument("--clear", action="store_true", help="Очистить историю")

    p_cfg = sub.add_parser("config", help="Настройки")
    p_cfg.add_argument("--show", action="store_true", help="Показать текущие настройки")
    p_cfg.add_argument("--set", nargs=2, metavar=("KEY", "VALUE"), action="append", default=[])
    p_cfg.add_argument("--reset", action="store_true", help="Сбросить к значениям по умолчанию")

    sub.add_parser("gui", help="Открыть окно приложения")
    sub.add_parser("ui", help="То же, что gui")

    sub.add_parser("doctor", help="Проверить окружение (yt-dlp, ffmpeg, папки)")

    return parser


def _settings_from_args(args: argparse.Namespace) -> Settings:
    settings = Settings.load()
    overrides = {
        "output_dir": getattr(args, "output_dir", None),
        "quality": getattr(args, "quality", None),
        "cookies_from_browser": getattr(args, "cookies_from_browser", None),
        "cookies_file": getattr(args, "cookies_file", None),
        "proxy": getattr(args, "proxy", None),
        "rate_limit": getattr(args, "rate_limit", None),
    }
    settings = settings.replace(**{k: v for k, v in overrides.items() if v})

    if getattr(args, "jobs", None):
        settings = settings.replace(concurrency=args.jobs)
    if getattr(args, "subs", False):
        settings = settings.replace(write_subs=True)
    if getattr(args, "embed_subs", False):
        settings = settings.replace(write_subs=True, embed_subs=True)
    if getattr(args, "no_thumbnail", False):
        settings = settings.replace(embed_thumbnail=False)
    if getattr(args, "sponsorblock", False):
        settings = settings.replace(sponsorblock=True)
    return settings


# --------------------------------------------------------------------------- #
# команды


def cmd_get(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    settings.ensure_dirs()
    urls = _expand_urls(args.urls)
    if not urls:
        print("Не передано ни одной ссылки", file=sys.stderr)
        return 2

    print(f"Папка: {settings.output_path}")
    print(f"Качество: {settings.quality}   Параллельно: {settings.concurrency}\n")

    # Одна ссылка — качаем прямо здесь, с живым прогрессом в консоли.
    if len(urls) == 1:
        return _download_single(urls[0], settings, args)

    queue = JobQueue(settings)
    queue.add_many(urls, settings.quality, playlist=args.playlist, playlist_items=args.items)
    try:
        _watch_queue(queue)
    except KeyboardInterrupt:
        print("\nОтмена…")
        queue.cancel_all()
    finally:
        queue.shutdown()

    failed = [j for j in queue.jobs() if j.status is JobStatus.ERROR]
    for job in failed:
        print(f"✖ {job.url}\n  {job.error}", file=sys.stderr)
    return 1 if failed else 0


def _download_single(url: str, settings: Settings, args: argparse.Namespace) -> int:
    last_line = {"len": 0}

    def on_progress(p: Progress) -> None:
        if p.status == "downloading":
            bar = _bar(p.percent)
            line = (
                f"\r{bar} {p.percent:5.1f}%  "
                f"{human_size(p.downloaded_bytes)}/{human_size(p.total_bytes)}  "
                f"{human_speed(p.speed)}  ETA {p.eta or '—'}s"
            )
        elif p.status == "processing":
            line = "\r" + " " * last_line["len"] + "\rОбработка ffmpeg…"
        else:
            return
        last_line["len"] = len(line)
        sys.stdout.write(line)
        sys.stdout.flush()

    result = download(
        url,
        settings,
        quality=settings.quality,
        playlist=args.playlist,
        playlist_items=args.items,
        on_progress=on_progress,
    )
    sys.stdout.write("\r" + " " * (last_line["len"] + 20) + "\r")

    if not result.ok:
        print(f"✖ {url}\n  {result.error}", file=sys.stderr)
        return 1

    if settings.keep_history:
        History(settings=settings).record(result)

    print(f"✔ {result.title or url}")
    for path in result.files:
        print(f"  → {path}")
    print(f"  {human_size(result.filesize)} за {result.elapsed:.1f}с")
    return 0


def _watch_queue(queue: JobQueue, interval: float = 0.7) -> None:
    """Перерисовывает таблицу задач, пока очередь не опустеет."""
    printed = 0
    while True:
        jobs = queue.jobs()
        lines = [
            f"[{j.id:>2}] {j.status.value:<10} {j.percent:5.1f}%  "
            f"{human_speed(j.speed):>10}  {(j.title or j.url)[:60]}"
            for j in jobs
        ]
        if printed:
            sys.stdout.write(f"\033[{printed}A")
        for line in lines:
            sys.stdout.write("\r\033[K" + line + "\n")
        sys.stdout.flush()
        printed = len(lines)

        if queue.active_count == 0:
            return
        time.sleep(interval)


def cmd_probe(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    try:
        info = probe(args.url, settings)
    except Exception as exc:
        print(f"✖ {exc}", file=sys.stderr)
        return 1

    if info.is_playlist:
        print(f"Плейлист: {info.title}")
        print(f"Записей: {info.playlist_count}\n")
        for i, entry in enumerate(info.entries[:50], 1):
            print(f"{i:>3}. {entry.title or entry.url}")
        if len(info.entries) > 50:
            print(f"… и ещё {len(info.entries) - 50}")
        return 0

    print(f"Название : {info.title}")
    print(f"Автор    : {info.uploader or '—'}")
    print(f"Длина    : {info.duration_human}")
    print(f"Источник : {info.extractor or '—'}")
    if info.is_live:
        print("Статус   : ПРЯМОЙ ЭФИР")

    if args.formats:
        print(f"\n{'ID':<14}{'EXT':<6}{'РАЗРЕШЕНИЕ':<14}{'ТИП':<12}{'РАЗМЕР':>10}  ЗАМЕТКА")
        print("-" * 78)
        for row in info.best_video_formats() + info.best_audio_formats():
            print(
                f"{row.format_id:<14}{row.ext:<6}{row.resolution:<14}"
                f"{row.kind:<12}{row.size_human:>10}  {row.note}"
            )
    return 0


def cmd_history(args: argparse.Namespace) -> int:
    history = History()
    if args.clear:
        removed = history.clear()
        print(f"Удалено записей: {removed}")
        return 0

    rows = history.search(args.search, args.limit) if args.search else history.recent(args.limit)
    if not rows:
        print("История пуста")
        return 0

    for row in rows:
        mark = "✔" if row.ok else "✖"
        missing = "" if row.exists or not row.ok else "  (файла нет)"
        print(f"{mark} {row.when}  {row.quality:<10} {human_size(row.filesize):>9}  "
              f"{(row.title or row.url)[:60]}{missing}")
        if not row.ok and row.error:
            print(f"    {row.error[:100]}")

    stats = history.stats()
    print(f"\nВсего: {stats['total']}   успешно: {stats['ok']}   "
          f"ошибок: {stats['failed']}   объём: {human_size(stats['bytes'])}")
    return 0


def cmd_config(args: argparse.Namespace) -> int:
    if args.reset:
        Settings().save()
        print(f"Настройки сброшены: {CONFIG_PATH}")
        return 0

    settings = Settings.load()
    if args.set:
        data = settings.to_dict()
        for key, value in args.set:
            if key not in data:
                print(f"✖ Нет такой настройки: {key}", file=sys.stderr)
                return 2
            data[key] = _coerce(value, type(data[key]))
        settings = Settings(**data)
        settings.save()
        print(f"Сохранено: {CONFIG_PATH}")

    if args.show or not args.set:
        for key, value in settings.to_dict().items():
            print(f"{key:<24} = {value!r}")
        print(f"\nФайл настроек: {CONFIG_PATH}")
    return 0


def cmd_gui(_args: argparse.Namespace) -> int:
    try:
        from .gui import launch
    except ImportError as exc:
        print(f"✖ Не установлен PySide6: {exc}\n  pip install PySide6", file=sys.stderr)
        return 1
    return launch()


def cmd_doctor(_args: argparse.Namespace) -> int:
    ok = True
    print(f"Cartel Grabber {__version__}")
    print(f"Python           : {sys.version.split()[0]}")

    try:
        import yt_dlp
        print(f"yt-dlp           : {yt_dlp.version.__version__}")
    except ImportError:
        print("yt-dlp           : ✖ не установлен  →  pip install -U yt-dlp")
        ok = False

    settings = Settings.load()
    ffmpeg = settings.resolved_ffmpeg()
    if ffmpeg:
        print(f"ffmpeg           : {ffmpeg}")
    else:
        print("ffmpeg           : ✖ не найден — склейка видео+аудио и конвертация не сработают")
        ok = False

    try:
        import PySide6
        print(f"PySide6          : {PySide6.__version__}")
    except ImportError:
        print("PySide6          : не установлен (нужен только для окна приложения)")

    settings.ensure_dirs()
    print(f"Папка загрузок   : {settings.output_path}")
    print(f"Настройки        : {CONFIG_PATH}")
    print(f"История          : {settings.history_path}")
    print("\nВсё готово." if ok else "\nЕсть проблемы — см. выше.")
    return 0 if ok else 1


# --------------------------------------------------------------------------- #
# вспомогательное


def _expand_urls(raw: list[str]) -> list[str]:
    """@list.txt разворачивается в строки файла."""
    urls: list[str] = []
    for item in raw:
        if item.startswith("@"):
            path = Path(item[1:])
            if not path.exists():
                print(f"✖ Файл не найден: {path}", file=sys.stderr)
                continue
            urls.extend(
                line.strip()
                for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip() and not line.strip().startswith("#")
            )
        else:
            urls.append(item)
    return urls


def _coerce(value: str, target: type):
    if target is bool:
        return value.strip().lower() in ("1", "true", "yes", "on", "да")
    if target is int:
        return int(value)
    if target is float:
        return float(value)
    return value


def _bar(percent: float, width: int = 28) -> str:
    filled = int(width * min(max(percent, 0), 100) / 100)
    return "[" + "█" * filled + "░" * (width - filled) + "]"


COMMANDS = {
    "get": cmd_get,
    "probe": cmd_probe,
    "history": cmd_history,
    "config": cmd_config,
    "gui": cmd_gui,
    "ui": cmd_gui,
    "doctor": cmd_doctor,
}


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if not args.command:
        parser.print_help()
        return 0

    if not ffmpeg_available() and args.command == "get":
        print("⚠ ffmpeg не найден — качество будет ограничено готовыми потоками.\n",
              file=sys.stderr)

    try:
        return COMMANDS[args.command](args)
    except UnknownQuality as exc:
        print(f"✖ {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\nПрервано")
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
