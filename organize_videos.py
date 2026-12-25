"""按 MoveKit 官方 Equipment 标签把 downloads 下的视频归入器械文件夹。

默认只预览（dry-run），加 --apply 才会真正移动文件并同步更新 SQLite 中的
file_path（否则爬虫续跑时会认为旧路径下缺少文件而重新下载）。

用法：
    .\\.venv\\Scripts\\python.exe organize_videos.py
    .\\.venv\\Scripts\\python.exe organize_videos.py --apply

分类原则：
1. 优先读取 data/exercise_metadata.json 中详情页 Equipment 标签；
2. 动作名明确写了 Bodyweight / No Equipment 的，归入徒手；
3. 其余多标签动作取官方 Equipment 列表中第一个非 Bodyweight 标签作为主器械，
   例如 Pull Ups = Bodyweight + Pull-up Bar -> 引体杆；
4. 元数据缺失时才退回文件名关键词匹配；
5. 所有标签仍完整写入 video_classification.csv，方便以后按多标签入库。
"""

from __future__ import annotations

import argparse
from collections import Counter
import csv
from datetime import datetime, timezone
import json
import os
import re
import shutil
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
DEFAULT_DOWNLOADS = ROOT / "downloads"
DEFAULT_DB = ROOT / "data" / "movekit.db"
DEFAULT_METADATA = ROOT / "data" / "exercise_metadata.json"
DEFAULT_MANIFEST = ROOT / "video_classification.csv"

# 文件夹名保持用户先前方案的 01-20 不变，再补上官方 Equipment 列表里其余标签。
CATEGORIES: list[tuple[str, str]] = [
    ("01_徒手_bodyweight", "Bodyweight"),
    ("02_哑铃_dumbbell", "Dumbbell"),
    ("03_杠铃_barbell", "Barbell"),
    ("04_壶铃_kettlebell", "Kettlebell"),
    ("05_弹力带_band", "Band"),
    ("06_绳索_cable", "Cable Machine"),
    ("07_器械_machine", "Machine"),
    ("08_长凳_bench", "Bench"),
    ("09_引体杆_pullup_bar", "Pull-up Bar"),
    ("10_悬挂带_suspension", "Suspension Straps"),
    ("11_瑞士球_stability_ball", "Stability Ball"),
    ("12_药球_medicine_ball", "Medicine Ball"),
    ("13_跳箱_box", "Box"),
    ("14_杠铃片_plate", "Weight Plate"),
    ("15_椅子_chair", "Chair"),
    ("16_墙面_wall", "Wall"),
    ("17_深蹲架_squat_rack", "Squat Rack"),
    ("18_双杠_dip_bar", "Dip Bars"),
    ("19_地雷架_landmine", "Landmine"),
    ("20_战绳_battle_rope", "Battle Ropes"),
    ("21_雪橇_sled", "Sled"),
    ("22_背包_backpack", "Backpack"),
    ("23_毛巾_towel", "Towel"),
    ("24_滑片_slider", "Slider"),
    ("25_泡沫轴_foam_roller", "Foam Roller"),
    ("26_腕力器_wrist_roller", "Wrist Roller"),
    ("27_木棍_dowel", "Dowel"),
    ("28_单车_bicycle", "Bicycle"),
    ("29_杆_pole", "Pole"),
]
UNCLASSIFIED = "99_其他_uncategorized"
CATEGORY_ORDER = [name for name, _ in CATEGORIES] + [UNCLASSIFIED]
# 多标签时，官方顺序默认决定主器械；Landmine 是独立训练器械，
# 且题名/用户原始映射都单列了地雷架，所以含 Landmine 时优先归入地雷架。
PRIMARY_PRIORITY_OVERRIDES = ["Landmine"]
CATEGORY_INDEX = {name: index for index, name in enumerate(CATEGORY_ORDER)}

