# MoveKitGetter

抓取 MoveKit 动作包 `complete-exercise-library` 指定页码范围内的全部动作，访问每个动作详情页解析 `<video>` 地址并下载视频。项目使用 SQLite 记录页面抓取与动作下载状态，支持失败重试、随机访问间隔和断点续跑，并可依据官方 `Equipment` 标签把视频按主器械整理到分类文件夹。

## 当前成果

- 已完成第 1–30 页抓取，共获取并下载 711 个动作视频
- 已按官方 `Equipment` 标签把 711 个视频整理到 29 个主器械分类（28 个非空目录）
- 32 个单元测试与本地模拟站点端到端测试全部通过

## 环境要求

- Python 3.11+（使用标准库 `tomllib` 读取 TOML 配置；已在 Python 3.13 验证）
- 依赖见 `requirements.txt`：`requests`、`beautifulsoup4`、`lxml`

## 快速开始

### 1. 创建虚拟环境并安装依赖

Windows PowerShell：

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

如果 PowerShell 禁止执行激活脚本，可仅在当前窗口临时放开，或跳过激活直接使用 `.venv\Scripts\python.exe`：

```powershell
Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
```

macOS / Linux：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

### 2. 修改配置

全部全局常量都在 `config.toml` 中，相对路径以配置文件所在目录为基准解析。

| 配置项 | 说明 | 默认值 |
| --- | --- | --- |
| `crawler.pack_url_template` | 动作包列表页模板，`{page}` 为页码占位符 | `https://movekit.com/packs/complete-exercise-library?page={page}` |
| `crawler.start_page` | 起始页码（含） | `1` |
| `crawler.end_page` | 结束页码（含） | `30` |
| `http.timeout_seconds` | 单次请求超时（秒） | `30` |
| `http.max_retries` | 首次失败后的最大重试次数，总尝试次数为 `1 + max_retries` | `3` |
| `http.retry_backoff_seconds` | 指数退避基数（秒） | `2.0` |
| `http.delay_min_seconds` / `http.delay_max_seconds` | 每次访问前随机等待的秒数范围，设为 `0` 可关闭 | `1.0` / `3.0` |
| `http.user_agent` | 请求 UA | Chrome UA |
| `download.output_dir` | 视频保存目录 | `downloads` |
| `download.chunk_size` | 流式下载分块大小（字节） | `65536` |
| `storage.database_path` | SQLite 数据库文件路径 | `data/movekit.db` |

### 3. 运行

```powershell
.\.venv\Scripts\python.exe main.py
```

指定其他配置文件：

```powershell
.\.venv\Scripts\python.exe main.py --config D:\configs\movekit.toml
```

也支持模块方式运行：

```powershell
.\.venv\Scripts\python.exe -m movekit_getter
```

## 抓取流程

1. 按 `start_page` 到 `end_page` 逐页请求动作包列表页。
2. 定位 `id="animations"` 元素，取其中第一个 `nav`，再取其同级下一个 `div`。
3. 遍历该 `div` 下所有 `a[href]`，仅保留 `/exercises/...` 动作链接，按 slug 去重并去掉 `#fromPack=...` 片段。
4. 访问动作详情页，解析 `<video>` 的 `src`（或子元素 `<source>` 的 `src`）并补全为绝对地址。
5. 流式下载视频到 `downloads/<动作名称>.mp4`（文件名取动作详情页展示的动作名称，替换 Windows 非法字符）：先写 `.mp4.part`，完整下载后再原子替换为最终文件。
6. 列表页与动作状态写入 SQLite，任意页面或动作失败不会中断其他任务。

## 输出与续跑

- 视频文件：下载时保存为 `downloads/<动作名称>.mp4`，例如 `downloads/Barbell Bench Press.mp4`（非法字符会被替换，如 `/` → `-`、`:` → ` - `）。运行下方“按器械整理视频”后会自动归入子文件夹
- SQLite 数据库：`data/movekit.db`
  - `pages`：页码、URL、抓取状态、动作数量、尝试次数、错误信息、时间
  - `exercises`：动作 slug、标题、详情页地址、视频地址、保存路径、文件大小、下载状态（`pending` / `downloading` / `downloaded` / `failed`）、尝试次数、错误信息、时间
- 重复运行时会重新读取列表页并更新动作信息：
  - 已下载且文件存在、大小一致的动作为跳过，不重复请求详情页和视频
  - 失败的动作自动重试
  - 数据库标记为已下载但本地文件丢失时自动重新下载

退出码：`0` 全部成功；`1` 存在失败页或失败动作（可再次运行续跑）；`2` 配置错误；`130` 用户中断。

## 按器械整理视频

视频默认下载在 `downloads` 根目录。仓库附带的两个脚本会读取 MoveKit 详情页的官方 `Equipment` 字段，并把视频按主器械移入分类文件夹：

```powershell
# 1. 抓取每个动作详情页的 Equipment 标签，缓存到 data/exercise_metadata.json
.\.venv\Scripts\python.exe fetch_exercise_metadata.py

# 2. 预览分类结果（默认不移动文件、不修改数据库）
.\.venv\Scripts\python.exe organize_videos.py

# 3. 正式移动文件并同步更新 SQLite 的 file_path
.\.venv\Scripts\python.exe organize_videos.py --apply
```

分类规则：

