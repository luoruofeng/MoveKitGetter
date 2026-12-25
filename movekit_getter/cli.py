"""命令行入口。"""

from __future__ import annotations

import argparse
import logging
from pathlib import Path
import sys

from .config import load_config
from .crawler import MoveKitCrawler
from .db import Database
from .downloader import VideoDownloader
from .exceptions import ConfigError, MoveKitError
from .http_client import HttpClient

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_CONFIG_PATH = PROJECT_ROOT / "config.toml"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="抓取 MoveKit 动作包并下载动作视频"
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"配置文件路径（默认: {DEFAULT_CONFIG_PATH}）",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    logger = logging.getLogger("movekit_getter.cli")

    try:
        config = load_config(args.config)
    except ConfigError as exc:
        logger.error("配置错误: %s", exc)
        return 2

    logger.info("配置文件: %s", config.source_path)
    logger.info("保存目录: %s", config.download.output_dir)
    logger.info("SQLite 数据库: %s", config.storage.database_path)

    try:
        with Database(config.storage.database_path) as db:
            with HttpClient(config.http) as http:
                downloader = VideoDownloader(config.download, http)
                crawler = MoveKitCrawler(config, http, db, downloader)
                stats = crawler.run()
    except KeyboardInterrupt:
        logger.warning("用户中断，已下载的数据已保存")
        return 130
    except (MoveKitError, OSError) as exc:
        logger.error("运行失败: %s", exc)
        return 1
    except Exception:
        logger.exception("未预期错误")
        return 1

    if stats.pages_failed or stats.failed:
        logger.warning(
            "存在失败任务（失败页=%d，失败动作=%d），重新运行可继续重试",
            stats.pages_failed,
            stats.failed,
        )
        return 1
    logger.info("全部任务完成")
    return 0


if __name__ == "__main__":
    sys.exit(main())
