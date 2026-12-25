"""项目内使用的数据结构。"""

from __future__ import annotations

from dataclasses import dataclass

STATUS_PENDING = "pending"
STATUS_DOWNLOADING = "downloading"
STATUS_DOWNLOADED = "downloaded"
STATUS_FAILED = "failed"


@dataclass(frozen=True)
class ExerciseLink:
    """从动作包列表页解析出的动作链接。"""

    page: int
    slug: str
    title: str
    detail_url: str


@dataclass(frozen=True)
class ExerciseRecord:
    """SQLite 中保存的动作记录。"""

    id: int
    page: int
    slug: str
    title: str
    detail_url: str
    video_url: str | None
    file_path: str | None
    file_size: int | None
    status: str
    attempts: int
    error: str | None


@dataclass
class CrawlStats:
    """一次运行的任务统计。"""

    pages_succeeded: int = 0
    pages_failed: int = 0
    downloaded: int = 0
    skipped: int = 0
    failed: int = 0
