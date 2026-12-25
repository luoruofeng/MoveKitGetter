import logging
import tempfile
import unittest
from pathlib import Path

from movekit_getter.config import HttpConfig
from movekit_getter.exceptions import FetchError
from movekit_getter.http_client import HttpClient
from tests.support import StubHttpServer


def make_http_config(max_retries: int = 2) -> HttpConfig:
    return HttpConfig(
        timeout_seconds=2.0,
        max_retries=max_retries,
        retry_backoff_seconds=0.0,
        delay_min_seconds=0.0,
        delay_max_seconds=0.0,
        user_agent="MoveKitGetterTest/0.1",
    )


class HttpClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)

    def test_fetch_html_retries_then_succeeds(self) -> None:
        calls = {"count": 0}

        def responder(path: str) -> tuple[int, dict[str, str], bytes]:
            calls["count"] += 1
            if calls["count"] == 1:
                return 503, {}, b"temporarily unavailable"
            return 200, {}, b"<html><body>ok</body></html>"

        with StubHttpServer(responder) as server:
            with HttpClient(make_http_config(max_retries=2)) as client:
                content = client.fetch_html(server.base_url + "/flaky")

        self.assertIn("ok", content)
        self.assertEqual(calls["count"], 2)
        self.assertEqual(server.requests, ["/flaky", "/flaky"])

    def test_fetch_html_raises_after_retries_exhausted(self) -> None:
        def responder(path: str) -> tuple[int, dict[str, str], bytes]:
            return 503, {}, b"still unavailable"

        with StubHttpServer(responder) as server:
            with HttpClient(make_http_config(max_retries=2)) as client:
                with self.assertRaisesRegex(FetchError, "已尝试 3 次"):
                    client.fetch_html(server.base_url + "/down")

        self.assertEqual(len(server.requests), 3)

    def test_download_file_streams_and_replaces_part_file(self) -> None:
        payload = b"FAKE-VIDEO-BYTES" * 100

        def responder(path: str) -> tuple[int, dict[str, str], bytes]:
            return 200, {"Content-Type": "video/mp4"}, payload

        destination = self.tmp_path / "nested" / "alpha.mp4"
        with StubHttpServer(responder) as server:
            with HttpClient(make_http_config()) as client:
                size = client.download_file(
                    server.base_url + "/media/alpha.mp4", destination, chunk_size=128
                )

        self.assertEqual(size, len(payload))
        self.assertEqual(destination.read_bytes(), payload)
        self.assertFalse(destination.with_name(destination.name + ".part").exists())

    def test_download_retries_after_server_error(self) -> None:
        calls = {"count": 0}
        payload = b"RETRIED-VIDEO"

        def responder(path: str) -> tuple[int, dict[str, str], bytes]:
            calls["count"] += 1
            if calls["count"] == 1:
                return 503, {"Content-Type": "text/html"}, b"<html>busy</html>"
            return 200, {"Content-Type": "video/mp4"}, payload

        destination = self.tmp_path / "alpha.mp4"
        with StubHttpServer(responder) as server:
            with HttpClient(make_http_config(max_retries=2)) as client:
                size = client.download_file(
                    server.base_url + "/media/alpha.mp4", destination, chunk_size=1024
                )

        self.assertEqual(size, len(payload))
        self.assertEqual(destination.read_bytes(), payload)
        self.assertEqual(calls["count"], 2)

    def test_download_rejects_non_video_response(self) -> None:
        def responder(path: str) -> tuple[int, dict[str, str], bytes]:
            return 200, {"Content-Type": "text/html; charset=utf-8"}, b"<html>login</html>"

        destination = self.tmp_path / "alpha.mp4"
        part_path = destination.with_name(destination.name + ".part")
        with StubHttpServer(responder) as server:
            with HttpClient(make_http_config(max_retries=1)) as client:
                with self.assertRaisesRegex(FetchError, "不是视频类型"):
                    client.download_file(
                        server.base_url + "/media/alpha.mp4", destination, chunk_size=1024
                    )

        self.assertEqual(len(server.requests), 2)
        self.assertFalse(destination.exists())
        self.assertFalse(part_path.exists())


if __name__ == "__main__":
    unittest.main()
