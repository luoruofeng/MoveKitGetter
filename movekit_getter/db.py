"""SQLite 持久化层，记录页面与动作的抓取、下载状态。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
import sqlite3
from typing import Sequence

from .models import (
    ExerciseLink,
    ExerciseRecord,
    STATUS_DOWNLOADED,
    STATUS_DOWNLOADING,
    STATUS_FAILED,
    STATUS_PENDING,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS pages (
    page INTEGER PRIMARY KEY,
    url TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'success', 'failed')),
    exercise_count INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    fetched_at TEXT,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS exercises (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    page INTEGER NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    title TEXT NOT NULL,
    detail_url TEXT NOT NULL,
    video_url TEXT,
    file_path TEXT,
    file_size INTEGER,
    status TEXT NOT NULL DEFAULT 'pending'
        CHECK (status IN ('pending', 'downloading', 'downloaded', 'failed')),
    attempts INTEGER NOT NULL DEFAULT 0,
    error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    downloaded_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_exercises_status ON exercises (status);
CREATE INDEX IF NOT EXISTS idx_exercises_page ON exercises (page);
"""


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _short_error(error: str, limit: int = 1000) -> str:
    return error if len(error) <= limit else error[: limit - 3] + "..."


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._conn.close()

    def _init_schema(self) -> None:
        with self._conn:
            self._conn.executescript(_SCHEMA)

    def record_page_success(self, page: int, url: str, exercise_count: int) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO pages (
                    page, url, status, exercise_count, attempts, error, fetched_at, updated_at
                ) VALUES (?, ?, 'success', ?, 1, NULL, ?, ?)
                ON CONFLICT(page) DO UPDATE SET
                    url = excluded.url,
                    status = 'success',
                    exercise_count = excluded.exercise_count,
                    attempts = pages.attempts + 1,
                    error = NULL,
                    fetched_at = excluded.fetched_at,
                    updated_at = excluded.updated_at
                """,
                (page, url, exercise_count, now, now),
            )

    def record_page_failure(self, page: int, url: str, error: str) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO pages (page, url, status, attempts, error, updated_at)
                VALUES (?, ?, 'failed', 1, ?, ?)
                ON CONFLICT(page) DO UPDATE SET
                    url = excluded.url,
                    status = 'failed',
                    attempts = pages.attempts + 1,
                    error = excluded.error,
                    updated_at = excluded.updated_at
                """,
                (page, url, _short_error(error), now),
            )

    def upsert_exercises(self, page: int, exercises: Sequence[ExerciseLink]) -> None:
        if not exercises:
            return
        now = _utc_now()
        rows = [
            (page, item.slug, item.title, item.detail_url, STATUS_PENDING, now, now)
            for item in exercises
        ]
        with self._conn:
            self._conn.executemany(
                """
                INSERT INTO exercises (
                    page, slug, title, detail_url, status, attempts, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(slug) DO UPDATE SET
                    page = excluded.page,
                    title = excluded.title,
                    detail_url = excluded.detail_url,
                    updated_at = excluded.updated_at
                """,
                rows,
            )

    def get_exercise(self, slug: str) -> ExerciseRecord | None:
        row = self._conn.execute(
            """
            SELECT id, page, slug, title, detail_url, video_url, file_path, file_size,
                   status, attempts, error
            FROM exercises
            WHERE slug = ?
            """,
            (slug,),
        ).fetchone()
        if row is None:
            return None
        return ExerciseRecord(
            id=row["id"],
            page=row["page"],
            slug=row["slug"],
            title=row["title"],
            detail_url=row["detail_url"],
            video_url=row["video_url"],
            file_path=row["file_path"],
            file_size=row["file_size"],
            status=row["status"],
            attempts=row["attempts"],
            error=row["error"],
        )

    def mark_exercise_downloading(self, slug: str, detail_url: str) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE exercises
                SET status = ?, detail_url = ?, attempts = attempts + 1,
                    error = NULL, updated_at = ?
                WHERE slug = ?
                """,
                (STATUS_DOWNLOADING, detail_url, now, slug),
            )

    def set_exercise_video_url(self, slug: str, video_url: str) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                "UPDATE exercises SET video_url = ?, updated_at = ? WHERE slug = ?",
                (video_url, now, slug),
            )

    def mark_exercise_downloaded(
        self, slug: str, video_url: str, file_path: str, file_size: int
    ) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE exercises
                SET status = ?, video_url = ?, file_path = ?, file_size = ?,
                    error = NULL, downloaded_at = ?, updated_at = ?
                WHERE slug = ?
                """,
                (STATUS_DOWNLOADED, video_url, file_path, file_size, now, now, slug),
            )

    def mark_exercise_failed(self, slug: str, error: str) -> None:
        now = _utc_now()
        with self._conn:
            self._conn.execute(
                """
                UPDATE exercises
                SET status = ?, error = ?, updated_at = ?
                WHERE slug = ?
                """,
                (STATUS_FAILED, _short_error(error), now, slug),
            )

    def count_exercises_by_status(self) -> dict[str, int]:
        rows = self._conn.execute(
            "SELECT status, COUNT(*) AS count FROM exercises GROUP BY status"
        ).fetchall()
        return {row["status"]: row["count"] for row in rows}
