"""抓取每个动作详情页上的官方器械标签，缓存到 data/exercise_metadata.json。

详情页的 "Details" 区块会列出 Equipment（可多选）、Movement、Difficulty，
例如 Barbell Bench Press 的 Equipment 是 "Barbell, Bench"。
脚本可重复运行：已抓取到的动作会跳过，只补缺失的条目。

用法：
    .\\.venv\\Scripts\\python.exe fetch_exercise_metadata.py
    .\\.venv\\Scripts\\python.exe fetch_exercise_metadata.py --workers 3
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import json
import random
import re
import sqlite3
import sys
import threading
import time
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent
DEFAULT_DB = ROOT / "data" / "movekit.db"
DEFAULT_OUTPUT = ROOT / "data" / "exercise_metadata.json"
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
)

_DETAIL_ROW_RE = re.compile(
    r"<span[^>]*>(Equipment|Movement|Difficulty)</span>"
    r"<span[^>]*>([^<]+)</span>"
)
_thread_local = threading.local()


def get_session() -> requests.Session:
    """每个工作线程使用独立 Session，避免 requests.Session 的线程安全问题。"""
    session = getattr(_thread_local, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": USER_AGENT,
                "Accept-Language": "en-US,en;q=0.9,zh-CN;q=0.8",
            }
        )
        _thread_local.session = session
    return session


def load_exercises(db_path: Path) -> list[dict[str, str]]:
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        rows = connection.execute(
            "SELECT slug, title, detail_url FROM exercises ORDER BY page, id"
        ).fetchall()
    finally:
        connection.close()
    return [{"slug": row["slug"], "title": row["title"], "detail_url": row["detail_url"]} for row in rows]


def parse_metadata(html: str) -> dict[str, Any]:
    values = {label.lower(): value.strip() for label, value in _DETAIL_ROW_RE.findall(html)}
    equipment_raw = values.get("equipment")
    if not equipment_raw:
        raise ValueError("页面中没有找到 Equipment 字段")
    return {
        "equipment": [item.strip() for item in equipment_raw.split(",") if item.strip()],
        "movement": values.get("movement"),
        "difficulty": values.get("difficulty"),
    }


def fetch_one(
    exercise: dict[str, str],
    attempts: int,
    timeout: float,
    delay_range: tuple[float, float],
) -> dict[str, Any]:
    url = exercise["detail_url"]
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        time.sleep(random.uniform(*delay_range))
        try:
            response = get_session().get(url, timeout=timeout)
            response.raise_for_status()
            metadata = parse_metadata(response.text)
            metadata.update(
                {
                    "slug": exercise["slug"],
                    "title": exercise["title"],
                    "detail_url": url,
                    "fetched_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                }
            )
            return metadata
        except Exception as exc:  # 网络异常或页面结构变化都重试
            last_error = exc
            if attempt < attempts:
                wait = min(30.0, 1.5 * (2 ** (attempt - 1))) + random.uniform(0, 1.0)
                time.sleep(wait)
    raise RuntimeError(f"{exercise['slug']}: 连续 {attempts} 次失败: {last_error}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument("--attempts", type=int, default=6)
    parser.add_argument("--timeout", type=float, default=30.0)
    parser.add_argument("--delay-min", type=float, default=0.35)
    parser.add_argument("--delay-max", type=float, default=0.75)
    parser.add_argument("--fresh", action="store_true", help="忽略已有缓存，全部重新抓取")
    args = parser.parse_args()

    exercises = load_exercises(args.db)
    cache: dict[str, dict[str, Any]] = {}
    if args.output.exists() and not args.fresh:
        try:
            cache = json.loads(args.output.read_text(encoding="utf-8")).get("exercises", {})
        except (OSError, json.JSONDecodeError):
            cache = {}

    pending = [
        exercise
        for exercise in exercises
        if not cache.get(exercise["slug"], {}).get("equipment")
    ]
    already = len(exercises) - len(pending)
    print(f"动作总数: {len(exercises)}，已有标签: {already}，待抓取: {len(pending)}", flush=True)
    if not pending:
        return 0

    lock = threading.Lock()
    failures: list[str] = []
    completed = 0

    def persist() -> None:
        payload = {
            "source": "MoveKit exercise detail pages (Equipment field)",
            "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "exercises": cache,
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temp = args.output.with_name(args.output.name + ".tmp")
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(args.output)

    with ThreadPoolExecutor(max_workers=max(1, args.workers)) as executor:
        futures = {
            executor.submit(
                fetch_one,
                exercise,
                args.attempts,
                args.timeout,
                (args.delay_min, args.delay_max),
            ): exercise
            for exercise in pending
        }
        for future in as_completed(futures):
            exercise = futures[future]
            completed += 1
            try:
                record = future.result()
                with lock:
                    cache[record["slug"]] = record
            except Exception as exc:
                failures.append(exercise["slug"])
                print(f"[失败] {exc}", flush=True)
            if completed % 25 == 0 or completed == len(pending):
                with lock:
                    persist()
                print(
                    f"进度: {completed}/{len(pending)}，已成功 {len(cache)}，失败 {len(failures)}",
                    flush=True,
                )

    persist()
    print(f"完成：成功 {len(cache)}/{len(exercises)}，失败 {len(failures)}", flush=True)
    if failures:
        print("失败列表:", ", ".join(failures), flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
