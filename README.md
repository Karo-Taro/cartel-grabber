# ⬇️ Cartel Grabber

Desktop-загрузчик видео и аудио на движке [yt-dlp](https://github.com/yt-dlp/yt-dlp).
Нативное окно на Qt (PySide6), очередь параллельных загрузок, пресеты качества,
история в SQLite и полноценный CLI.

Работает на всех сайтах, которые поддерживает yt-dlp (их больше 1800) — YouTube, Vimeo,
VK, OK, Facebook, Instagram, Twitch, Bilibili, TikTok и так далее.

---

## Установка

Нужен **Python 3.10+** и **ffmpeg** в `PATH` (без него не склеиваются раздельные
видео- и аудиодорожки, то есть качество упрётся в готовые прогрессивные потоки).

### Windows — одной кнопкой

```bash
install.bat
```

Создаст `venv`, поставит зависимости и прогонит проверку окружения.
Дальше запуск — `start.bat`.

### Вручную / Linux / macOS

```bash
python -m venv venv
venv/bin/pip install -r requirements.txt
venv/bin/python -m cartel_grabber doctor
```

Или как пакет:

```bash
pip install -e ".[gui]"
```

---

## Быстрый старт

Окно приложения:

```bash
python -m cartel_grabber gui
```

Из командной строки:

```bash
python -m cartel_grabber get "https://www.youtube.com/watch?v=..."
```

---

## CLI

### `get` — скачать

```bash
python -m cartel_grabber get URL [URL ...] [опции]
```

| Опция | Что делает |
|---|---|
| `-q, --quality` | Пресет качества (см. ниже) |
| `-o, --output-dir` | Куда складывать файлы |
| `-j, --jobs N` | Сколько ссылок качать параллельно |
| `--playlist` | Забрать плейлист целиком, а не одно видео |
| `--items 1-5,8` | Какие элементы плейлиста брать |
| `--subs` / `--embed-subs` | Скачать / вшить субтитры |
| `--no-thumbnail` | Не вшивать обложку |
| `--sponsorblock` | Вырезать спонсорские вставки |
| `--cookies-from-browser chrome` | Взять cookies из браузера (приватный контент) |
| `--cookies-file cookies.txt` | То же, но из файла |
| `--proxy socks5://127.0.0.1:9050` | Через прокси |
| `--rate-limit 2M` | Ограничить скорость |

Список ссылок из файла — префикс `@`:

```bash
python -m cartel_grabber get @links.txt -q 720p -j 4
```

### `probe` — что вообще по ссылке

```bash
python -m cartel_grabber probe URL --formats
```

Покажет название, автора, длительность и таблицу доступных форматов. Ничего не качает.

### `history` — история загрузок

```bash
python -m cartel_grabber history -n 30
python -m cartel_grabber history --search "лекция"
python -m cartel_grabber history --clear
```

### `config` — настройки

```bash
python -m cartel_grabber config --show
python -m cartel_grabber config --set quality 720p --set concurrency 4
python -m cartel_grabber config --reset
```

### `doctor` — проверка окружения

```bash
python -m cartel_grabber doctor
```

Скажет, что установлено, где ffmpeg, куда пишутся файлы и настройки.

---

## Пресеты качества

**Видео:** `best`, `2160p`, `1440p`, `1080p`, `720p`, `480p`, `360p`
**Аудио:** `audio-mp3`, `audio-m4a`, `audio-opus`, `audio-flac`, `audio-wav`

Пресет высоты — это *потолок*, а не требование: если 1080p на сайте нет, возьмётся
ближайшее меньшее. Селектор всегда заканчивается запасным вариантом «хоть что-нибудь»,
поэтому загрузка не падает на сайтах без раздельных дорожек.

---

## Окно приложения

```bash
python -m cartel_grabber gui
```

Четыре вкладки:

- **Загрузка** — поле для ссылок (по одной в строке), выбор качества, таблица очереди
  с живым прогресс-баром и скоростью. «Инфо по ссылке» показывает название, автора,
  длительность и таблицу форматов, ничего не скачивая. Двойной клик по готовой строке
  открывает файл в проводнике.
- **История** — что и когда скачано, поиск, статистика по объёму, двойной клик на файл.
- **Настройки** — папка, качество, параллельность, лимит скорости, прокси, cookies,
  что вшивать в файл, путь к ffmpeg. Сохраняются на диск.
- **Лог** — сырой вывод yt-dlp и ffmpeg, если что-то пошло не так.

Ссылки можно **перетаскивать прямо в окно** — текстом или файлом `.txt` со списком.
`Ctrl+V` вставляет ссылку из буфера, `Ctrl+O` открывает папку загрузок.

---

## Структура

```
cartel_grabber/
├── config.py       — настройки, пути, поиск ffmpeg
├── formats.py      — пресеты качества → селекторы и постпроцессоры yt-dlp
├── probe.py        — разбор ссылки без скачивания
├── downloader.py   — движок загрузки, прогресс, отмена
├── queue.py        — пул воркеров, состояния задач
├── history.py      — SQLite-история
├── postprocess.py  — обёртки над ffmpeg (ремукс, обрезка, звук, кадр)
├── cli.py          — команды
└── gui/            — интерфейс на PySide6
    ├── main_window.py — окно, вкладки, таблицы
    ├── workers.py     — сетевые задачи вне GUI-потока
    └── theme.py       — тёмная тема (QSS)
```

Слои независимы: `downloader` ничего не знает про очередь, `queue` — про UI.
Ядро (`probe`/`downloader`/`formats`) можно дёргать как библиотеку:

```python
from cartel_grabber.config import Settings
from cartel_grabber.downloader import download

result = download("https://…", Settings(), quality="720p")
print(result.filepath)
```

---

## Где что лежит

| Что | Windows | Linux/macOS |
|---|---|---|
| Настройки | `%APPDATA%\cartel_grabber\config.json` | `~/.cartel_grabber/config.json` |
| История | `%APPDATA%\cartel_grabber\history.db` | `~/.cartel_grabber/history.db` |
| Загрузки | `~\Downloads\CartelGrabber` | `~/Downloads/CartelGrabber` |

Переопределяется переменными окружения `CARTEL_GRABBER_HOME` и `CARTEL_GRABBER_OUTPUT`.

---

## Тесты

```bash
venv/Scripts/python.exe -m pytest
```

Тесты не ходят в сеть — загрузка подменяется заглушкой.

Проверить, что окно собирается, без запуска на экране:

```bash
QT_QPA_PLATFORM=offscreen venv/bin/python -c "from PySide6.QtWidgets import QApplication; from cartel_grabber.gui import MainWindow; QApplication([]); MainWindow(); print('ok')"
```

---

## Интеграция с AI Hub

Проект зарегистрирован в `C:/AI_HUB/hub/registry.json` под id `cartel_grabber`
и открывается из общей панели кнопкой START.

---

## Лицензия

MIT — см. [LICENSE](LICENSE).

Инструмент предназначен для скачивания контента, на который у вас есть права:
собственные загрузки, материалы под свободными лицензиями, видео с разрешением
правообладателя. Соблюдение условий использования конкретных сайтов — на вашей стороне.
