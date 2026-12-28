import json
import subprocess
import threading
import time
import numpy as np
import pytest
from pathlib import Path

from PIL import Image

from text_audio_video.config import _bundled_binary
from text_audio_video.media import video as video_module
from tests.test_engine_e2e import Client


def audio_fixture(path):
    subprocess.run([_bundled_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=1", "-y", str(path)], check=True, timeout=15)


def probe(path):
    result = subprocess.run([_bundled_binary("ffprobe"), "-v", "error", "-show_streams",
                             "-show_format", "-of", "json", str(path)],
                            capture_output=True, check=True, timeout=15)
    return json.loads(result.stdout)


def assert_video(path, audio=False, width=1080):
    media = probe(path)
    video = next(s for s in media["streams"] if s["codec_type"] == "video")
    assert video["codec_name"] == "h264"
    assert (video["width"], video["height"]) == (width, width * 16 // 9)
    assert any(s["codec_type"] == "audio" for s in media["streams"]) is audio
    duration = float(media["format"]["duration"])
    assert 0.8 <= duration <= 1.3 if audio else 2 <= duration <= 10


def test_manual_audio_and_no_audio_real_pipeline(tmp_path):
    Image.new("RGB", (90, 160), (40, 60, 140)).save(tmp_path / "image.png")
    audio_fixture(tmp_path / "audio.wav")
    client = Client(tmp_path, fixture_api=True)
    try:
        for use_audio in (False, True):
            identifier = f"manual-{use_audio}"
            client.send("create_manual_job", identifier, image=str(tmp_path / "image.png"),
                        text_content="Texto de prueba.", audio=str(tmp_path / "audio.wav") if use_audio else None)
            client.wait("job_added", identifier)
            client.send("start_job", identifier)
            result = client.wait("job_completed", identifier, timeout=120)
            assert_video(Path(result["payload"]["output"]), use_audio)
    finally:
        client.close()


@pytest.mark.parametrize("action", ["cancel", "shutdown"])
def test_audio_slice_render_cancellation_and_shutdown(tmp_path, action):
    Image.new("RGB", (90, 160), (40, 60, 140)).save(tmp_path / "image.png")
    audio = tmp_path / "long.wav"
    subprocess.run([_bundled_binary("ffmpeg"), "-v", "error", "-f", "lavfi", "-i",
                    "sine=frequency=440:duration=30", "-y", str(audio)], check=True, timeout=15)
    client = Client(tmp_path, fixture_api=True)
    try:
        client.send("create_manual_job", "audio-long", image=str(tmp_path / "image.png"),
                    text_content="Texto de prueba. " * 30, audio=str(audio))
        client.wait("job_added", "audio-long")
        client.send("start_job", "audio-long")
        client.active_render()
        if action == "cancel":
            client.send("cancel_job", "audio-long")
            client.wait("job_cancelled", "audio-long", timeout=20)
        else:
            client.send("shutdown")
            client.process.wait(timeout=20)
        client.assert_no_media()
    finally:
        client.close()


def test_render_slice_loop_joins_background_thread_and_surfaces_compute_error(tmp_path, monkeypatch):
    """Cluster 8 regression: a broken pipe *and* an independently-failing
    background compute thread in the same iteration must not leak the
    thread, must not leak temp files, and must surface the more informative
    compute error instead of a generic ffmpeg-return-code message."""
    worker_done = threading.Event()
    call_count = {"n": 0}
    real_composite = video_module._composite_frame

    def fake_composite(bg_f32, txt_1ma, txt_pre, top, H, out_f32, out_u8):
        call_count["n"] += 1
        if call_count["n"] == 1:
            # Synchronous frame-0 precompute: let it run for real.
            return real_composite(bg_f32, txt_1ma, txt_pre, top, H, out_f32, out_u8)
        # Background compute for frame 1: fails independently of the pipe,
        # with enough delay that a caller which does NOT join this thread
        # would already have returned/raised before this completes.
        try:
            time.sleep(0.2)
            raise RuntimeError("synthetic background compute failure")
        finally:
            worker_done.set()

    monkeypatch.setattr(video_module, "_composite_frame", fake_composite)

    created_paths = []
    real_new_temp_path = video_module._new_temp_path

    def tracking_new_temp_path(prefix, suffix):
        path = real_new_temp_path(prefix, suffix)
        created_paths.append(path)
        return path

    monkeypatch.setattr(video_module, "_new_temp_path", tracking_new_temp_path)

    class FakeStdin:
        def write(self, data):
            raise BrokenPipeError("synthetic broken pipe")

        def close(self):
            pass

    class FakeProcess:
        def __init__(self):
            self.stdin = FakeStdin()
            self.returncode = 0

    class FakeManaged:
        def __init__(self, process):
            self.process = process

    class FakeFFmpeg:
        binary = "ffmpeg"

        def start(self, args, *, job_id, stdin=None, stderr=None):
            return FakeManaged(FakeProcess())

        def wait(self, managed, timeout=None):
            managed.process.returncode = 0
            return 0

    class FakeTools:
        def __init__(self):
            self.ffmpeg = FakeFFmpeg()

    pipeline = video_module.VideoPipeline(FakeTools())
    H = W = 4
    scene = {
        "bg_f32": np.zeros((H, W, 3), dtype=np.float32),
        "txt_pre": np.zeros((H, W, 3), dtype=np.float32),
        "txt_1ma": np.ones((H, W, 1), dtype=np.float32),
        "col_h": H,
    }

    with pytest.raises(RuntimeError) as exc_info:
        pipeline.render_slice_loop(
            scene=scene, W=W, H=H,
            y_centers=[H / 2, H / 2], times=[0.0, 1.5],
            duration=1.5, fps=2,
            codec="libx264", codec_flags=[],
            out_path=str(tmp_path / "out.mp4"),
        )

    # Proves the background thread was joined before render_slice_loop
    # returned control: without the fix this assertion fails because the
    # function raises the generic ffmpeg error well before the 0.2s sleep
    # in the background thread elapses.
    assert worker_done.is_set()
    assert "synthetic background compute failure" in str(exc_info.value)
    assert isinstance(exc_info.value.__cause__, RuntimeError)
    assert "synthetic background compute failure" in str(exc_info.value.__cause__)
    for path in created_paths:
        assert not path.exists(), f"leaked temp file: {path}"


def test_render_slice_loop_compute_error_alone_is_not_masked_by_open_handle(tmp_path, monkeypatch):
    """Cluster 8 follow-up regression: when *only* the background compute
    thread fails (the ffmpeg pipe write itself succeeds), the real compute
    error must propagate to the caller -- not a PermissionError raised by
    trying to unlink err_log/tmp while our own `ferr_file` handle (opened
    earlier in the same call) is still open. On Windows, deleting a file
    with an open handle raises `PermissionError: [WinError 32]`; an early
    cleanup attempt that runs before `ferr_file.close()` would silently
    replace the informative compute error with that confusing I/O error."""
    call_count = {"n": 0}
    real_composite = video_module._composite_frame

    def fake_composite(bg_f32, txt_1ma, txt_pre, top, H, out_f32, out_u8):
        call_count["n"] += 1
        if call_count["n"] == 1:
            return real_composite(bg_f32, txt_1ma, txt_pre, top, H, out_f32, out_u8)
        raise RuntimeError("synthetic background compute failure, pipe intact")

    monkeypatch.setattr(video_module, "_composite_frame", fake_composite)

    created_paths = []
    real_new_temp_path = video_module._new_temp_path

    def tracking_new_temp_path(prefix, suffix):
        path = real_new_temp_path(prefix, suffix)
        created_paths.append(path)
        return path

    monkeypatch.setattr(video_module, "_new_temp_path", tracking_new_temp_path)

    class FakeStdin:
        def __init__(self):
            self.writes = 0

        def write(self, data):
            # The pipe itself is healthy in this scenario -- only the
            # background compute thread fails.
            self.writes += 1

        def close(self):
            pass

    class FakeProcess:
        def __init__(self):
            self.stdin = FakeStdin()
            self.returncode = 0

    class FakeManaged:
        def __init__(self, process):
            self.process = process

    class FakeFFmpeg:
        binary = "ffmpeg"

        def start(self, args, *, job_id, stdin=None, stderr=None):
            return FakeManaged(FakeProcess())

        def wait(self, managed, timeout=None):
            managed.process.returncode = 0
            return 0

    class FakeTools:
        def __init__(self):
            self.ffmpeg = FakeFFmpeg()

    pipeline = video_module.VideoPipeline(FakeTools())
    H = W = 4
    scene = {
        "bg_f32": np.zeros((H, W, 3), dtype=np.float32),
        "txt_pre": np.zeros((H, W, 3), dtype=np.float32),
        "txt_1ma": np.ones((H, W, 1), dtype=np.float32),
        "col_h": H,
    }

    with pytest.raises(RuntimeError) as exc_info:
        pipeline.render_slice_loop(
            scene=scene, W=W, H=H,
            y_centers=[H / 2, H / 2], times=[0.0, 1.5],
            duration=1.5, fps=2,
            codec="libx264", codec_flags=[],
            out_path=str(tmp_path / "out.mp4"),
        )

    # Must be the real compute error itself -- not a PermissionError from
    # unlinking err_log/tmp while a handle to them is still open.
    assert exc_info.type is RuntimeError
    assert "synthetic background compute failure" in str(exc_info.value)
    for path in created_paths:
        assert not path.exists(), f"leaked temp file: {path}"


def test_render_slice_loop_normal_completion_unaffected(tmp_path, monkeypatch):
    """Ordinary rendering (no pipe failure, no compute failure) still
    completes normally and cleans up its temp files -- the cluster 8 fix
    (error-priority + thread join + cleanup ordering) only changes behaviour
    on the failure paths exercised by the two tests above."""
    created_paths = []
    real_new_temp_path = video_module._new_temp_path

    def tracking_new_temp_path(prefix, suffix):
        path = real_new_temp_path(prefix, suffix)
        created_paths.append(path)
        return path

    monkeypatch.setattr(video_module, "_new_temp_path", tracking_new_temp_path)

    class FakeStdin:
        def __init__(self):
            self.writes = []

        def write(self, data):
            self.writes.append(data)

        def close(self):
            pass

    class FakeProcess:
        def __init__(self):
            self.stdin = FakeStdin()
            self.returncode = 0

    class FakeManaged:
        def __init__(self, process):
            self.process = process

    class FakeFFmpeg:
        binary = "ffmpeg"

        def __init__(self):
            self.output_path = None

        def start(self, args, *, job_id, stdin=None, stderr=None):
            # Last positional arg on this command line is always the output
            # path (see render_slice_loop's base_cmd construction).
            self.output_path = Path(args[-1])
            return FakeManaged(FakeProcess())

        def wait(self, managed, timeout=None):
            managed.process.returncode = 0
            # Simulate ffmpeg having produced the output file by the time it exits.
            if self.output_path is not None:
                self.output_path.write_bytes(b"fake-mp4-bytes")
            return 0

    class FakeTools:
        def __init__(self):
            self.ffmpeg = FakeFFmpeg()

    pipeline = video_module.VideoPipeline(FakeTools())
    H = W = 4
    scene = {
        "bg_f32": np.zeros((H, W, 3), dtype=np.float32),
        "txt_pre": np.zeros((H, W, 3), dtype=np.float32),
        "txt_1ma": np.ones((H, W, 1), dtype=np.float32),
        "col_h": H,
    }
    out_path = tmp_path / "out.mp4"

    pipeline.render_slice_loop(
        scene=scene, W=W, H=H,
        y_centers=[H / 2, H / 2], times=[0.0, 1.5],
        duration=1.5, fps=2,
        codec="libx264", codec_flags=[],
        out_path=str(out_path),
    )

    assert out_path.read_bytes() == b"fake-mp4-bytes"
    for path in created_paths:
        assert not path.exists(), f"leaked temp file: {path}"


def test_automated_cartesian_matching_and_multiple_folder_fifo(tmp_path):
    # Preserve the actual legacy rule: every image is paired with every audio.
    # Three images/two audios produce SIX videos, not repeat-last matching.
    folders = []
    for name in ("A", "B", "C"):
        folder = tmp_path / name
        folder.mkdir()
        (folder / "text.txt").write_text("Texto de prueba.", encoding="utf-8")
        for index in range(3 if name == "A" else 1):
            Image.new("RGB", (90, 160), (50 + index * 40, 80, 140)).save(folder / f"image{index}.png")
        if name == "A":
            for index in range(2):
                audio_fixture(folder / f"audio{index}.wav")
        folders.append(folder)
    client = Client(tmp_path, fixture_api=True)
    try:
        for folder in folders:
            client.send("create_job", folder.name, folder=str(folder), text_mode="original")
            client.wait("job_added", folder.name)
        client.send("start_queue")
        for folder in folders:
            completed = client.wait("job_completed", folder.name, timeout=180)
            outputs = completed["payload"]["outputs"]
            assert len(outputs) == (6 if folder.name == "A" else 1)
            expected_dir = tmp_path / "output" / folder.name
            for output in outputs:
                # Objetivo 2: grouped under output_root/<input folder name>/, isolated per folder.
                assert Path(output).parent == expected_dir
                assert_video(output, audio=folder.name == "A")
        assert [m["job_id"] for m in client.history if m["message_type"] == "job_started"] == ["A", "B", "C"]
        # Never mixed: A/B/C each resolve to their own distinct output subdirectory.
        assert len({tmp_path / "output" / f.name for f in folders}) == 3
    finally:
        client.close()


def test_partial_folder_failure_preserves_completed_outputs(tmp_path):
    folder = tmp_path / "partial"
    folder.mkdir()
    (folder / "text.txt").write_text("Texto de prueba.", encoding="utf-8")
    (folder / "a-broken.png").write_bytes(b"not an image")
    Image.new("RGB", (90, 160), (40, 60, 140)).save(folder / "b-valid.png")
    client = Client(tmp_path)
    try:
        client.send("create_job", "partial", folder=str(folder), text_mode="original")
        client.wait("job_added", "partial")
        client.send("start_job", "partial")
        result = client.wait("job_failed", "partial")
        outputs = result["payload"]["outputs"]
        assert len(outputs) == 1
        expected_dir = tmp_path / "output" / "partial"
        assert Path(outputs[0]).parent == expected_dir
        assert_video(outputs[0])
        assert not (expected_dir / "a-broken.mp4").exists()
    finally:
        client.close()


def test_automated_without_audio_runs_in_packaged_engine(tmp_path):
    folder = tmp_path / "offline-folder"
    folder.mkdir()
    (folder / "text.txt").write_text("Texto de prueba.", encoding="utf-8")
    Image.new("RGB", (90, 160), (40, 60, 140)).save(folder / "image.png")
    client = Client(tmp_path)
    try:
        client.send("create_job", "offline", folder=str(folder), text_mode="original")
        client.wait("job_added", "offline")
        client.send("start_job", "offline")
        result = client.wait("job_completed", "offline", timeout=120)
        outputs = result["payload"]["outputs"]
        assert len(outputs) == 1
        assert Path(outputs[0]).parent == tmp_path / "output" / "offline-folder"
        assert_video(outputs[0])
    finally:
        client.close()
