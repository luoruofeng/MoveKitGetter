import tempfile
import unittest
from pathlib import Path

from movekit_getter.config import DownloadConfig
from movekit_getter.downloader import VideoDownloader, sanitize_filename


class FakeHttpClient:
    def download_file(self, url: str, destination: Path, chunk_size: int) -> int:
        destination.write_bytes(b"VIDEO")
        return 5


class FilenameTests(unittest.TestCase):
    def test_keeps_action_name(self) -> None:
        self.assertEqual(sanitize_filename("Barbell Bench Press"), "Barbell Bench Press")

    def test_replaces_invalid_windows_characters(self) -> None:
        self.assertEqual(sanitize_filename("90/90 Hip Switches"), "90-90 Hip Switches")
        self.assertEqual(
            sanitize_filename("Seated Chin Tuck / Neck Retraction"),
            "Seated Chin Tuck - Neck Retraction",
        )
        self.assertEqual(
            sanitize_filename("Push-Up Plus on the Floor: Repetitions"),
            "Push-Up Plus on the Floor - Repetitions",
        )

    def test_trims_and_falls_back_for_empty_name(self) -> None:
        self.assertEqual(sanitize_filename("  Alpha  Press...  "), "Alpha Press")
        self.assertEqual(sanitize_filename(" ... "), "video")
        self.assertEqual(sanitize_filename("CON"), "_CON")

    def test_target_path_uses_title(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            config = DownloadConfig(output_dir=Path(tmp) / "downloads", chunk_size=1024)
            downloader = VideoDownloader(config, FakeHttpClient())  # type: ignore[arg-type]
            path, size = downloader.download("https://example.com/v.mp4", "Dead Bug")

        self.assertEqual(path, config.output_dir / "Dead Bug.mp4")
        self.assertEqual(size, 5)


if __name__ == "__main__":
    unittest.main()
