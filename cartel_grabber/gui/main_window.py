"""Главное окно Cartel Grabber (PySide6)."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThreadPool, QTimer, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from .. import __version__
from ..config import CONFIG_PATH, Settings
from ..formats import QUALITY_CHOICES
from ..history import History
from ..probe import MediaInfo, human_size, human_speed
from ..queue import JobQueue, JobStatus
from . import theme
from .workers import ProbeTask

QUEUE_COLUMNS = ["№", "Статус", "Прогресс", "Скорость", "Качество", "Название / ссылка", "Ошибка"]
HISTORY_COLUMNS = ["Когда", "", "Качество", "Размер", "Название", "Файл"]

STATUS_COLORS = {
    JobStatus.DONE: theme.OK,
    JobStatus.ERROR: theme.ERR,
    JobStatus.CANCELLED: theme.MUTED,
    JobStatus.RUNNING: theme.ACCENT,
    JobStatus.PROCESSING: theme.WARN,
    JobStatus.QUEUED: theme.MUTED,
}

BROWSERS = ["нет", "chrome", "firefox", "edge", "brave", "opera", "vivaldi"]


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.settings = Settings.load()
        self.settings.ensure_dirs()
        self.history = History(settings=self.settings)
        self.queue = JobQueue(self.settings, self.history)
        self.pool = QThreadPool.globalInstance()
        self._queue_rows: dict[int, int] = {}
        self._progress_bars: dict[int, QProgressBar] = {}

        self.setWindowTitle(f"Cartel Grabber {__version__}")
        self.resize(1180, 760)
        self.setAcceptDrops(True)

        self._build_menu()
        self._build_ui()
        self._load_settings_into_form()
        self.refresh_history()

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(500)

    # ------------------------------------------------------------------ #
    # построение интерфейса

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("Файл")

        act_open = QAction("Открыть папку загрузок", self)
        act_open.setShortcut(QKeySequence("Ctrl+O"))
        act_open.triggered.connect(self.open_output_dir)
        file_menu.addAction(act_open)

        act_paste = QAction("Вставить ссылку из буфера", self)
        act_paste.setShortcut(QKeySequence("Ctrl+V"))
        act_paste.triggered.connect(self.paste_from_clipboard)
        file_menu.addAction(act_paste)

        file_menu.addSeparator()
        act_quit = QAction("Выход", self)
        act_quit.setShortcut(QKeySequence("Ctrl+Q"))
        act_quit.triggered.connect(self.close)
        file_menu.addAction(act_quit)

        help_menu = self.menuBar().addMenu("Справка")
        act_about = QAction("О программе", self)
        act_about.triggered.connect(self.show_about)
        help_menu.addAction(act_about)

    def _build_ui(self) -> None:
        central = QWidget()
        root = QVBoxLayout(central)
        root.setContentsMargins(16, 12, 16, 8)
        root.setSpacing(10)

        header = QVBoxLayout()
        header.setSpacing(0)
        title = QLabel("⬇  Cartel Grabber")
        title.setProperty("role", "title")
        subtitle = QLabel(f"Загрузчик видео и аудио · v{__version__} · движок yt-dlp")
        subtitle.setProperty("role", "subtitle")
        header.addWidget(title)
        header.addWidget(subtitle)
        root.addLayout(header)

        self.tabs = QTabWidget()
        self.tabs.addTab(self._build_download_tab(), "Загрузка")
        self.tabs.addTab(self._build_history_tab(), "История")
        self.tabs.addTab(self._build_settings_tab(), "Настройки")
        self.tabs.addTab(self._build_log_tab(), "Лог")
        root.addWidget(self.tabs)

        self.setCentralWidget(central)
        self.statusBar().showMessage(f"Папка: {self.settings.output_path}")

    # ---------------------------- вкладка «Загрузка» ---------------------------- #

    def _build_download_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        hint = QLabel("Ссылки — по одной в строке. Можно перетащить текст или файл со списком в окно.")
        hint.setProperty("role", "section")
        layout.addWidget(hint)

        self.urls_edit = QPlainTextEdit()
        self.urls_edit.setPlaceholderText("https://…\nhttps://…")
        self.urls_edit.setMaximumHeight(110)
        layout.addWidget(self.urls_edit)

        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.quality_box = QComboBox()
        self.quality_box.addItems(QUALITY_CHOICES)
        self.quality_box.setCurrentText(self.settings.quality)
        self.playlist_check = QCheckBox("Плейлист целиком")
        self.items_edit = QLineEdit()
        self.items_edit.setPlaceholderText("элементы плейлиста, напр. 1-5,8")
        self.items_edit.setMaximumWidth(220)

        controls.addWidget(QLabel("Качество:"))
        controls.addWidget(self.quality_box)
        controls.addWidget(self.playlist_check)
        controls.addWidget(self.items_edit)
        controls.addStretch(1)

        self.btn_info = QPushButton("Инфо по ссылке")
        self.btn_info.clicked.connect(self.on_probe)
        self.btn_add = QPushButton("В очередь")
        self.btn_add.setProperty("accent", "true")
        self.btn_add.clicked.connect(self.on_enqueue)
        self.btn_folder = QPushButton("Папка")
        self.btn_folder.clicked.connect(self.open_output_dir)
        controls.addWidget(self.btn_info)
        controls.addWidget(self.btn_add)
        controls.addWidget(self.btn_folder)
        layout.addLayout(controls)

        splitter = QSplitter(Qt.Orientation.Vertical)

        self.queue_table = _make_table(QUEUE_COLUMNS)
        self.queue_table.itemDoubleClicked.connect(self._open_job_file)
        splitter.addWidget(self.queue_table)

        self.info_view = QTextBrowser()
        self.info_view.setOpenExternalLinks(True)
        self.info_view.setPlaceholderText(
            "Здесь появится информация о ссылке: название, автор, длительность и доступные форматы."
        )
        self.info_view.setMaximumHeight(220)
        splitter.addWidget(self.info_view)
        splitter.setSizes([420, 180])
        layout.addWidget(splitter, 1)

        actions = QHBoxLayout()
        self.queue_summary = QLabel("Очередь пуста")
        self.queue_summary.setProperty("role", "subtitle")
        actions.addWidget(self.queue_summary)
        actions.addStretch(1)

        btn_cancel = QPushButton("Отменить выбранное")
        btn_cancel.clicked.connect(self.on_cancel_selected)
        btn_cancel_all = QPushButton("Отменить всё")
        btn_cancel_all.setProperty("danger", "true")
        btn_cancel_all.clicked.connect(self.on_cancel_all)
        btn_clear = QPushButton("Убрать завершённые")
        btn_clear.clicked.connect(self.on_clear_finished)
        for btn in (btn_cancel, btn_cancel_all, btn_clear):
            actions.addWidget(btn)
        layout.addLayout(actions)

        return page

    # ---------------------------- вкладка «История» ---------------------------- #

    def _build_history_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        top = QHBoxLayout()
        self.history_search = QLineEdit()
        self.history_search.setPlaceholderText("Поиск по названию или ссылке…")
        self.history_search.returnPressed.connect(self.refresh_history)
        self.history_search.textChanged.connect(self.refresh_history)
        top.addWidget(self.history_search, 1)

        btn_refresh = QPushButton("Обновить")
        btn_refresh.clicked.connect(self.refresh_history)
        btn_clear = QPushButton("Очистить историю")
        btn_clear.setProperty("danger", "true")
        btn_clear.clicked.connect(self.on_clear_history)
        top.addWidget(btn_refresh)
        top.addWidget(btn_clear)
        layout.addLayout(top)

        self.history_table = _make_table(HISTORY_COLUMNS)
        self.history_table.itemDoubleClicked.connect(self._open_history_file)
        layout.addWidget(self.history_table, 1)

        self.history_summary = QLabel()
        self.history_summary.setProperty("role", "subtitle")
        layout.addWidget(self.history_summary)
        return page

    # ---------------------------- вкладка «Настройки» ---------------------------- #

    def _build_settings_tab(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)

        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        # --- папка и качество ---
        box_main = QGroupBox("Основное")
        form_main = QFormLayout(box_main)
        row_dir = QHBoxLayout()
        self.f_output = QLineEdit()
        btn_browse = QPushButton("Обзор…")
        btn_browse.clicked.connect(self.choose_output_dir)
        row_dir.addWidget(self.f_output, 1)
        row_dir.addWidget(btn_browse)
        form_main.addRow("Папка загрузок", row_dir)

        self.f_quality = QComboBox()
        self.f_quality.addItems(QUALITY_CHOICES)
        form_main.addRow("Качество по умолчанию", self.f_quality)

        self.f_merge = QComboBox()
        self.f_merge.addItems(["mp4", "mkv", "webm"])
        form_main.addRow("Контейнер", self.f_merge)
        layout.addWidget(box_main)

        # --- сеть ---
        box_net = QGroupBox("Сеть")
        form_net = QFormLayout(box_net)
        self.f_concurrency = QSpinBox()
        self.f_concurrency.setRange(1, 8)
        form_net.addRow("Загрузок параллельно", self.f_concurrency)
        self.f_fragments = QSpinBox()
        self.f_fragments.setRange(1, 16)
        form_net.addRow("Фрагментов параллельно", self.f_fragments)
        self.f_rate = QLineEdit()
        self.f_rate.setPlaceholderText("например 2M — пусто значит без лимита")
        form_net.addRow("Лимит скорости", self.f_rate)
        self.f_proxy = QLineEdit()
        self.f_proxy.setPlaceholderText("socks5://127.0.0.1:1080")
        form_net.addRow("Прокси", self.f_proxy)
        layout.addWidget(box_net)

        # --- доступ ---
        box_auth = QGroupBox("Доступ к приватному контенту")
        form_auth = QFormLayout(box_auth)
        self.f_cookies_browser = QComboBox()
        self.f_cookies_browser.addItems(BROWSERS)
        form_auth.addRow("Cookies из браузера", self.f_cookies_browser)
        row_ck = QHBoxLayout()
        self.f_cookies_file = QLineEdit()
        btn_ck = QPushButton("Обзор…")
        btn_ck.clicked.connect(self.choose_cookies_file)
        row_ck.addWidget(self.f_cookies_file, 1)
        row_ck.addWidget(btn_ck)
        form_auth.addRow("Или файл cookies.txt", row_ck)
        layout.addWidget(box_auth)

        # --- дорожки ---
        box_extra = QGroupBox("Что вшивать в файл")
        form_extra = QVBoxLayout(box_extra)
        self.f_thumbnail = QCheckBox("Обложку")
        self.f_metadata = QCheckBox("Метаданные и главы")
        self.f_sponsorblock = QCheckBox("Вырезать спонсорские вставки (SponsorBlock)")
        self.f_archive = QCheckBox("Не качать повторно уже скачанное")
        self.f_subs = QCheckBox("Скачивать субтитры")
        self.f_embed_subs = QCheckBox("Вшивать субтитры в видео")
        for widget in (self.f_thumbnail, self.f_metadata, self.f_sponsorblock,
                       self.f_archive, self.f_subs, self.f_embed_subs):
            form_extra.addWidget(widget)
        row_langs = QHBoxLayout()
        row_langs.addWidget(QLabel("Языки субтитров:"))
        self.f_sub_langs = QLineEdit()
        self.f_sub_langs.setMaximumWidth(220)
        row_langs.addWidget(self.f_sub_langs)
        row_langs.addStretch(1)
        form_extra.addLayout(row_langs)
        layout.addWidget(box_extra)

        # --- ffmpeg ---
        box_ff = QGroupBox("ffmpeg")
        form_ff = QFormLayout(box_ff)
        row_ff = QHBoxLayout()
        self.f_ffmpeg = QLineEdit()
        self.f_ffmpeg.setPlaceholderText("пусто = искать в PATH")
        btn_ff = QPushButton("Обзор…")
        btn_ff.clicked.connect(self.choose_ffmpeg_dir)
        row_ff.addWidget(self.f_ffmpeg, 1)
        row_ff.addWidget(btn_ff)
        form_ff.addRow("Папка с ffmpeg", row_ff)
        self.ffmpeg_status = QLabel()
        self.ffmpeg_status.setProperty("role", "subtitle")
        form_ff.addRow("", self.ffmpeg_status)
        layout.addWidget(box_ff)

        bottom = QHBoxLayout()
        self.settings_status = QLabel(f"Файл настроек: {CONFIG_PATH}")
        self.settings_status.setProperty("role", "subtitle")
        bottom.addWidget(self.settings_status, 1)
        btn_reset = QPushButton("Сбросить")
        btn_reset.clicked.connect(self.on_reset_settings)
        btn_save = QPushButton("Сохранить")
        btn_save.setProperty("accent", "true")
        btn_save.clicked.connect(self.on_save_settings)
        bottom.addWidget(btn_reset)
        bottom.addWidget(btn_save)
        layout.addLayout(bottom)
        layout.addStretch(1)

        scroll.setWidget(page)
        return scroll

    def _build_log_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(4000)
        layout.addWidget(self.log_view)
        row = QHBoxLayout()
        row.addStretch(1)
        btn_clear = QPushButton("Очистить лог")
        btn_clear.clicked.connect(self.log_view.clear)
        row.addWidget(btn_clear)
        layout.addLayout(row)
        return page

    # ------------------------------------------------------------------ #
    # действия

    def on_enqueue(self) -> None:
        urls = [u.strip() for u in self.urls_edit.toPlainText().splitlines() if u.strip()]
        if not urls:
            self.statusBar().showMessage("Вставь хотя бы одну ссылку", 4000)
            return
        jobs = self.queue.add_many(
            urls,
            self.quality_box.currentText(),
            playlist=self.playlist_check.isChecked(),
            playlist_items=self.items_edit.text().strip(),
        )
        self.urls_edit.clear()
        self.statusBar().showMessage(f"Добавлено задач: {len(jobs)}", 4000)
        self._sync_queue()

    def on_probe(self) -> None:
        text = self.urls_edit.toPlainText().strip()
        first = next((line.strip() for line in text.splitlines() if line.strip()), "")
        if not first:
            self.statusBar().showMessage("Вставь ссылку", 4000)
            return
        self.btn_info.setEnabled(False)
        self.info_view.setHtml("<p style='color:#8b90a0'>Смотрю, что там по ссылке…</p>")

        task = ProbeTask(first, self.settings)
        task.signals.done.connect(self._on_probe_done)
        task.signals.failed.connect(self._on_probe_failed)
        self.pool.start(task)

    def _on_probe_done(self, info: MediaInfo) -> None:
        self.btn_info.setEnabled(True)
        self.info_view.setHtml(_render_info(info))

    def _on_probe_failed(self, message: str) -> None:
        self.btn_info.setEnabled(True)
        self.info_view.setHtml(
            f"<p style='color:{theme.ERR}'><b>Не получилось разобрать ссылку</b></p>"
            f"<pre style='color:{theme.MUTED}'>{_escape(message)}</pre>"
        )

    def on_cancel_selected(self) -> None:
        rows = {i.row() for i in self.queue_table.selectedIndexes()}
        if not rows:
            self.statusBar().showMessage("Выдели строку в очереди", 4000)
            return
        cancelled = 0
        for row in rows:
            item = self.queue_table.item(row, 0)
            if item and self.queue.cancel(int(item.text())):
                cancelled += 1
        self.statusBar().showMessage(f"Отменено: {cancelled}", 4000)

    def on_cancel_all(self) -> None:
        count = self.queue.cancel_all()
        self.statusBar().showMessage(f"Отменено задач: {count}", 4000)

    def on_clear_finished(self) -> None:
        self.queue.clear_finished()
        self._rebuild_queue_table(self.queue.jobs())

    def refresh_history(self) -> None:
        term = self.history_search.text().strip()
        rows = self.history.search(term, 300) if term else self.history.recent(300)

        table = self.history_table
        table.setRowCount(len(rows))
        for r, row in enumerate(rows):
            mark = QTableWidgetItem("✔" if row.ok else "✖")
            mark.setForeground(_color(theme.OK if row.ok else theme.ERR))
            detail = row.filepath if row.exists else (row.error or "файла нет")
            values = [row.when, "", row.quality, human_size(row.filesize),
                      row.title or row.url, detail]
            for c, value in enumerate(values):
                item = mark if c == 1 else QTableWidgetItem(str(value))
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(r, c, item)

        stats = self.history.stats()
        self.history_summary.setText(
            f"Всего: {stats['total']} · успешно: {stats['ok']} · "
            f"ошибок: {stats['failed']} · объём: {human_size(stats['bytes'])}"
        )

    def on_clear_history(self) -> None:
        answer = QMessageBox.question(
            self, "Очистить историю", "Удалить все записи? Файлы на диске останутся.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer is QMessageBox.StandardButton.Yes:
            removed = self.history.clear()
            self.refresh_history()
            self.statusBar().showMessage(f"Удалено записей: {removed}", 4000)

    # ---------------------------- настройки ---------------------------- #

    def _load_settings_into_form(self) -> None:
        s = self.settings
        self.f_output.setText(s.output_dir)
        self.f_quality.setCurrentText(s.quality)
        self.f_merge.setCurrentText(s.merge_format)
        self.f_concurrency.setValue(s.concurrency)
        self.f_fragments.setValue(s.fragment_concurrency)
        self.f_rate.setText(s.rate_limit)
        self.f_proxy.setText(s.proxy)
        self.f_cookies_browser.setCurrentText(s.cookies_from_browser or "нет")
        self.f_cookies_file.setText(s.cookies_file)
        self.f_thumbnail.setChecked(s.embed_thumbnail)
        self.f_metadata.setChecked(s.embed_metadata)
        self.f_sponsorblock.setChecked(s.sponsorblock)
        self.f_archive.setChecked(s.use_archive)
        self.f_subs.setChecked(s.write_subs)
        self.f_embed_subs.setChecked(s.embed_subs)
        self.f_sub_langs.setText(s.sub_langs)
        self.f_ffmpeg.setText(s.ffmpeg_location)
        self._update_ffmpeg_status()

    def _update_ffmpeg_status(self) -> None:
        found = self.settings.resolved_ffmpeg()
        if found:
            self.ffmpeg_status.setText(f"✔ найден: {found}")
        else:
            self.ffmpeg_status.setText(
                "✖ не найден — склейка раздельных дорожек и конвертация не сработают"
            )

    def on_save_settings(self) -> None:
        browser = self.f_cookies_browser.currentText()
        updated = self.settings.replace(
            output_dir=self.f_output.text().strip() or self.settings.output_dir,
            quality=self.f_quality.currentText(),
            merge_format=self.f_merge.currentText(),
            concurrency=self.f_concurrency.value(),
            fragment_concurrency=self.f_fragments.value(),
            rate_limit=self.f_rate.text().strip(),
            proxy=self.f_proxy.text().strip(),
            cookies_from_browser="" if browser == "нет" else browser,
            cookies_file=self.f_cookies_file.text().strip(),
            embed_thumbnail=self.f_thumbnail.isChecked(),
            embed_metadata=self.f_metadata.isChecked(),
            sponsorblock=self.f_sponsorblock.isChecked(),
            use_archive=self.f_archive.isChecked(),
            write_subs=self.f_subs.isChecked(),
            embed_subs=self.f_embed_subs.isChecked(),
            sub_langs=self.f_sub_langs.text().strip() or "ru,en",
            ffmpeg_location=self.f_ffmpeg.text().strip(),
        )
        try:
            updated.save()
        except OSError as exc:
            QMessageBox.warning(self, "Не сохранилось", str(exc))
            return

        restart_queue = updated.concurrency != self.settings.concurrency
        self.settings = updated
        self.settings.ensure_dirs()
        self.history = History(settings=updated)
        if restart_queue:
            old = self.queue
            self.queue = JobQueue(updated, self.history)
            old.shutdown(wait=False)
            self._rebuild_queue_table([])
        else:
            self.queue.settings = updated
            self.queue.history = self.history

        self.quality_box.setCurrentText(updated.quality)
        self._update_ffmpeg_status()
        self.statusBar().showMessage(f"Настройки сохранены: {CONFIG_PATH}", 5000)

    def on_reset_settings(self) -> None:
        answer = QMessageBox.question(
            self, "Сбросить настройки", "Вернуть значения по умолчанию?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if answer is not QMessageBox.StandardButton.Yes:
            return
        self.settings = Settings()
        self.settings.save()
        self.settings.ensure_dirs()
        self._load_settings_into_form()
        self.statusBar().showMessage("Настройки сброшены", 4000)

    def choose_output_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Папка загрузок", self.f_output.text())
        if path:
            self.f_output.setText(path)

    def choose_cookies_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Файл cookies", "", "Текст (*.txt);;Все файлы (*)")
        if path:
            self.f_cookies_file.setText(path)

    def choose_ffmpeg_dir(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Папка с ffmpeg", self.f_ffmpeg.text())
        if path:
            self.f_ffmpeg.setText(path)

    # ------------------------------------------------------------------ #
    # обновление по таймеру

    def _tick(self) -> None:
        self._sync_queue()
        lines = self.queue.drain_log()
        if lines:
            self.log_view.appendPlainText("\n".join(lines))

    def _sync_queue(self) -> None:
        jobs = self.queue.jobs()
        if {j.id for j in jobs} != set(self._queue_rows):
            self._rebuild_queue_table(jobs)
        else:
            for job in jobs:
                self._update_queue_row(job)

        if not jobs:
            self.queue_summary.setText("Очередь пуста")
            return
        done = sum(1 for j in jobs if j.status is JobStatus.DONE)
        failed = sum(1 for j in jobs if j.status is JobStatus.ERROR)
        self.queue_summary.setText(
            f"Активных: {self.queue.active_count} · готово: {done} · "
            f"ошибок: {failed} · всего: {len(jobs)}"
        )

    def _rebuild_queue_table(self, jobs) -> None:
        table = self.queue_table
        table.setRowCount(len(jobs))
        self._queue_rows = {}
        self._progress_bars = {}
        for row, job in enumerate(jobs):
            self._queue_rows[job.id] = row
            bar = QProgressBar()
            bar.setRange(0, 100)
            bar.setTextVisible(True)
            self._progress_bars[job.id] = bar
            table.setCellWidget(row, 2, bar)
            for col in (0, 1, 3, 4, 5, 6):
                item = QTableWidgetItem("")
                item.setFlags(item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                table.setItem(row, col, item)
            self._update_queue_row(job)

    def _update_queue_row(self, job) -> None:
        row = self._queue_rows.get(job.id)
        if row is None:
            return
        table = self.queue_table
        table.item(row, 0).setText(str(job.id))

        status_item = table.item(row, 1)
        status_item.setText(job.status.value)
        status_item.setForeground(_color(STATUS_COLORS.get(job.status, theme.TEXT)))

        bar = self._progress_bars.get(job.id)
        if bar is not None:
            bar.setValue(int(job.percent))

        running = job.status in (JobStatus.RUNNING, JobStatus.PROCESSING)
        table.item(row, 3).setText(human_speed(job.speed) if running else "—")
        table.item(row, 4).setText(job.quality)
        table.item(row, 5).setText(job.title or job.url)
        table.item(row, 6).setText(job.error)

    # ------------------------------------------------------------------ #
    # мелочи

    def _open_job_file(self, item: QTableWidgetItem) -> None:
        id_item = self.queue_table.item(item.row(), 0)
        if not id_item:
            return
        job = self.queue.get(int(id_item.text()))
        if job and job.filepath:
            _reveal(job.filepath)

    def _open_history_file(self, item: QTableWidgetItem) -> None:
        path_item = self.history_table.item(item.row(), 5)
        if path_item and Path(path_item.text()).exists():
            _reveal(path_item.text())

    def open_output_dir(self) -> None:
        path = self.settings.output_path
        path.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def paste_from_clipboard(self) -> None:
        from PySide6.QtGui import QGuiApplication

        text = QGuiApplication.clipboard().text().strip()
        if text:
            self.tabs.setCurrentIndex(0)
            self.urls_edit.appendPlainText(text)

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            "О программе",
            f"<b>Cartel Grabber {__version__}</b><br><br>"
            "Загрузчик видео и аудио на движке yt-dlp.<br>"
            f"Настройки: {CONFIG_PATH}<br>"
            f"Загрузки: {self.settings.output_path}<br><br>"
            "Качайте только то, на что у вас есть права.",
        )

    # --- drag & drop --- #

    def dragEnterEvent(self, event) -> None:  # noqa: N802 — Qt API
        if event.mimeData().hasText() or event.mimeData().hasUrls():
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:  # noqa: N802 — Qt API
        mime = event.mimeData()
        lines: list[str] = []
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    path = Path(url.toLocalFile())
                    if path.suffix.lower() == ".txt":
                        lines.extend(path.read_text(encoding="utf-8", errors="replace").splitlines())
                        continue
                lines.append(url.toString())
        elif mime.hasText():
            lines.extend(mime.text().splitlines())

        clean = [line.strip() for line in lines if line.strip()]
        if clean:
            self.tabs.setCurrentIndex(0)
            self.urls_edit.appendPlainText("\n".join(clean))
            event.acceptProposedAction()

    def closeEvent(self, event) -> None:  # noqa: N802 — Qt API
        if self.queue.active_count:
            answer = QMessageBox.question(
                self, "Выход",
                f"Ещё качается задач: {self.queue.active_count}. Выйти и прервать?",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            )
            if answer is not QMessageBox.StandardButton.Yes:
                event.ignore()
                return
        self._timer.stop()
        self.queue.shutdown(wait=False)
        event.accept()


# --------------------------------------------------------------------------- #
# вспомогательное


def _make_table(columns: list[str]) -> QTableWidget:
    table = QTableWidget(0, len(columns))
    table.setHorizontalHeaderLabels(columns)
    table.verticalHeader().setVisible(False)
    table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    table.setAlternatingRowColors(False)
    table.setShowGrid(False)
    header = table.horizontalHeader()
    header.setStretchLastSection(True)
    for i in range(len(columns) - 1):
        header.setSectionResizeMode(i, QHeaderView.ResizeMode.ResizeToContents)
    return table


def _color(hex_color: str):
    from PySide6.QtGui import QColor

    return QColor(hex_color)


def _escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _render_info(info: MediaInfo) -> str:
    if info.is_playlist:
        items = "".join(
            f"<li>{_escape(e.title or e.url)}</li>" for e in info.entries[:20]
        )
        tail = f"<p style='color:{theme.MUTED}'>… и ещё {len(info.entries) - 20}</p>" \
            if len(info.entries) > 20 else ""
        return (
            f"<h3>📃 {_escape(info.title)}</h3>"
            f"<p style='color:{theme.MUTED}'>Плейлист, записей: <b>{info.playlist_count}</b>. "
            f"Чтобы забрать целиком — включи «Плейлист целиком».</p>"
            f"<ol>{items}</ol>{tail}"
        )

    rows = "".join(
        f"<tr><td><code>{_escape(f.format_id)}</code></td><td>{_escape(f.ext)}</td>"
        f"<td>{_escape(f.resolution)}</td><td>{_escape(f.kind)}</td>"
        f"<td align='right'>{f.size_human}</td></tr>"
        for f in (info.best_video_formats()[:10] + info.best_audio_formats()[:4])
    )
    live = f"<p style='color:{theme.WARN}'>⚡ Прямой эфир</p>" if info.is_live else ""
    return (
        f"<h3>{_escape(info.title)}</h3>"
        f"<p style='color:{theme.MUTED}'>{_escape(info.uploader or '—')} · "
        f"{info.duration_human} · {_escape(info.extractor or '—')}</p>{live}"
        f"<table width='100%' cellpadding='4'>"
        f"<tr style='color:{theme.MUTED}'><th align='left'>формат</th><th align='left'>ext</th>"
        f"<th align='left'>разрешение</th><th align='left'>тип</th>"
        f"<th align='right'>размер</th></tr>{rows}</table>"
    )


def _reveal(path: str) -> None:
    """Открывает проводник с выделенным файлом (или просто папку)."""
    target = Path(path)
    if not target.exists():
        return
    try:
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(target)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(target)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))
    except OSError:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target.parent)))


def launch() -> int:
    """Запускает приложение. Возвращает код выхода."""
    from PySide6.QtWidgets import QApplication

    if sys.platform == "win32":
        # Чтобы Windows показывала свою иконку на панели задач, а не питоновскую.
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("cartel.grabber")
        except Exception:
            pass

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Cartel Grabber")
    app.setStyleSheet(theme.STYLESHEET)

    window = MainWindow()
    window.show()
    return app.exec()