# 归一化后的官方 Equipment 标签 -> 文件夹
EQUIPMENT_ALIASES = {
    "bodyweight": "Bodyweight",
    "body weight": "Bodyweight",
    "no equipment": "Bodyweight",
    "dumbbell": "Dumbbell",
    "dumbbells": "Dumbbell",
    "barbell": "Barbell",
    "barbells": "Barbell",
    "kettlebell": "Kettlebell",
    "kettlebells": "Kettlebell",
    "band": "Band",
    "resistance band": "Band",
    "resistance bands": "Band",
    "cable machine": "Cable Machine",
    "cable": "Cable Machine",
    "machine": "Machine",
    "bench": "Bench",
    "pull-up bar": "Pull-up Bar",
    "pull up bar": "Pull-up Bar",
    "pullup bar": "Pull-up Bar",
    "suspension straps": "Suspension Straps",
    "suspension": "Suspension Straps",
    "stability ball": "Stability Ball",
    "exercise ball": "Stability Ball",
    "swiss ball": "Stability Ball",
    "medicine ball": "Medicine Ball",
    "box": "Box",
    "weight plate": "Weight Plate",
    "weight plates": "Weight Plate",
    "plate": "Weight Plate",
    "chair": "Chair",
    "wall": "Wall",
    "squat rack": "Squat Rack",
    "dip bars": "Dip Bars",
    "dip bar": "Dip Bars",
    "landmine": "Landmine",
    "battle ropes": "Battle Ropes",
    "battle rope": "Battle Ropes",
    "sled": "Sled",
    "backpack": "Backpack",
    "towel": "Towel",
    "slider": "Slider",
    "foam roller": "Foam Roller",
    "wrist roller": "Wrist Roller",
    "dowel": "Dowel",
    "bicycle": "Bicycle",
    "bike": "Bicycle",
    "pole": "Pole",
}
EQUIPMENT_TO_CATEGORY = {equipment: category for category, equipment in CATEGORIES}
CATEGORY_TO_EQUIPMENT = {category: equipment for category, equipment in CATEGORIES}

FILENAME_INVALID = str.maketrans(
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
CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]")

