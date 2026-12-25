"""爬虫编排：逐页解析动作链接、访问详情页并下载视频。"""

from __future__ import annotations

import logging
from pathlib import Path

from .config import AppConfig
from .db import Database
from .downloader import VideoDownloader
from .exceptions import FetchError, ParseError
from .http_client import HttpClient
from .models import (
    CrawlStats,
    ExerciseLink,
    ExerciseRecord,
    STATUS_DOWNLOADED,
)
from .parser import parse_pack_page, parse_video_url

logger = logging.getLogger(__name__)


class MoveKitCrawler:
    def __init__(
        self,
        config: AppConfig,
        http: HttpClient,
        db: Database,
        downloader: VideoDownloader,
    ) -> None:
        self._config = config
        self._http = http
        self._db = db
        self._downloader = downloader

    def run(self) -> CrawlStats:
        stats = CrawlStats()
        start_page = self._config.crawler.start_page
        end_page = self._config.crawler.end_page
        logger.info("开始抓取动作包，页码范围 %d-%d", start_page, end_page)

        for page in range(start_page, end_page + 1):
            self._crawl_page(page, stats)

        logger.info(
            "本次运行结束: 成功页=%d 失败页=%d 新下载=%d 跳过=%d 失败动作=%d",
            stats.pages_succeeded,
            stats.pages_failed,
            stats.downloaded,
            stats.skipped,
            stats.failed,
        )
        counts = self._db.count_exercises_by_status()
        summary = ", ".join(f"{name}={count}" for name, count in sorted(counts.items()))
        logger.info("数据库动作状态统计: %s", summary or "暂无记录")
        return stats

    def _crawl_page(self, page: int, stats: CrawlStats) -> None:
        page_url = self._config.pack_url(page)
        logger.info("抓取列表页 %d/%d: %s", page, self._config.crawler.end_page, page_url)

        try:
            html = self._http.fetch_html(page_url)
            exercises = parse_pack_page(html, page_url, page)
        except (FetchError, ParseError) as exc:
            self._db.record_page_failure(page, page_url, str(exc))
            stats.pages_failed += 1
            logger.error("第 %d 页抓取失败: %s", page, exc)
            return

        self._db.record_page_success(page, page_url, len(exercises))
        self._db.upsert_exercises(page, exercises)
        stats.pages_succeeded += 1
        logger.info("第 %d 页发现 %d 个动作", page, len(exercises))

        for exercise in exercises:
            self._process_exercise(exercise, stats)

    def _process_exercise(self, exercise: ExerciseLink, stats: CrawlStats) -> None:
        record = self._db.get_exercise(exercise.slug)
        if self._is_downloaded(record):
            stats.skipped += 1
            logger.info("[跳过] %s 已下载: %s", exercise.slug, record.file_path)
            return

        self._db.mark_exercise_downloading(exercise.slug, exercise.detail_url)
        try:
            detail_html = self._http.fetch_html(exercise.detail_url)
            video_url = parse_video_url(detail_html, exercise.detail_url)
            self._db.set_exercise_video_url(exercise.slug, video_url)
            path, size = self._downloader.download(
                video_url, exercise.title or exercise.slug
            )
        except (FetchError, ParseError, OSError) as exc:
            self._db.mark_exercise_failed(exercise.slug, f"{type(exc).__name__}: {exc}")
            stats.failed += 1
            logger.error("[失败] %s: %s", exercise.slug, exc)
            return

        self._db.mark_exercise_downloaded(exercise.slug, video_url, str(path), size)
        stats.downloaded += 1
        logger.info("[完成] %s -> %s (%.1f KB)", exercise.slug, path, size / 1024)

    def _is_downloaded(self, record: ExerciseRecord | None) -> bool:
        if record is None or record.status != STATUS_DOWNLOADED or not record.file_path:
            return False
        path = Path(record.file_path)
        try:
            if not path.is_file():
                return False
            size = path.stat().st_size
        except OSError:
            return False
        if size <= 0:
            return False
        return record.file_size is None or size == record.file_size
