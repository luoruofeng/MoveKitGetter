"""解析动作包列表页与动作详情页。"""

from __future__ import annotations

from urllib.parse import unquote, urljoin, urlparse

from bs4 import BeautifulSoup, Tag

from .exceptions import ParseError
from .models import ExerciseLink


def _make_soup(html: str) -> BeautifulSoup:
    return BeautifulSoup(html, "lxml")


def _clean_text(text: str) -> str:
    return " ".join(text.split())


def _slug_from_url(url: str) -> str:
    path = urlparse(url).path.rstrip("/")
    return unquote(path.rsplit("/", 1)[-1])


def _fallback_title(slug: str) -> str:
    return slug.replace("-", " ").replace("_", " ").title()


def parse_pack_page(html: str, base_url: str, page: int) -> list[ExerciseLink]:
    """从动作包列表页提取动作链接。

    结构路径：``#animations`` -> ``nav`` -> ``nav`` 的同级下一个 ``div`` -> 所有 ``a[href]``。
    """
    soup = _make_soup(html)

    animations = soup.find(id="animations")
    if not isinstance(animations, Tag):
        raise ParseError('页面中未找到 id="animations" 的元素')

    nav = animations.find("nav")
    if not isinstance(nav, Tag):
        raise ParseError('id="animations" 中未找到 nav 元素')

    grid = nav.find_next_sibling("div")
    if not isinstance(grid, Tag):
        raise ParseError("未找到 nav 同级的下一个 div 元素")

    exercises: list[ExerciseLink] = []
    seen_slugs: set[str] = set()

    for anchor in grid.find_all("a", href=True):
        raw_href = str(anchor.get("href", "")).strip()
        if not raw_href:
            continue

        absolute_url = urljoin(base_url, raw_href)
        parsed = urlparse(absolute_url)
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            continue
        if not parsed.path.startswith("/exercises/"):
            continue

        slug = _slug_from_url(absolute_url)
        if not slug or slug in seen_slugs:
            continue
        seen_slugs.add(slug)

        heading = anchor.find(["h2", "h3", "h4"])
        title = _clean_text(heading.get_text(" ", strip=True)) if isinstance(heading, Tag) else ""
        if not title:
            image = anchor.find("img", alt=True)
            title = _clean_text(str(image.get("alt", ""))) if isinstance(image, Tag) else ""
        if not title:
            title = _fallback_title(slug)

        # 去掉 #fromPack=... 片段，片段不会发送到服务器
        detail_url = parsed._replace(fragment="").geturl()
        exercises.append(
            ExerciseLink(page=page, slug=slug, title=title, detail_url=detail_url)
        )

    if not exercises:
        raise ParseError("动作列表为空，页面结构可能已变化")

    return exercises


def parse_video_url(html: str, detail_url: str) -> str:
    """从动作详情页解析 ``video`` 标签的视频地址。"""
    soup = _make_soup(html)

    video = soup.find("video")
    if not isinstance(video, Tag):
        raise ParseError("动作详情页中未找到 video 元素")

    raw_src = video.get("src")
    if not raw_src:
        source = video.find("source", src=True)
        raw_src = source.get("src") if isinstance(source, Tag) else None
    if not raw_src:
        raise ParseError("video 元素中未找到视频地址 src")

    video_url = urljoin(detail_url, str(raw_src).strip())
    parsed = urlparse(video_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ParseError(f"视频地址无效: {video_url}")

    return parsed._replace(fragment="").geturl()