# 只在元数据缺失时使用的文件名兜底规则，顺序即优先级。
NAME_RULES: list[tuple[str, str]] = [
    ("01_徒手_bodyweight", r"\bbody[-\s]?weight\b|\bno equipment\b"),
    ("10_悬挂带_suspension", r"\bsuspension\b|\btrx\b"),
    ("05_弹力带_band", r"\b(?:resistance )?band(?:ed)?\b"),
    ("19_地雷架_landmine", r"\blandmine\b|\bt[- ]bar\b|\blong bar\b|\bmeadows\b"),
    ("06_绳索_cable", r"\bcable\b|\bbayesian curl\b|\bpallof press\b"),
    (
        "07_器械_machine",
        r"\b(?:smith )?machine\b|\bhammer strength\b|\blever\b|\bselectorized\b|"
        r"\bpec deck\b|\bplate[- ]loaded\b|\biso[- ]lateral\b",
    ),
    ("02_哑铃_dumbbell", r"\bdumbbell\b|\bdb\b|\barnold press\b|\bcuban press\b|\btate press\b|\bspider curl\b|\bzottman curl\b|\bhammer curl\b|\blateral raise\b|\bprone y[- ]t raises\b|\bdevil press\b|\bman maker\b|\bgoblet squat\b|\bprying goblet\b"),
    ("04_壶铃_kettlebell", r"\bkettlebell\b|\bturkish get[- ]up\b|\bkettlebell swing\b"),
    ("03_杠铃_barbell", r"\bbarbell\b|\bez[- ]bar\b|\btrap bar\b|\bbox squats?\b|\bclean and jerk\b|\bpower clean\b|\bhang clean\b|\bhang snatch\b|\bsnatch pull\b|\bpush jerk\b|\bsplit jerk\b|\bgood mornings?\b|\bpendlay row\b|\byates row\b|\bseal row\b|\bjm press\b|\bfloor press\b|\bpause squat\b|\bfront squat\b|\bzercher squat\b|\bdeficit deadlift\b|\bsumo deadlift\b|\bromanian deadlift\b|\bsnatch[- ]grip deadlift\b"),
    ("12_药球_medicine_ball", r"\bmedicine ball\b|\bmb\b|\bwall ball\b"),
    ("11_瑞士球_stability_ball", r"\bstability ball\b|\bexercise ball\b|\bswiss ball\b"),
    ("23_毛巾_towel", r"\btowel\b"),
    ("09_引体杆_pullup_bar", r"\bpull[- ]?ups?\b|\bchin[- ]?ups?\b|\bhanging\b|\btoes[- ]to[- ]bar\b|\bmuscle[- ]up\b|\bdead hang\b"),
    ("18_双杠_dip_bar", r"\bdip[- ]bars?\b|\bparallel[- ]bars?\b|\bparallel bar dips\b|\bl[- ]sit hold\b"),
    ("13_跳箱_box", r"\bbox\b"),
    ("08_长凳_bench", r"\bbench\b"),
    ("14_杠铃片_plate", r"\bplate\b"),
    ("15_椅子_chair", r"\bchair\b"),
    ("16_墙面_wall", r"\bwall\b"),
    ("22_背包_backpack", r"\bbackpack\b"),
    ("21_雪橇_sled", r"\bsled\b"),
    ("20_战绳_battle_rope", r"\bbattle rope\b"),
    ("28_单车_bicycle", r"\bcycling\b|\bbike\b|\bspin bike\b|\bsteady state ride\b"),
    ("25_泡沫轴_foam_roller", r"\bfoam roller\b"),
    ("26_腕力器_wrist_roller", r"\bwrist roller\b"),
    ("27_木棍_dowel", r"\bbroomstick\b|\bdowel\b"),
    ("24_滑片_slider", r"\bslider\b"),
    ("17_深蹲架_squat_rack", r"\bsquat rack\b"),
    ("29_杆_pole", r"\bpole\b"),
    # 通用器械兜底：必须放在所有明确写出的器械关键词之后，
    # 否则 "Dumbbell Leg Curl" 会被误判成 Machine。
    (
        "07_器械_machine",
        r"\bleg press\b|\bleg extension\b|\bleg curl\b|\blat pulldown\b|\bpulldown\b|"
        r"\bcalf press\b|\b(?:seated|standing|leg press|machine) calf raise\b|"
        r"\bback extension\b|\breverse hyperextension\b|\bhamstring curl\b|"
        r"\bpendulum squat\b|\bbelt squat\b|\bhack squat\b",
    ),
]


def sanitize_filename(name: str) -> str:
    safe = CONTROL_CHARS.sub("", name).translate(FILENAME_INVALID)
    safe = " ".join(safe.split()).strip(" .")
    safe = safe[:200].rstrip(" .")
    return safe or "video"


def normalize_key(text: str) -> str:
    return os.path.normcase(str(text)).strip()


def is_bodyweight_title(title: str) -> bool:
    return bool(re.search(r"\bbody[-\s]?weight\b|\bno equipment\b", title, re.I))


def classify_by_name(title: str) -> tuple[str | None, str]:
    for category, pattern in NAME_RULES:
        if re.search(pattern, title, re.I):
            return category, pattern
    return None, ""


