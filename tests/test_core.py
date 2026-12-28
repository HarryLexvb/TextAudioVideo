import tempfile
import unittest
from pathlib import Path

from text_audio_video.application.automated import (
    AutomatedModeError, FolderTask, discover_automated_files,
)
from text_audio_video.infrastructure.filesystem import safe_manual_output_path


class CoreBehaviorTests(unittest.TestCase):
    def test_discover_automated_files_is_case_insensitive_and_deterministic(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            (folder / "zeta.PNG").write_bytes(b"")
            (folder / "Alpha.jpg").write_bytes(b"")
            (folder / "voice.MP3").write_bytes(b"")
            (folder / "texto.TXT").write_text("hola", encoding="utf-8")

            txt, images, audios = discover_automated_files(folder)

            self.assertEqual(txt.name, "texto.TXT")
            self.assertEqual([p.name for p in images], ["Alpha.jpg", "zeta.PNG"])
            self.assertEqual([p.name for p in audios], ["voice.MP3"])

    def test_discover_requires_exactly_one_text_file_and_an_image(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            folder = Path(raw_dir)
            (folder / "one.txt").write_text("x", encoding="utf-8")
            with self.assertRaises(AutomatedModeError):
                discover_automated_files(folder)

            (folder / "image.jpg").write_bytes(b"")
            (folder / "two.txt").write_text("y", encoding="utf-8")
            with self.assertRaises(AutomatedModeError):
                discover_automated_files(folder)

    def test_folder_task_count_matches_product_or_images_without_audio(self):
        path = Path("batch")
        task = FolderTask(
            path=path,
            text_mode="original",
            txt_path=path / "text.txt",
            images=[path / "a.jpg", path / "b.jpg"],
            audios=[path / "one.mp3", path / "two.mp3"],
        )
        self.assertEqual(task.total_videos, 4)
        task.audios = []
        self.assertEqual(task.total_videos, 2)

    def test_safe_manual_output_path_blocks_traversal_and_avoids_collisions(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            output_dir = Path(raw_dir) / "OUTPUT"
            first = safe_manual_output_path("..\\outside\\video.mp4", output_dir)
            first.touch()
            second = safe_manual_output_path("video.mp4", output_dir)

            self.assertEqual(first.parent, output_dir)
            self.assertEqual(first.name, "video.mp4")
            self.assertEqual(second.name, "video__2.mp4")

    def test_safe_manual_output_path_rejects_reserved_windows_names(self):
        with tempfile.TemporaryDirectory() as raw_dir:
            with self.assertRaises(ValueError):
                safe_manual_output_path("CON.mp4", Path(raw_dir))

if __name__ == "__main__":
    unittest.main()
