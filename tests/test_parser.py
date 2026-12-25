import unittest

from movekit_getter.exceptions import ParseError
from movekit_getter.parser import parse_pack_page, parse_video_url

BASE_URL = "https://movekit.com/packs/complete-exercise-library?page=1"

PACK_HTML = """
<html><body>
<section id="animations">
  <div class="header"><input placeholder="Search"></div>
  <nav aria-label="Exercise list pages"><a href="?page=2">2</a></nav>
  <div data-pack-grid="true">
    <div><div><a href="/exercises/barbell-bench-press#fromPack=pack-12&amp;packView=detail">
      <div><h3>Barbell Bench Press</h3><p>Classic press</p></div>
    </a></div></div>
    <div><div><a href="/exercises/floor-press#fromPack=pack-12&amp;packView=detail">
      <div><img src="/poster.webp" alt="Floor Press"></div>
    </a></div></div>
    <div><div><a href="https://movekit.com/exercises/dead-bug?ref=pack#fragment">
      <div><span>Dead Bug</span></div>
    </a></div></div>
    <div><a href="/packs/another-pack">Another pack</a></div>
    <div><a href="/exercises/barbell-bench-press#duplicate">Duplicate link</a></div>
    <div><a href="/media/exercises/foo/poster.webp">Poster</a></div>
  </div>
  <nav aria-label="Exercise list pages"><a href="?page=1">1</a></nav>
</section>
</body></html>
"""


class PackParserTests(unittest.TestCase):
    def test_extract_exercises_from_nav_sibling_grid(self) -> None:
        exercises = parse_pack_page(PACK_HTML, BASE_URL, page=1)

        self.assertEqual(
            [item.slug for item in exercises],
            ["barbell-bench-press", "floor-press", "dead-bug"],
        )
        self.assertEqual(exercises[0].title, "Barbell Bench Press")
        self.assertEqual(
            exercises[0].detail_url,
            "https://movekit.com/exercises/barbell-bench-press",
        )
        self.assertEqual(exercises[1].title, "Floor Press")
        self.assertEqual(exercises[2].title, "Dead Bug")
        self.assertEqual(
            exercises[2].detail_url,
            "https://movekit.com/exercises/dead-bug?ref=pack",
        )
        self.assertTrue(all(item.page == 1 for item in exercises))

    def test_requires_animations_element(self) -> None:
        with self.assertRaisesRegex(ParseError, "animations"):
            parse_pack_page("<html><body><section></section></body></html>", BASE_URL, 1)

    def test_requires_nav_element(self) -> None:
        html = '<section id="animations"><div></div></section>'
        with self.assertRaisesRegex(ParseError, "nav"):
            parse_pack_page(html, BASE_URL, 1)

    def test_requires_sibling_div_after_nav(self) -> None:
        html = '<section id="animations"><nav></nav></section>'
        with self.assertRaisesRegex(ParseError, "同级"):
            parse_pack_page(html, BASE_URL, 1)

    def test_rejects_empty_grid(self) -> None:
        html = '<section id="animations"><nav></nav><div><p>没有动作</p></div></section>'
        with self.assertRaisesRegex(ParseError, "动作列表为空"):
            parse_pack_page(html, BASE_URL, 1)


class VideoParserTests(unittest.TestCase):
    DETAIL_URL = "https://movekit.com/exercises/barbell-bench-press"

    def test_parse_relative_video_src(self) -> None:
        html = '<html><body><video src="/media/exercises/barbell-bench-press/video.mp4" controls></video></body></html>'
        self.assertEqual(
            parse_video_url(html, self.DETAIL_URL),
            "https://movekit.com/media/exercises/barbell-bench-press/video.mp4",
        )

    def test_parse_video_source_child(self) -> None:
        html = (
            '<video><source src="/media/exercises/bench/video.mp4" type="video/mp4">'
            "</video>"
        )
        self.assertEqual(
            parse_video_url(html, self.DETAIL_URL),
            "https://movekit.com/media/exercises/bench/video.mp4",
        )

    def test_parse_absolute_video_src(self) -> None:
        html = '<video src="https://previews.movekit.com/exercises/bench/video.mp4#t=1"></video>'
        self.assertEqual(
            parse_video_url(html, self.DETAIL_URL),
            "https://previews.movekit.com/exercises/bench/video.mp4",
        )

    def test_missing_video_element(self) -> None:
        with self.assertRaisesRegex(ParseError, "video"):
            parse_video_url("<html><body><p>无视频</p></body></html>", self.DETAIL_URL)

    def test_missing_video_src(self) -> None:
        with self.assertRaisesRegex(ParseError, "src"):
            parse_video_url("<video controls></video>", self.DETAIL_URL)

    def test_invalid_video_scheme(self) -> None:
        with self.assertRaisesRegex(ParseError, "视频地址无效"):
            parse_video_url('<video src="javascript:alert(1)"></video>', self.DETAIL_URL)


if __name__ == "__main__":
    unittest.main()
