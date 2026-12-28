"""Folder workflow with a fake pipeline: results, partial failure and log privacy."""
import logging

from PIL import Image

from text_audio_video.application.automated import validate_and_prepare_folder
from text_audio_video.application.folders import process_folder


class FakePipeline:
    def process_video(self, *, out_path, **_):
        if "bad" in out_path:
            raise RuntimeError(f"cannot write {out_path}")
        with open(out_path, "wb") as output:
            output.write(b"video")


def test_failed_video_is_reported_and_logs_hold_no_user_paths(tmp_path, caplog):
    folder = tmp_path / "private-client"
    folder.mkdir()
    (folder / "private-script.txt").write_text("texto", encoding="utf-8")
    for name in ("bad-secret.png", "good-secret.png"):
        Image.new("RGB", (90, 160)).save(folder / name)
    output = tmp_path / "private-output"
    output.mkdir()
    task = validate_and_prepare_folder(str(folder))

    with caplog.at_level(logging.INFO):
        result = process_folder(task, output, "libx264", [], False, {}, set(), None,
                                pipeline=FakePipeline(), api=None)

    assert [item["ok"] for item in result["results"]] == [False, True]
    assert [path.name for path in output.iterdir()] == ["good-secret.mp4"]
    assert "Video 1/2 failed: RuntimeError" in caplog.text
    for private in ("private-client", "private-output", "secret", "private-script"):
        assert private not in caplog.text
