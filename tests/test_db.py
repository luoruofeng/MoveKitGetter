import sqlite3
import tempfile
import unittest
from pathlib import Path

from movekit_getter.db import Database
from movekit_getter.models import ExerciseLink


class DatabaseTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self.db_path = self.tmp_path / "data" / "movekit.db"

    def _exercise(self, slug: str, title: str) -> ExerciseLink:
        return ExerciseLink(
            page=1,
            slug=slug,
            title=title,
            detail_url=f"https://movekit.com/exercises/{slug}",
        )

    def test_exercise_lifecycle_and_summary(self) -> None:
        with Database(self.db_path) as db:
            db.record_page_success(1, "https://movekit.com/packs?page=1", 2)
            db.upsert_exercises(
                1,
                [
                    self._exercise("alpha", "Alpha Press"),
                    self._exercise("beta", "Beta Row"),
                ],
            )

            alpha = db.get_exercise("alpha")
            self.assertIsNotNone(alpha)
            assert alpha is not None
            self.assertEqual(alpha.status, "pending")
            self.assertEqual(alpha.attempts, 0)

            db.mark_exercise_downloading("alpha", alpha.detail_url)
            alpha = db.get_exercise("alpha")
            assert alpha is not None
            self.assertEqual(alpha.status, "downloading")
            self.assertEqual(alpha.attempts, 1)

            db.set_exercise_video_url("alpha", "https://movekit.com/media/alpha.mp4")
            db.mark_exercise_failed("alpha", "FetchError: 下载超时")
            alpha = db.get_exercise("alpha")
            assert alpha is not None
            self.assertEqual(alpha.status, "failed")
            self.assertEqual(alpha.error, "FetchError: 下载超时")
            self.assertEqual(alpha.video_url, "https://movekit.com/media/alpha.mp4")
            self.assertEqual(alpha.attempts, 1)

            db.mark_exercise_downloading("alpha", alpha.detail_url)
            db.mark_exercise_downloaded(
                "alpha", "https://movekit.com/media/alpha.mp4", "/tmp/alpha.mp4", 2048
            )
            alpha = db.get_exercise("alpha")
            assert alpha is not None
            self.assertEqual(alpha.status, "downloaded")
            self.assertEqual(alpha.attempts, 2)
            self.assertIsNone(alpha.error)
            self.assertEqual(alpha.file_path, "/tmp/alpha.mp4")
            self.assertEqual(alpha.file_size, 2048)

            # 重复抓取列表时更新标题，但保留已下载状态
            db.upsert_exercises(
                1,
                [
                    self._exercise("alpha", "Alpha Press Updated"),
                    self._exercise("gamma", "Gamma Curl"),
                ],
            )
            alpha = db.get_exercise("alpha")
            assert alpha is not None
            self.assertEqual(alpha.title, "Alpha Press Updated")
            self.assertEqual(alpha.status, "downloaded")
            self.assertEqual(db.get_exercise("gamma").status, "pending")
            self.assertEqual(
                db.count_exercises_by_status(),
                {"pending": 2, "downloaded": 1},
            )

    def test_page_attempts_and_failure_records(self) -> None:
        with Database(self.db_path) as db:
            db.record_page_success(1, "https://movekit.com/packs?page=1", 24)
            db.record_page_success(1, "https://movekit.com/packs?page=1", 24)
            db.record_page_failure(2, "https://movekit.com/packs?page=2", "x" * 1500)
            db.record_page_failure(2, "https://movekit.com/packs?page=2", "第二次失败")
            db.record_page_success(2, "https://movekit.com/packs?page=2", 24)

        connection = sqlite3.connect(self.db_path)
        connection.row_factory = sqlite3.Row
        try:
            page1 = connection.execute("SELECT * FROM pages WHERE page = 1").fetchone()
            page2 = connection.execute("SELECT * FROM pages WHERE page = 2").fetchone()
        finally:
            connection.close()

        self.assertEqual(page1["status"], "success")
        self.assertEqual(page1["attempts"], 2)
        self.assertEqual(page1["exercise_count"], 24)
        self.assertIsNone(page1["error"])
        self.assertIsNotNone(page1["fetched_at"])

        self.assertEqual(page2["status"], "success")
        self.assertEqual(page2["attempts"], 3)
        self.assertIsNone(page2["error"])
        self.assertEqual(page2["exercise_count"], 24)


if __name__ == "__main__":
    unittest.main()