def classify_by_equipment(title: str, equipment: list[str]) -> tuple[str, str, str]:
    """返回 (folder, source, reason)。"""
    if is_bodyweight_title(title):
        return (
            "01_徒手_bodyweight",
            "official-equipment",
            "动作名明确包含 Bodyweight/No Equipment",
        )

    labels = list(equipment)
    normalized = [EQUIPMENT_ALIASES.get(label.strip().lower()) for label in labels]
    known = [label for label in normalized if label]
    unknown = [label for label in labels if not EQUIPMENT_ALIASES.get(label.strip().lower())]

    non_bodyweight = [label for label in known if label != "Bodyweight"]
    if non_bodyweight:
        primary = non_bodyweight[0]
        for preferred in PRIMARY_PRIORITY_OVERRIDES:
            if preferred in non_bodyweight:
                primary = preferred
                break
        folder = EQUIPMENT_TO_CATEGORY.get(primary)
        if folder:
            if primary == non_bodyweight[0]:
                reason = (
                    f"官方 Equipment 标签顺序为 {', '.join(labels)}，"
                    f"取第一个非 Bodyweight 标签 {primary}"
                )
            else:
                reason = (
                    f"官方 Equipment 标签顺序为 {', '.join(labels)}，"
                    f"按预设优先级取 {primary}"
                )
            return folder, "official-equipment", reason

    if "Bodyweight" in known:
        return "01_徒手_bodyweight", "official-equipment", "官方 Equipment 仅有 Bodyweight"

    # 标签存在但都不认识：退回文件名
    folder, _ = classify_by_name(title)
    if folder:
        detail = f"；未知标签: {', '.join(unknown)}" if unknown else ""
        return folder, "name-fallback", f"官方 Equipment 未映射{detail}，按文件名匹配"

    detail = f"未知标签: {', '.join(unknown)}" if unknown else "没有可用的 Equipment 标签"
    return UNCLASSIFIED, "unclassified", detail


def load_metadata(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[警告] 无法读取元数据 {path}: {exc}", flush=True)
        return {}
    exercises = payload.get("exercises", {})
    return exercises if isinstance(exercises, dict) else {}


def write_metadata_csv(metadata: dict[str, dict[str, Any]], output: Path) -> None:
    rows = sorted(metadata.values(), key=lambda item: item.get("title", "").lower())
    fieldnames = ["slug", "title", "equipment", "movement", "difficulty", "detail_url"]
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames)
        writer.writeheader()
        for record in rows:
            writer.writerow(
                {
                    "slug": record.get("slug", ""),
                    "title": record.get("title", ""),
                    "equipment": "; ".join(record.get("equipment", [])),
                    "movement": record.get("movement") or "",
                    "difficulty": record.get("difficulty") or "",
                    "detail_url": record.get("detail_url") or "",
                }
            )


def load_db_rows(db_path: Path) -> list[sqlite3.Row] | None:
    if not db_path.exists():
        return None
    connection = sqlite3.connect(db_path)
    connection.row_factory = sqlite3.Row
    try:
        return connection.execute(
            "SELECT id, slug, title, file_path, status FROM exercises ORDER BY id"
        ).fetchall()
    finally:
        connection.close()