- 优先使用 `data/exercise_metadata.json` 中的官方 Equipment 标签；详情页已抓取过的动作会跳过，支持断点续跑
- 动作名明确包含 `Bodyweight` / `No Equipment` 的归入 `01_徒手_bodyweight`
- 多标签动作取官方标签中的第一个非 `Bodyweight` 标签作为主器械；`Landmine` 优先归入地雷架
- 文件夹只放主器械，一个动作的全部器械标签仍保存在 `video_classification.csv` 中
- `--apply` 会备份数据库并同步 `exercises.file_path`，因此之后再运行爬虫不会因为旧路径不存在而重复下载

输出文件：

- `video_classification.csv`：每个视频的文件夹、官方 Equipment 全部标签、移动前后路径、分类依据
- `classification_summary.csv`：各分类数量
- `data/exercise_metadata.csv`：全部动作的官方 Equipment / Movement / Difficulty 元数据
- `unmatched.txt`、`needs_review.txt`：未分类或按文件名兜底、存在冲突的条目（正常时为 0，已加入 `.gitignore`）

整理后的路径示例：`downloads/03_杠铃_barbell/Barbell Bench Press.mp4`。

本次整理结果（711 个动作，数据来自 `classification_summary.csv`）：

| 分类 | 数量 | 分类 | 数量 | 分类 | 数量 |
| --- | ---: | --- | ---: | --- | ---: |
| 01_徒手_bodyweight | 110 | 11_瑞士球_stability_ball | 3 | 21_雪橇_sled | 2 |
| 02_哑铃_dumbbell | 137 | 12_药球_medicine_ball | 3 | 22_背包_backpack | 2 |
| 03_杠铃_barbell | 86 | 13_跳箱_box | 9 | 23_毛巾_towel | 7 |
| 04_壶铃_kettlebell | 38 | 14_杠铃片_plate | 3 | 24_滑片_slider | 3 |
| 05_弹力带_band | 31 | 15_椅子_chair | 9 | 25_泡沫轴_foam_roller | 1 |
| 06_绳索_cable | 72 | 16_墙面_wall | 6 | 26_腕力器_wrist_roller | 1 |
| 07_器械_machine | 88 | 17_深蹲架_squat_rack | 0 | 27_木棍_dowel | 1 |
| 08_长凳_bench | 17 | 18_双杠_dip_bar | 5 | 28_单车_bicycle | 6 |
| 09_引体杆_pullup_bar | 13 | 19_地雷架_landmine | 5 | 29_杆_pole | 2 |
| 10_悬挂带_suspension | 50 | 20_战绳_battle_rope | 1 | 99_其他_uncategorized | 0 |

待核查项（缺失元数据、未映射标签、兜底分类、移动冲突）均为 0。

## 测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -p "test_*.py" -v
```

测试覆盖配置校验、页面解析、SQLite 状态流转、HTTP 重试与下载校验，以及基于本地模拟站点的端到端流程（重试、跳过、缺失文件重下、单页失败不影响其他页面）。

## 项目结构

```text
MoveKitGetter/
├── config.toml                 # 全局配置
├── main.py                     # 爬虫入口
├── fetch_exercise_metadata.py  # 抓取官方 Equipment 标签
├── organize_videos.py          # 按器械分类视频并同步数据库
├── requirements.txt            # 第三方依赖
├── video_classification.csv    # 视频分类明细
├── classification_summary.csv  # 各分类数量汇总
├── TODO.md                     # 任务清单
├── LICENSE                     # Apache-2.0 许可证
├── README.md
├── movekit_getter/
│   ├── __init__.py
│   ├── __main__.py             # python -m movekit_getter 入口
│   ├── cli.py                  # 命令行参数、日志与退出码
│   ├── config.py               # TOML 配置加载与校验
│   ├── crawler.py              # 爬虫编排与断点续跑
│   ├── db.py                   # SQLite 持久化层
│   ├── downloader.py           # 视频保存路径与下载封装
│   ├── exceptions.py           # 自定义异常
│   ├── http_client.py          # 随机等待、重试、流式下载
│   ├── models.py               # 数据结构与状态常量
│   └── parser.py               # 列表页与详情页解析
└── tests/
    ├── support.py              # 本地模拟 HTTP 服务器
    ├── test_config.py
    ├── test_crawler_integration.py
    ├── test_db.py
    ├── test_downloader.py
    ├── test_http_client.py
    └── test_parser.py
```

## 仓库不跟踪的文件

`.gitignore` 已忽略以下本地内容，克隆仓库后按上述步骤运行即可重新生成：

- `downloads/`：下载的视频及按器械分类后的子文件夹
- `data/`：SQLite 数据库、数据库备份与 `exercise_metadata.json` 元数据缓存
- `.venv/`、`venv/`、`__pycache__/`：虚拟环境与 Python 缓存
- `*.db`、`*.sqlite*`、`*.part`：数据库文件与下载临时文件
- `needs_review.txt`、`unmatched.txt`：分类脚本生成的待核查日志

## 注意事项

- 默认每次访问前随机等待 1–3 秒，请保持合理频率，避免对目标站点造成压力；如遇限流可增大等待时间或减少页码范围。
- 页面结构变化导致找不到 `#animations`、`nav` 同级 `div`、动作链接或 `<video>` 时，会抛出解析错误并记录到数据库，不会写入错误文件。
- 视频接口通过重定向到 `previews.movekit.com` 获取，请确保网络可以访问该域名。
- 本项目仅用于个人学习与备份用途，视频与动作内容版权归 MoveKit 所有，请勿用于商业分发。

## 许可证

本项目代码基于 [Apache License 2.0](LICENSE) 开源。
