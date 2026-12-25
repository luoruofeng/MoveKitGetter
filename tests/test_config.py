import tempfile
import unittest
from pathlib import Path

from movekit_getter.config import load_config
from movekit_getter.exceptions import ConfigError

BASE_CONFIG = """
[crawler]
pack_url_template = "https://movekit.com/packs/complete-exercise-library?page={page}"
start_page = 1
end_page = 30

[http]
timeout_seconds = 30
max_retries = 3
retry_backoff_seconds = 2.0
delay_min_seconds = 1.0
delay_max_seconds = 3.0
user_agent = "MoveKitGetterTest/0.1"

[download]
output_dir = "downloads"
chunk_size = 65536

[storage]
database_path = "data/movekit.db"
"""


class ConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp_path = Path(self._tmp.name)

    def _write(self, content: str) -> Path:
        path = self.tmp_path / "config.toml"
        path.write_text(content, encoding="utf-8")
        return path

    def test_load_config_and_resolve_relative_paths(self) -> None:
        path = self._write(BASE_CONFIG)

        config = load_config(path)

        self.assertEqual(config.source_path, path.resolve())
        self.assertEqual(config.crawler.start_page, 1)
        self.assertEqual(config.crawler.end_page, 30)
        self.assertEqual(
            config.pack_url(12),
            "https://movekit.com/packs/complete-exercise-library?page=12",
        )
        self.assertEqual(config.http.timeout_seconds, 30.0)
        self.assertEqual(config.http.max_retries, 3)
        self.assertEqual(config.http.delay_min_seconds, 1.0)
        self.assertEqual(config.http.delay_max_seconds, 3.0)
        self.assertEqual(config.download.output_dir, (self.tmp_path / "downloads").resolve())
        self.assertEqual(config.storage.database_path, (self.tmp_path / "data" / "movekit.db").resolve())

    def test_absolute_paths_are_kept(self) -> None:
        absolute_dir = (self.tmp_path / "videos").resolve()
        content = BASE_CONFIG.replace('output_dir = "downloads"', f'output_dir = "{absolute_dir.as_posix()}"')
        config = load_config(self._write(content))
        self.assertEqual(config.download.output_dir, absolute_dir)

    def test_missing_config_file(self) -> None:
        with self.assertRaisesRegex(ConfigError, "配置文件不存在"):
            load_config(self.tmp_path / "missing.toml")

    def test_invalid_page_range(self) -> None:
        content = BASE_CONFIG.replace("end_page = 30", "end_page = 0")
        with self.assertRaisesRegex(ConfigError, "end_page"):
            load_config(self._write(content))

        content = BASE_CONFIG.replace("start_page = 1", "start_page = 31")
        with self.assertRaisesRegex(ConfigError, "end_page"):
            load_config(self._write(content))

    def test_invalid_delay_range(self) -> None:
        content = BASE_CONFIG.replace("delay_min_seconds = 1.0", "delay_min_seconds = 5.0")
        with self.assertRaisesRegex(ConfigError, "delay_max_seconds"):
            load_config(self._write(content))

    def test_template_requires_page_placeholder(self) -> None:
        content = BASE_CONFIG.replace("?page={page}", "?page=1")
        with self.assertRaisesRegex(ConfigError, "占位符"):
            load_config(self._write(content))

    def test_missing_section(self) -> None:
        content = BASE_CONFIG.split("[storage]")[0]
        with self.assertRaisesRegex(ConfigError, "storage"):
            load_config(self._write(content))

    def test_wrong_type(self) -> None:
        content = BASE_CONFIG.replace("max_retries = 3", "max_retries = true")
        with self.assertRaisesRegex(ConfigError, "max_retries"):
            load_config(self._write(content))


if __name__ == "__main__":
    unittest.main()