def update_db_paths(
    db_path: Path,
    moves: list[dict[str, Any]],
    rows: list[sqlite3.Row] | None,
) -> tuple[int, Path | None]:
    if rows is None or not moves:
        return 0, None

    backup = db_path.with_name(
        f"{db_path.name}.bak-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    )
    shutil.copy2(db_path, backup)
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    updates: list[tuple[str, str, int]] = []
    for move in moves:
        row_id = move.get("db_row_id")
        if row_id is None:
            continue
        updates.append((str(move["target_abs"]), now, int(row_id)))

    connection = sqlite3.connect(db_path, timeout=20)
    try:
        with connection:
            connection.executemany(
                "UPDATE exercises SET file_path = ?, updated_at = ? WHERE id = ?",
                updates,
            )
    finally:
        connection.close()
    return len(updates), backup


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--downloads", type=Path, default=DEFAULT_DOWNLOADS)
    parser.add_argument("--db", type=Path, default=DEFAULT_DB)
    parser.add_argument("--metadata", type=Path, default=DEFAULT_METADATA)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--apply", action="store_true", help="真正移动文件并更新数据库")
    parser.add_argument("--no-db-update", action="store_true", help="只移动文件，不改 SQLite")
    args = parser.parse_args()

    downloads = args.downloads.resolve()
    if not downloads.is_dir():
        print(f"找不到 downloads 目录: {downloads}", flush=True)
        return 2

    metadata = load_metadata(args.metadata)
    rows = load_db_rows(args.db)
    if metadata:
        write_metadata_csv(metadata, args.metadata.with_suffix(".csv"))

    row_by_path: dict[str, sqlite3.Row] = {}
    row_by_title: dict[str, sqlite3.Row] = {}
    rows_without_metadata: list[str] = []
    if rows:
        for row in rows:
            if row["file_path"]:
                row_by_path[normalize_key(Path(row["file_path"]).resolve())] = row
            if row["title"]:
                row_by_title[normalize_key(sanitize_filename(row["title"]).lower())] = row
            if metadata and row["slug"] not in metadata:
                rows_without_metadata.append(row["slug"])

    meta_by_filename: dict[str, dict[str, Any]] = {}
    for record in metadata.values():
        title = record.get("title", "")
        if title:
            meta_by_filename.setdefault(
                normalize_key(sanitize_filename(title).lower()), record
            )

    files = sorted(
        (path for path in downloads.rglob("*") if path.is_file() and path.suffix.lower() == ".mp4"),
        key=lambda path: (path.relative_to(downloads).as_posix().lower()),
    )

    moves: list[dict[str, Any]] = []
    counts: Counter[str] = Counter()
    review: list[str] = []
    unknown_equipment: Counter[str] = Counter()
    conflicts: list[str] = []

    for path in files:
        relative = path.relative_to(downloads)
        row = row_by_path.get(normalize_key(path.resolve()))
        if row is None:
            row = row_by_title.get(normalize_key(path.stem.lower()))
        record = None
        if row is not None:
            record = metadata.get(row["slug"])
        if record is None:
            record = meta_by_filename.get(normalize_key(path.stem.lower()))

        title = record.get("title") if record else (row["title"] if row is not None else path.stem)
        equipment = list(record.get("equipment", [])) if record else []

        if record:
            folder, source, reason = classify_by_equipment(title, equipment)
            if source == "official-equipment":
                # 统计一下标签中是否存在未映射的未知值
                for label in equipment:
                    if not EQUIPMENT_ALIASES.get(label.strip().lower()):
                        unknown_equipment[label] += 1
            elif source == "name-fallback":
                for label in equipment:
                    if not EQUIPMENT_ALIASES.get(label.strip().lower()):
                        unknown_equipment[label] += 1
        else:
            folder, pattern = classify_by_name(title)
            if folder:
                source = "name-fallback"
                reason = f"没有官方 Equipment 元数据，按文件名关键词匹配: {pattern}"
            else:
                source = "unclassified"
                folder = UNCLASSIFIED
                reason = "找不到官方 Equipment 元数据，文件名也无明显器械关键词"

        if source != "official-equipment":
            review.append(f"{relative.as_posix()}\t{folder}\t{reason}")
        if folder == UNCLASSIFIED:
            review.append(f"{relative.as_posix()}\t{folder}\t需要人工归类")

        target_dir = downloads / folder
        target = target_dir / path.name
        target_abs = target.resolve()
        source_abs = path.resolve()
        status = "已就位"

        if target_abs != source_abs:
            if target.exists():
                status = "冲突（目标已存在）"
                conflicts.append(f"{relative.as_posix()} -> {target.relative_to(downloads).as_posix()}")
            elif args.apply:
                target_dir.mkdir(parents=True, exist_ok=True)
                shutil.move(str(path), str(target))
                status = "已移动"
            else:
                status = "待移动"

        counts[folder] += 1
        moves.append(
            {
                "file": path.name,
                "slug": row["slug"] if row is not None else (record or {}).get("slug", ""),
                "title": title,
                "category": folder,
                "primary_equipment": CATEGORY_TO_EQUIPMENT.get(folder, ""),
                "all_equipment": "; ".join(equipment),
                "movement": (record or {}).get("movement", ""),
                "difficulty": (record or {}).get("difficulty", ""),
                "source_path": relative.as_posix(),
                "target_path": target.relative_to(downloads).as_posix(),
                "source_type": source,
                "reason": reason,
                "status": status,
                "db_row_id": row["id"] if row is not None else None,
                "target_abs": str(target_abs),
            }
        )

    moves.sort(key=lambda item: (CATEGORY_INDEX.get(item["category"], 999), item["file"].lower()))

    manifest_fields = [
        "file",
        "slug",
        "title",
        "category",
        "primary_equipment",
        "all_equipment",
        "movement",
        "difficulty",
        "source_path",
        "target_path",
        "source_type",
        "reason",
        "status",
    ]
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    with args.manifest.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=manifest_fields)
        writer.writeheader()
        for move in moves:
            writer.writerow({field: move.get(field, "") for field in manifest_fields})

    summary_path = args.manifest.with_name("classification_summary.csv")
    with summary_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["category", "count", "equipment_label"])
        for category in CATEGORY_ORDER:
            equipment = next((label for name, label in CATEGORIES if name == category), "未分类")
            writer.writerow([category, counts.get(category, 0), equipment])

    unmatched = [
        move["source_path"] for move in moves if move["category"] == UNCLASSIFIED
    ]
    unmatched_path = args.manifest.with_name("unmatched.txt")
    unmatched_path.write_text(
        "\n".join(unmatched) + ("\n" if unmatched else ""), encoding="utf-8"
    )

    review_lines = [f"缺少官方 Equipment 元数据的动作: {len(rows_without_metadata)}"]
    if rows_without_metadata:
        review_lines.extend(rows_without_metadata)
    review_lines.append("")
    review_lines.append(f"未映射的标签: {len(unknown_equipment)}")
    for label, count in unknown_equipment.most_common():
        review_lines.append(f"{label}\t{count}")
    review_lines.append("")
    review_lines.append(f"未使用官方标签（按文件名兜底或未分类）的视频: {len(review)}")
    review_lines.extend(review)
    review_lines.append("")
    review_lines.append(f"移动冲突: {len(conflicts)}")
    review_lines.extend(conflicts)
    args.manifest.with_name("needs_review.txt").write_text(
        "\n".join(review_lines) + "\n", encoding="utf-8"
    )

    moved = [move for move in moves if move["status"] == "已移动"]
    db_updates = 0
    backup: Path | None = None
    if args.apply and moved and not args.no_db_update:
        db_updates, backup = update_db_paths(args.db, moved, rows)

    official_covered = sum(1 for move in moves if move["source_type"] == "official-equipment")
    print(f"视频总数: {len(files)}", flush=True)
    print(
        f"官方标签覆盖: {official_covered}/{len(files)} "
        f"({official_covered / len(files) * 100:.1f}%)" if files else "没有视频文件",
        flush=True,
    )
    print(f"本次移动: {len(moved)}，冲突: {len(conflicts)}，未分类: {len(unmatched)}", flush=True)
    if args.apply:
        print(f"数据库 file_path 已更新: {db_updates} 条", flush=True)
        if backup:
            print(f"数据库备份: {backup}", flush=True)
    else:
        print("当前为预览模式，未移动文件、未修改数据库；确认后可加 --apply 执行。", flush=True)
    print("", flush=True)
    print("分类统计（仅列出有文件的分类）:", flush=True)
    for category in CATEGORY_ORDER:
        count = counts.get(category, 0)
        if count:
            print(f"  {category}: {count}", flush=True)
    print("", flush=True)
    print(f"分类清单: {args.manifest}", flush=True)
    print(f"分类统计: {summary_path}", flush=True)
    print(f"待复核: {args.manifest.with_name('needs_review.txt')}", flush=True)
    print(f"未分类: {unmatched_path}", flush=True)

    return 1 if conflicts else 0


if __name__ == "__main__":
    sys.exit(main())
