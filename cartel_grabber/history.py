"""История загрузок в SQLite."""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from pathlib import Path

from .config import Settings
from .downloader import DownloadResult

SCHEMA = """
CREATE TABLE IF NOT EXISTS downloads (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    ts        REAL    NOT NULL,
    url       TEXT    NOT NULL,
    title     TEXT    NOT NULL DEFAULT '',
    filepath  TEXT    NOT NULL DEFAULT '',
    filesize  INTEGER NOT NULL DEFAULT 0,
    quality   TEXT    NOT NULL DEFAULT '',
    extractor TEXT    NOT NULL DEFAULT '',
    ok        INTEGER NOT NULL DEFAULT 1,
    error     TEXT    NOT NULL DEFAULT '',
    elapsed   REAL    NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_downloads_ts ON downloads(ts DESC);
"""


@dataclass
class HistoryRow:
    id: int
    ts: float
    url: str
    title: str
    filepath: str
    filesize: int
    quality: str
    extractor: str
    ok: bool
    error: str
    elapsed: float

    @property
    def when(self) -> str:
        return time.strftime("%Y-%m-%d %H:%M", time.localtime(self.ts))

    @property
    def exists(self) -> bool:
        return bool(self.filepath) and Path(self.filepath).exists()


class History:
    """Тонкая обёртка над SQLite. Открывает соединение на каждую операцию —
    так безопасно ходить из воркеров очереди."""

    def __init__(self, path: Path | None = None, settings: Settings | None = None):
        settings = settings or Settings()
        self.path = Path(path or settings.history_path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.executescript(SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, result: DownloadResult) -> int:
        with self._connect() as conn:
            cur = conn.execute(
                """INSERT INTO downloads
                   (ts, url, title, filepath, filesize, quality, extractor, ok, error, elapsed)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    time.time(),
                    result.url,
                    result.title,
                    result.filepath,
                    result.filesize,
                    result.quality,
                    result.extractor,
                    1 if result.ok else 0,
                    result.error,
                    result.elapsed,
                ),
            )
            return int(cur.lastrowid or 0)

    def recent(self, limit: int = 50, *, only_ok: bool = False) -> list[HistoryRow]:
        query = "SELECT * FROM downloads"
        if only_ok:
            query += " WHERE ok = 1"
        query += " ORDER BY ts DESC LIMIT ?"
        with self._connect() as conn:
            rows = conn.execute(query, (limit,)).fetchall()
        return [_row_to_history(r) for r in rows]

    def search(self, term: str, limit: int = 50) -> list[HistoryRow]:
        pattern = f"%{term}%"
        with self._connect() as conn:
            rows = conn.execute(
                """SELECT * FROM downloads
                   WHERE title LIKE ? OR url LIKE ?
                   ORDER BY ts DESC LIMIT ?""",
                (pattern, pattern, limit),
            ).fetchall()
        return [_row_to_history(r) for r in rows]

    def stats(self) -> dict:
        with self._connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS total,
                          SUM(ok) AS ok_count,
                          COALESCE(SUM(filesize), 0) AS bytes
                   FROM downloads"""
            ).fetchone()
        total = int(row["total"] or 0)
        ok_count = int(row["ok_count"] or 0)
        return {
            "total": total,
            "ok": ok_count,
            "failed": total - ok_count,
            "bytes": int(row["bytes"] or 0),
        }

    def clear(self) -> int:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM downloads")
            return cur.rowcount


def _row_to_history(row: sqlite3.Row) -> HistoryRow:
    return HistoryRow(
        id=row["id"],
        ts=row["ts"],
        url=row["url"],
        title=row["title"],
        filepath=row["filepath"],
        filesize=row["filesize"],
        quality=row["quality"],
        extractor=row["extractor"],
        ok=bool(row["ok"]),
        error=row["error"],
        elapsed=row["elapsed"],
    )
