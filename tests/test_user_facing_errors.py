"""User-facing error classification: which exceptions carry a stable machine-readable
`code` (+ optional `params`) that WPF can localize, versus exceptions that keep flowing as
plain `detail` text (unclassified, exactly as before this existed). Language selection never
enters this picture: the Engine only ever emits `code`/`params`/`detail`, never a language."""
import time

import pytest
from PIL import Image

from text_audio_video.application.automated import AutomatedModeError, discover_automated_files, validate_and_prepare_folder
from text_audio_video.application.scheduler import Scheduler
from text_audio_video.domain.errors import UserFacingError
from text_audio_video.domain.jobs import AutomatedJobRequest, parse_request
from text_audio_video.infrastructure.filesystem import resolve_automated_output_directory, safe_manual_output_path
from text_audio_video.infrastructure.fonts import resolve as resolve_font, FontUnavailableError
from text_audio_video.infrastructure.settings import SettingsStore

from .test_engine_e2e import Client


def eventually(predicate):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.01)
    raise AssertionError("State did not converge")


# --- domain.errors.UserFacingError is purely additive -----------------------------------

def test_user_facing_error_str_is_unaffected_by_code_and_params():
    error = UserFacingError("Image file does not exist", code="IMAGE_NOT_FOUND")
    assert str(error) == "Image file does not exist"
    assert isinstance(error, ValueError)
    assert error.code == "IMAGE_NOT_FOUND"
    assert error.params == {}


# --- Predictable, code-classified sites (a representative sample per module) ------------

def test_manual_missing_image_and_text_carries_code():
    with pytest.raises(UserFacingError) as excinfo:
        parse_request("manual", {"image": "", "text": "", "text_content": ""})
    assert excinfo.value.code == "MANUAL_IMAGE_AND_TEXT_REQUIRED"


def test_automated_no_text_file_carries_code(tmp_path):
    (tmp_path / "image.png").write_bytes(b"fixture")
    with pytest.raises(AutomatedModeError) as excinfo:
        discover_automated_files(tmp_path)
    assert excinfo.value.code == "AUTOMATED_NO_TEXT_FILE"


def test_automated_multiple_text_files_carries_code_and_filenames(tmp_path):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    (tmp_path / "b.txt").write_text("b", encoding="utf-8")
    (tmp_path / "image.png").write_bytes(b"fixture")
    with pytest.raises(AutomatedModeError) as excinfo:
        discover_automated_files(tmp_path)
    assert excinfo.value.code == "AUTOMATED_MULTIPLE_TEXT_FILES"
    assert excinfo.value.params == {"count": 2}
    assert "a.txt" not in str(excinfo.value)


def test_automated_no_images_carries_code(tmp_path):
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    with pytest.raises(AutomatedModeError) as excinfo:
        discover_automated_files(tmp_path)
    assert excinfo.value.code == "AUTOMATED_NO_IMAGES"


def test_automated_folder_not_found_carries_code(tmp_path):
    with pytest.raises(AutomatedModeError) as excinfo:
        validate_and_prepare_folder(str(tmp_path / "missing"))
    assert excinfo.value.code == "AUTOMATED_FOLDER_NOT_FOUND"


def test_automated_empty_path_carries_code():
    with pytest.raises(AutomatedModeError) as excinfo:
        validate_and_prepare_folder("   ")
    assert excinfo.value.code == "AUTOMATED_EMPTY_PATH"


def test_output_name_empty_carries_code(tmp_path):
    with pytest.raises(UserFacingError) as excinfo:
        safe_manual_output_path("", tmp_path)
    assert excinfo.value.code == "OUTPUT_NAME_EMPTY"


def test_output_name_reserved_by_windows_carries_code(tmp_path):
    with pytest.raises(UserFacingError) as excinfo:
        safe_manual_output_path("CON", tmp_path)
    assert excinfo.value.code == "OUTPUT_NAME_RESERVED_BY_WINDOWS"


def test_output_folder_name_unresolved_carries_code(tmp_path):
    with pytest.raises(UserFacingError) as excinfo:
        resolve_automated_output_directory(tmp_path, tmp_path / "..")
    assert excinfo.value.code == "OUTPUT_FOLDER_NAME_UNRESOLVED"


def test_font_unknown_id_carries_code():
    with pytest.raises(FontUnavailableError) as excinfo:
        resolve_font("bundled", "not-a-real-font-id", None)
    assert excinfo.value.code == "FONT_UNKNOWN_ID"


def test_font_custom_not_configured_carries_code():
    with pytest.raises(FontUnavailableError) as excinfo:
        resolve_font("custom", "irrelevant", None)
    assert excinfo.value.code == "FONT_CUSTOM_NOT_CONFIGURED"


def test_settings_output_dir_required_carries_code(tmp_path):
    with pytest.raises(UserFacingError) as excinfo:
        SettingsStore(tmp_path).update({"output_dir": "   "})
    assert excinfo.value.code == "SETTINGS_OUTPUT_DIR_REQUIRED"


