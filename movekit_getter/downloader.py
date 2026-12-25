"""视频下载与保存路径管理。"""

from __future__ import annotations

from pathlib import Path
import re

from .config import DownloadConfig
from .http_client import HttpClient

_INVALID_FILENAME_REPLACEMENTS = str.maketrans(
    {
        "/": "-",
        "\\": "-",
        ":": " - ",
        "*": "",
        "?": "",
        '"': "",
        "<": "",
        ">": "",
        "|": "-",
    }
)
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")
_WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
_MAX_FILENAME_LENGTH = 200


def sanitize_filename(name: str) -> str:
    """把动作名称转换为 Windows 下合法且尽量保留原名的文件名。"""
    safe_name = _CONTROL_CHARS.sub("", name).translate(_INVALID_FILENAME_REPLACEMENTS)
    safe_name = " ".join(safe_name.split()).strip(" .")
    safe_name = safe_name[:_MAX_FILENAME_LENGTH].rstrip(" .")
    if not safe_name:
        safe_name = "video"
    if safe_name.upper() in _WINDOWS_RESERVED_NAMES:
        safe_name = f"_{safe_name}"
    return safe_name


class VideoDownloader:
    def __init__(self, config: DownloadConfig, http: HttpClient) -> None:
        self._config = config
        self._http = http
        self._config.output_dir.mkdir(parents=True, exist_ok=True)

    def target_path(self, name: str) -> Path:
        return self._config.output_dir / f"{sanitize_filename(name)}.mp4"

    def download(self, video_url: str, name: str) -> tuple[Path, int]:
        target = self.target_path(name)
        size = self._http.download_file(video_url, target, self._config.chunk_size)
        return target, size
