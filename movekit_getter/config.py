"""加载并校验 TOML 配置文件。"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import tomllib
from typing import Any
from urllib.parse import urlparse

from .exceptions import ConfigError


@dataclass(frozen=True)
class CrawlerConfig:
    pack_url_template: str
    start_page: int
    end_page: int


@dataclass(frozen=True)
class HttpConfig:
    timeout_seconds: float
    max_retries: int
    retry_backoff_seconds: float
    delay_min_seconds: float
    delay_max_seconds: float
    user_agent: str


@dataclass(frozen=True)
class DownloadConfig:
    output_dir: Path
    chunk_size: int


@dataclass(frozen=True)
class StorageConfig:
    database_path: Path


@dataclass(frozen=True)
class AppConfig:
    crawler: CrawlerConfig
    http: HttpConfig
    download: DownloadConfig
    storage: StorageConfig
    source_path: Path

    def pack_url(self, page: int) -> str:
        return self.crawler.pack_url_template.format(page=page)


def _section(raw: dict[str, Any], name: str) -> dict[str, Any]:
    value = raw.get(name)
    if not isinstance(value, dict):
        raise ConfigError(f"配置文件缺少 [{name}] 配置段")
    return value


def _require(section: dict[str, Any], section_name: str, key: str) -> Any:
    if key not in section:
        raise ConfigError(f"配置文件缺少 [{section_name}].{key}")
    return section[key]


def _string(section: dict[str, Any], section_name: str, key: str) -> str:
    value = _require(section, section_name, key)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"[{section_name}].{key} 必须是非空字符串")
    return value.strip()


def _number(
    section: dict[str, Any],
    section_name: str,
    key: str,
    *,
    integer: bool = False,
    minimum: float | None = None,
) -> int | float:
    value = _require(section, section_name, key)
    allowed_types: tuple[type, ...] = (int,) if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, allowed_types):
        expected = "整数" if integer else "数字"
        raise ConfigError(f"[{section_name}].{key} 必须是{expected}")
    result: int | float = int(value) if integer else float(value)
    if minimum is not None and result < minimum:
        raise ConfigError(f"[{section_name}].{key} 不能小于 {minimum}")
    return result


def _resolve_path(base_dir: Path, raw_path: str) -> Path:
    path = Path(raw_path).expanduser()
    if not path.is_absolute():
        path = base_dir / path
    return path.resolve()


def load_config(path: str | Path) -> AppConfig:
    config_path = Path(path).expanduser().resolve()
    try:
        raw = tomllib.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise ConfigError(f"配置文件不存在: {config_path}") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"配置文件 TOML 格式错误: {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"无法读取配置文件 {config_path}: {exc}") from exc

    base_dir = config_path.parent

    crawler_raw = _section(raw, "crawler")
    http_raw = _section(raw, "http")
    download_raw = _section(raw, "download")
    storage_raw = _section(raw, "storage")

    pack_url_template = _string(crawler_raw, "crawler", "pack_url_template")
    if "{page}" not in pack_url_template:
        raise ConfigError("[crawler].pack_url_template 必须包含 {page} 占位符")

    start_page = int(_number(crawler_raw, "crawler", "start_page", integer=True, minimum=1))
    end_page = int(_number(crawler_raw, "crawler", "end_page", integer=True, minimum=1))
    if end_page < start_page:
        raise ConfigError("[crawler].end_page 必须大于或等于 [crawler].start_page")

    sample_url = pack_url_template.format(page=start_page)
    parsed_sample = urlparse(sample_url)
    if parsed_sample.scheme not in ("http", "https") or not parsed_sample.netloc:
        raise ConfigError("[crawler].pack_url_template 必须是有效的 http/https 地址")

    timeout_seconds = float(_number(http_raw, "http", "timeout_seconds", minimum=0.1))
    max_retries = int(_number(http_raw, "http", "max_retries", integer=True, minimum=0))
    retry_backoff_seconds = float(
        _number(http_raw, "http", "retry_backoff_seconds", minimum=0)
    )
    delay_min_seconds = float(_number(http_raw, "http", "delay_min_seconds", minimum=0))
    delay_max_seconds = float(_number(http_raw, "http", "delay_max_seconds", minimum=0))
    if delay_max_seconds < delay_min_seconds:
        raise ConfigError(
            "[http].delay_max_seconds 必须大于或等于 [http].delay_min_seconds"
        )
    user_agent = _string(http_raw, "http", "user_agent")

    output_dir = _resolve_path(
        base_dir, _string(download_raw, "download", "output_dir")
    )
    chunk_size = int(
        _number(download_raw, "download", "chunk_size", integer=True, minimum=1)
    )

    database_path = _resolve_path(
        base_dir, _string(storage_raw, "storage", "database_path")
    )

    return AppConfig(
        crawler=CrawlerConfig(
            pack_url_template=pack_url_template,
            start_page=start_page,
            end_page=end_page,
        ),
        http=HttpConfig(
            timeout_seconds=timeout_seconds,
            max_retries=max_retries,
            retry_backoff_seconds=retry_backoff_seconds,
            delay_min_seconds=delay_min_seconds,
            delay_max_seconds=delay_max_seconds,
            user_agent=user_agent,
        ),
        download=DownloadConfig(output_dir=output_dir, chunk_size=chunk_size),
        storage=StorageConfig(database_path=database_path),
        source_path=config_path,
    )
