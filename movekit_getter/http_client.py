"""带随机等待、重试和流式下载能力的 HTTP 客户端。"""

from __future__ import annotations

import logging
import os
from pathlib import Path
import random
import time

import requests

from .config import HttpConfig
from .exceptions import FetchError

logger = logging.getLogger(__name__)


class HttpClient:
    def __init__(self, config: HttpConfig) -> None:
        self._config = config
        self._session = requests.Session()
        self._session.headers.update(
            {
                "User-Agent": config.user_agent,
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            }
        )

    def __enter__(self) -> "HttpClient":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()

    def close(self) -> None:
        self._session.close()

    @property
    def _total_attempts(self) -> int:
        return self._config.max_retries + 1

    def _wait_before_request(self) -> None:
        if self._config.delay_max_seconds <= 0:
            return
        delay = random.uniform(
            self._config.delay_min_seconds, self._config.delay_max_seconds
        )
        if delay > 0:
            logger.debug("随机等待 %.2f 秒后发起请求", delay)
            time.sleep(delay)

    def _wait_before_retry(self, failed_attempt: int, url: str, error: object) -> None:
        delay = self._config.retry_backoff_seconds * (2 ** (failed_attempt - 1))
        logger.warning(
            "请求失败（第 %d/%d 次尝试）: %s | 原因: %s%s",
            failed_attempt,
            self._total_attempts,
            url,
            error,
            f" | {delay:.2f} 秒后重试" if delay > 0 else "",
        )
        if delay > 0:
            time.sleep(delay)

    def fetch_html(self, url: str) -> str:
        last_error: Exception | None = None
        for attempt in range(1, self._total_attempts + 1):
            self._wait_before_request()
            try:
                with self._session.get(
                    url, timeout=self._config.timeout_seconds
                ) as response:
                    response.raise_for_status()
                    return response.content.decode("utf-8", errors="replace")
            except requests.RequestException as exc:
                last_error = exc
                if attempt >= self._total_attempts:
                    break
                self._wait_before_retry(attempt, url, exc)

        raise FetchError(
            f"请求失败（已尝试 {self._total_attempts} 次）: {url}: {last_error}"
        ) from last_error

    def download_file(self, url: str, destination: str | Path, chunk_size: int) -> int:
        destination = Path(destination)
        destination.parent.mkdir(parents=True, exist_ok=True)
        part_path = destination.with_name(destination.name + ".part")
        last_error: Exception | None = None

        for attempt in range(1, self._total_attempts + 1):
            self._wait_before_request()
            try:
                total = self._stream_to_file(url, part_path, chunk_size)
                os.replace(part_path, destination)
                return total
            except (requests.RequestException, FetchError, OSError) as exc:
                last_error = exc
                try:
                    part_path.unlink(missing_ok=True)
                except OSError:
                    pass
                if attempt >= self._total_attempts:
                    break
                self._wait_before_retry(attempt, url, exc)

        raise FetchError(
            f"下载失败（已尝试 {self._total_attempts} 次）: {url}: {last_error}"
        ) from last_error

    def _stream_to_file(self, url: str, part_path: Path, chunk_size: int) -> int:
        with self._session.get(
            url,
            timeout=self._config.timeout_seconds,
            stream=True,
            allow_redirects=True,
        ) as response:
            response.raise_for_status()

            content_type = (
                response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
            )
            if content_type and not (
                content_type.startswith("video/")
                or content_type in ("application/octet-stream", "binary/octet-stream")
            ):
                raise FetchError(
                    f"响应不是视频类型（Content-Type={content_type}）: {url}"
                )

            total = 0
            with part_path.open("wb") as file_handle:
                for chunk in response.iter_content(chunk_size=chunk_size):
                    if not chunk:
                        continue
                    file_handle.write(chunk)
                    total += len(chunk)

            if total == 0:
                raise FetchError(f"下载内容为空: {url}")
            return total
