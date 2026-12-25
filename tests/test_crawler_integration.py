import logging
import sqlite3
import tempfile
import unittest
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from movekit_getter.config import AppConfig, load_config
from movekit_getter.crawler import MoveKitCrawler
from movekit_getter.db import Database
from movekit_getter.downloader import VideoDownloader
from movekit_getter.http_client import HttpClient
from movekit_getter.models import CrawlStats, ExerciseRecord
from tests.support import StubHttpServer

PACK_HTML = """
<html><body>
<section id="animations">
  <div class="header">Every included exercise</div>
  <nav aria-label="Exercise list pages"><a href="?page=2">2</a></nav>
  <div data-pack-grid="true">
    <div><div><a href="/exercises/alpha#fromPack=pack-12&amp;packView=detail">
      <div><h3>Alpha Press</h3></div>
    </a></div></div>
    <div><div><a href="/exercises/beta#fromPack=pack-12&amp;packView=detail">
      <div><h3>Beta Row</h3></div>
    </a></div></div>
  </div>
  <nav aria-label="Exercise list pages"><a href="?page=1">1</a></nav>
</section>
</body></html>
""".encode("utf-8")

DETAIL_HTML = {
    "/exercises/alpha": b'<html><body><video src="/media/alpha.mp4" controls></video></body></html>',
    "/exercises/beta": b'<html><body><video src="/media/beta.mp4" controls></video></body></html>',
}


class CrawlerIntegrationTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        self.alpha_video_requests = 0

        self.server = StubHttpServer(self._respond)
        self.server.start()
        self.addCleanup(self.server.stop)
        self.base_url = self.server.base_url

        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def _respond(self, raw_path: str) -> tuple[int, dict[str, str], bytes]:
        parsed = urlparse(raw_path)
        path = parsed.path

        if path == "/packs/complete-exercise-library":
            page = int(parse_qs(parsed.query).get("page", ["1"])[0])
            if page == 1:
                return 200, {}, PACK_HTML
            return 503, {}, b"page unavailable"

        if path in DETAIL_HTML:
            return 200, {}, DETAIL_HTML[path]

        if path == "/media/alpha.mp4":
            self.alpha_video_requests += 1
            if self.alpha_video_requests == 1:
                return 503, {"Content-Type": "text/html"}, b"<html>busy</html>"
            return 200, {"Content-Type": "video/mp4"}, b"ALPHA-VIDEO-DATA"

        if path == "/media/beta.mp4":
            return 200, {"Content-Type": "video/mp4"}, b"BETA-VIDEO-DATA"

        return 404, {}, b"not found"

    def _write_config(self, end_page: int = 1) -> Path:
        content = f"""
[crawler]
pack_url_template = "{self.base_url}/packs/complete-exercise-library?page={{page}}"
start_page = 1
end_page = {end_page}

[http]
timeout_seconds = 5
max_retries = 2
retry_backoff_seconds = 0.0
delay_min_seconds = 0.0
delay_max_seconds = 0.0
user_agent = "MoveKitGetterTest/0.1"

[download]
output_dir = "downloads"
chunk_size = 1024

[storage]
database_path = "data/test.db"
"""
        path = self.tmp_path / "config.toml"
        path.write_text(content, encoding="utf-8")
        return path

    def _run_once(
        self, config_path: Path
    ) -> tuple[AppConfig, CrawlStats, dict[str, int], dict[str, Any]]:
        config = load_config(config_path)
        with Database(config.storage.database_path) as db:
            with HttpClient(config.http) as http:
                downloader = VideoDownloader(config.download, http)
                crawler = MoveKitCrawler(config, http, db, downloader)
                stats = crawler.run()
                counts = db.count_exercises_by_status()
                records: dict[str, ExerciseRecord | None] = {
                    slug: db.get_exercise(slug) for slug in ("alpha", "beta")
                }
        return config, stats, counts, records

    def _media_requests(self) -> list[str]:
        return [item for item in self.server.requests if item.startswith("/media/")]

    def test_download_retry_skip_and_redownload_missing_file(self) -> None:
        config_path = self._write_config(end_page=1)

        config, stats, counts, records = self._run_once(config_path)
        self.assertEqual(
            (stats.pages_succeeded, stats.pages_failed, stats.downloaded, stats.skipped, stats.failed),
            (1, 0, 2, 0, 0),
        )
        self.assertEqual(counts, {"downloaded": 2})

        alpha_file = config.download.output_dir / "Alpha Press.mp4"
        beta_file = config.download.output_dir / "Beta Row.mp4"
        self.assertEqual(alpha_file.read_bytes(), b"ALPHA-VIDEO-DATA")
        self.assertEqual(beta_file.read_bytes(), b"BETA-VIDEO-DATA")
        self.assertEqual(list(config.download.output_dir.glob("*.part")), [])
        self.assertEqual(self.alpha_video_requests, 2)

        alpha = records["alpha"]
        beta = records["beta"]
        self.assertIsNotNone(alpha)
        self.assertIsNotNone(beta)
        assert alpha is not None and beta is not None
        self.assertEqual(alpha.status, "downloaded")
        self.assertEqual(alpha.attempts, 1)
        self.assertEqual(alpha.title, "Alpha Press")
        self.assertEqual(alpha.video_url, self.base_url + "/media/alpha.mp4")
        self.assertEqual(Path(alpha.file_path), alpha_file)
        self.assertEqual(alpha.file_size, len(b"ALPHA-VIDEO-DATA"))
        self.assertIsNone(alpha.error)
        self.assertEqual(beta.status, "downloaded")

        # 第二次运行：文件均在，应全部跳过，不再请求媒体地址
        media_before = len(self._media_requests())
        _, stats, counts, _ = self._run_once(config_path)
        self.assertEqual(
            (stats.pages_succeeded, stats.downloaded, stats.skipped, stats.failed),
            (1, 0, 2, 0),
        )
        self.assertEqual(counts, {"downloaded": 2})
        self.assertEqual(len(self._media_requests()), media_before)

        # 第三次运行：删除 alpha 视频，仅重新下载 alpha
        alpha_file.unlink()
        _, stats, counts, records = self._run_once(config_path)
        self.assertEqual(
            (stats.pages_succeeded, stats.downloaded, stats.skipped, stats.failed),
            (1, 1, 1, 0),
        )
        self.assertEqual(counts, {"downloaded": 2})
        self.assertEqual(alpha_file.read_bytes(), b"ALPHA-VIDEO-DATA")
        self.assertEqual(self.alpha_video_requests, 3)
        self.assertEqual(records["alpha"].attempts, 2)
        self.assertEqual(records["beta"].attempts, 1)

    def test_failed_page_does_not_abort_other_pages(self) -> None:
        config_path = self._write_config(end_page=2)

        config, stats, counts, records = self._run_once(config_path)
        self.assertEqual(
            (stats.pages_succeeded, stats.pages_failed, stats.downloaded, stats.skipped, stats.failed),
            (1, 1, 2, 0, 0),
        )
        self.assertEqual(counts, {"downloaded": 2})
        self.assertTrue(records["alpha"].file_path.endswith("Alpha Press.mp4"))
        self.assertEqual(
            self.server.requests.count("/packs/complete-exercise-library?page=2"), 3
        )

        connection = sqlite3.connect(config.storage.database_path)
        connection.row_factory = sqlite3.Row
        try:
            page1 = connection.execute("SELECT * FROM pages WHERE page = 1").fetchone()
            page2 = connection.execute("SELECT * FROM pages WHERE page = 2").fetchone()
        finally:
            connection.close()

        self.assertEqual(page1["status"], "success")
        self.assertEqual(page1["exercise_count"], 2)
        self.assertEqual(page2["status"], "failed")
        self.assertEqual(page2["attempts"], 1)
        self.assertIn("503", page2["error"] or "")


if __name__ == "__main__":
    unittest.main()