def test_settings_custom_font_not_found_carries_code(tmp_path):
    with pytest.raises(UserFacingError) as excinfo:
        SettingsStore(tmp_path).update({"font_mode": "custom", "custom_font_path": str(tmp_path / "missing.ttf")})
    assert excinfo.value.code == "FONT_CUSTOM_NOT_FOUND"


# --- Scheduler-level classification (job_failed code/params/detail) ---------------------

def test_scheduler_emits_code_and_params_for_a_classified_error(tmp_path):
    events = []
    scheduler = Scheduler(lambda request: (_ for _ in ()).throw(UserFacingError("boom", code="SOME_CODE", n=3)),
                          lambda message_type, **payload: events.append((message_type, payload)), tmp_path / "queue.json")
    try:
        job = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(job.job_id)
        # Wait for the job_failed *event*, not just the status flip -- the worker sets
        # job.status before it calls emit(), so polling status alone races the emit call.
        eventually(lambda: any(k == "job_failed" for k, _ in events))
        failed = next(p for k, p in events if k == "job_failed")
        assert failed["code"] == "SOME_CODE"
        assert failed["params"] == {"n": 3}
        assert failed["detail"] == "boom"
    finally:
        scheduler.shutdown()


def test_scheduler_falls_back_to_generic_code_for_an_unclassified_error(tmp_path):
    events = []
    scheduler = Scheduler(lambda request: (_ for _ in ()).throw(RuntimeError("some internal subprocess detail")),
                          lambda message_type, **payload: events.append((message_type, payload)), tmp_path / "queue.json")
    try:
        job = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(job.job_id)
        eventually(lambda: any(k == "job_failed" for k, _ in events))
        failed = next(p for k, p in events if k == "job_failed")
        assert failed["code"] == "RENDER_FAILED_GENERIC"
        assert failed["params"] == {}
        assert "some internal subprocess detail" not in failed["detail"]
    finally:
        scheduler.shutdown()


def test_scheduler_emits_no_code_for_a_classified_but_uncoded_error(tmp_path):
    """A ValueError that was deliberately NOT given a code (internal/protocol invariant)
    still passes its detail through unchanged, with code=None -- WPF falls back to detail."""
    events = []
    scheduler = Scheduler(lambda request: (_ for _ in ()).throw(ValueError("Unsupported job request")),
                          lambda message_type, **payload: events.append((message_type, payload)), tmp_path / "queue.json")
    try:
        job = scheduler.add(AutomatedJobRequest("A"))
        scheduler.start(job.job_id)
        eventually(lambda: any(k == "job_failed" for k, _ in events))
        failed = next(p for k, p in events if k == "job_failed")
        assert failed["code"] is None
        assert failed["detail"] == "Unsupported job request"
    finally:
        scheduler.shutdown()


def test_queue_closed_and_duplicate_folder_carry_codes(tmp_path):
    scheduler = Scheduler(lambda request: [], lambda *a, **k: None, tmp_path / "queue.json")
    try:
        scheduler.add(AutomatedJobRequest("A"))
        with pytest.raises(UserFacingError) as duplicate:
            scheduler.add(AutomatedJobRequest("A"))
        assert duplicate.value.code == "AUTOMATED_FOLDER_ALREADY_QUEUED"
        scheduler.finish_queue()
        with pytest.raises(UserFacingError) as closed:
            scheduler.add(AutomatedJobRequest("B"))
        assert closed.value.code == "QUEUE_CLOSED"
    finally:
        scheduler.shutdown()


# --- Real, end-to-end wire verification (actual Engine subprocess, no paid APIs) --------

def test_backend_error_over_real_ipc_carries_code_for_automated_folder_not_found(tmp_path):
    client = Client(tmp_path)
    try:
        client.send("create_job", "missing-folder", folder=str(tmp_path / "does-not-exist"), text_mode="original")
        error = client.wait("backend_error")
        assert error["payload"]["code"] == "AUTOMATED_FOLDER_NOT_FOUND"
    finally:
        client.close()


def test_backend_error_over_real_ipc_carries_code_for_ai_credential_required(tmp_path):
    folder = tmp_path / "input"
    folder.mkdir()
    (folder / "text.txt").write_text("Texto de prueba.", encoding="utf-8")
    Image.new("RGB", (90, 160), (40, 60, 140)).save(folder / "image.png")
    # Force a hermetic no-credentials state regardless of this machine's own dev-only .env:
    # popping the vars is not enough since main() calls load_dotenv(override=False), which
    # would just refill them from the real .env file -- an explicit empty string survives that.
    no_ai_keys = {"GEMINI_API_KEY": "", "GEMINI_API_KEY_2": "", "GROQ_API_KEY": ""}
    client = Client(tmp_path, extra_env=no_ai_keys)
    try:
        client.send("create_job", "needs-ai", folder=str(folder), text_mode="ai")
        error = client.wait("backend_error")
        assert error["payload"]["code"] == "AI_CREDENTIAL_REQUIRED"
    finally:
        client.close()
