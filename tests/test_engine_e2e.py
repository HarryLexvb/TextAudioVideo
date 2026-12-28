"""Real IPC -> production pipeline -> FFmpeg lifecycle tests (no paid APIs)."""
import json
import os
import queue
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil
import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]


class Client:
    def __init__(self, root, fixture_api=False, extra_env=None):
        executable = os.environ.get("TAV_TEST_ENGINE")
        if executable and fixture_api:
            pytest.skip("Packaged Engine has no injected test transcription provider")
        args = [executable] if executable else [sys.executable, "-m", "tests.fixture_engine" if fixture_api else "engine"]
        env = {**os.environ, "TAV_STATE_DIRECTORY": str(root / "state")}
        env["PYTHONIOENCODING"] = "cp1252"  # Engine must explicitly override host encoding.
        if executable:
            env["PATH"] = str(Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32")
            for name in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "DOTNET_ROOT", "TAV_MEDIA_DIRECTORY"):
                env.pop(name, None)
        if fixture_api:
            env["OPENAI_API_KEY"] = "fixture-not-a-real-key"
        # Lets a test force a specific credential state (e.g. no Gemini/Groq configured)
        # regardless of the developer machine's own dev-only .env file; a None value pops
        # the key entirely instead of overriding it.
        for key, value in (extra_env or {}).items():
            if value is None:
                env.pop(key, None)
            else:
                env[key] = value
        self.process = subprocess.Popen(args, cwd=ROOT, env=env, stdin=subprocess.PIPE,
                                        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                        text=True, encoding="utf-8")
        self.messages = queue.Queue()
        self.history = []
        self.errors = []
        self.children = []
        self.readers = [
            threading.Thread(target=self._read, daemon=True),
            threading.Thread(target=lambda: self.errors.extend(self.process.stderr), daemon=True),
        ]
        for reader in self.readers:
            reader.start()
        self.wait("ready")
        self.send("set_settings", output_dir=str(root / "output"), encoder="cpu")
        self.wait("settings_updated")

    def _read(self):
        for line in self.process.stdout:
            try:
                item = json.loads(line)
            except ValueError:
                item = {"message_type": "invalid", "line": line}
            self.history.append(item)
            self.messages.put(item)

    def send(self, kind, job=None, **payload):
        self.process.stdin.write(json.dumps({"protocol_version": 1, "message_type": kind,
                                            "job_id": job, "request_id": kind, "payload": payload}) + "\n")
        self.process.stdin.flush()

    def wait(self, kind, job=None, timeout=90):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            try:
                item = self.messages.get(timeout=min(0.5, deadline-time.monotonic()))
            except queue.Empty:
                continue
            if item["message_type"] == kind and (job is None or item.get("job_id") == job):
                return item
        raise AssertionError(f"Missing {kind}: {self.history!r}; stderr={self.errors[-8:]!r}")

    def start(self, root, job, long=True):
        text = root / f"{job}.txt"
        text.write_text("Texto de prueba. " * (200 if long else 1), encoding="utf-8")
        self.send("create_manual_job", job, image=str(root / "image.png"), text=str(text))
        self.wait("job_added", job)
        self.send("start_job", job)
        self.wait("job_started", job)

    def active_render(self):
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            for child in psutil.Process(self.process.pid).children(recursive=True):
                try:
                    if child.name().lower() == "ffmpeg.exe" and any(flag in child.cmdline() for flag in ("-loop", "rawvideo")):
                        self.children.append(child)
                        return child
                except psutil.NoSuchProcess:
                    continue
            time.sleep(0.05)
        raise AssertionError(f"No render became active: {self.history}; {self.errors[-8:]}")

    def assert_no_media(self):
        for child in self.children:
            _, alive = psutil.wait_procs([child], timeout=5)
            assert not alive, f"Owned media still alive: {child.pid}"

    def close(self):
        if self.process.poll() is None:
            self.send("shutdown")
            self.process.wait(timeout=20)
        self.assert_no_media()
        for reader in self.readers:
            reader.join(timeout=5)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            try:
                stream.close()
            except OSError:
                pass  # The engine already closed its end.


@pytest.fixture
def client(tmp_path):
    Image.new("RGB", (90, 160), (24, 80, 130)).save(tmp_path / "image.png")
    client = Client(tmp_path)
    try:
        yield client
    finally:
        client.close()


def test_cancel_full_render_then_second_job(client, tmp_path):
    client.start(tmp_path, "cancel-me")
    client.active_render()
    client.send("cancel_job", "cancel-me")
    client.wait("job_cancelled", "cancel-me", timeout=20)
    client.assert_no_media()
    client.send("get_state_snapshot")
    client.wait("state_snapshot")
    client.start(tmp_path, "second", long=False)
    result = client.wait("job_completed", "second", timeout=120)
    assert Path(result["payload"]["output"]).stat().st_size > 0
    assert not any(m["message_type"] == "invalid" for m in client.history)


def test_malformed_version_and_partial_line_recover(client):
    client.process.stdin.write('{"protocol_version":1,')
    client.process.stdin.flush()
    time.sleep(0.1)
    client.process.stdin.write('"message_type":"hello","request_id":"partial","payload":{}}\n')
    client.process.stdin.flush()
    assert client.wait("ready")["request_id"] == "partial"
    for invalid in ("not-json", '{"protocol_version":2,"message_type":"hello"}'):
        client.process.stdin.write(invalid + "\n")
        client.process.stdin.flush()
        assert client.wait("backend_error")["request_id"] is None
    client.send("get_state_snapshot")
    assert client.wait("state_snapshot")["payload"]["jobs"] == []


def test_leading_bom_on_first_line_is_tolerated(client):
    # A well-known Windows/.NET quirk (Process.StandardInput.BaseStream access
    # can flush a phantom UTF-8 BOM) means real Windows clients may prefix
    # their very first line with U+FEFF. The Engine must not reject it.
    line = json.dumps({"protocol_version": 1, "message_type": "get_state_snapshot",
                       "request_id": "bom-check", "job_id": None, "payload": {}})
    client.process.stdin.write(chr(0xFEFF) + line + "\n")
    client.process.stdin.flush()
    result = client.wait("state_snapshot")
    assert result["request_id"] == "bom-check"
    assert not any(m["message_type"] == "backend_error" for m in client.history)


@pytest.mark.parametrize("action", ["shutdown", "eof", "crash"])
def test_shutdown_eof_crash_during_real_render(client, tmp_path, action):
    client.start(tmp_path, "running")
    client.active_render()
    if action == "shutdown":
        client.send("shutdown")
    elif action == "eof":
        client.process.stdin.close()
    else:
        # Kill only the Engine process launched by this fixture.
        client.process.kill()
    client.process.wait(timeout=20)
    client.assert_no_media()
