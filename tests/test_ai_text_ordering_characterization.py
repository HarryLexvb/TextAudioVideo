"""Characterization tests (Fase 28): lock in the EXISTING gemini_order behavior
(provider order, URL, model, prompt shape, fallback, no-credential outcome) so this
change never alters it. No real network calls -- session.post is mocked throughout.
"""
import requests
from unittest.mock import Mock

from text_audio_video.config import GEMINI_URL, GROQ_URL, GROQ_MODEL
from text_audio_video.infrastructure.api import ApiClient
from text_audio_video.infrastructure.settings import SettingsStore


def _ok(payload):
    response = Mock(status_code=200)
    response.json.return_value = payload
    return response


def _error(status_code):
    response = Mock(status_code=status_code)
    return response


def test_gemini_order_tries_gemini_first_with_expected_url_and_prompt_shape():
    client = ApiClient(gemini_keys=["fixture-gemini-key"], groq_key="")
    client.session.post = Mock(return_value=_ok(
        {"candidates": [{"content": {"parts": [{"text": " resultado "}]}}]}))

    result = client.gemini_order("texto crudo")

    assert result == "resultado"  # exact existing behavior: .strip() applied, nothing else
    call = client.session.post.call_args
    assert call.args[0] == GEMINI_URL
    assert call.kwargs["headers"] == {"X-goog-api-key": "fixture-gemini-key"}
    prompt = call.kwargs["json"]["contents"][0]["parts"][0]["text"]
    assert prompt.startswith("Eres un editor de texto profesional.")
    assert prompt.endswith("TEXTO:\ntexto crudo")


def test_gemini_order_tries_every_configured_gemini_key_in_order_before_groq():
    client = ApiClient(gemini_keys=["primary", "secondary"], groq_key="groq-fixture")
    failing = Mock(status_code=500)
    ok = _ok({"choices": [{"message": {"content": "desde groq"}}]})
    client.session.post = Mock(side_effect=[failing, failing, failing, failing, ok])
    # (2 attempts per key due to ApiClient.request's default retry-on-5xx, x2 keys, then groq succeeds)

    result = client.gemini_order("texto")

    assert result == "desde groq"
    urls_called = [c.args[0] for c in client.session.post.call_args_list]
    assert urls_called[:4] == [GEMINI_URL] * 4
    assert urls_called[4] == GROQ_URL
    groq_call = client.session.post.call_args_list[4]
    assert groq_call.kwargs["json"]["model"] == GROQ_MODEL
    assert groq_call.kwargs["json"]["temperature"] == 0.1
    assert groq_call.kwargs["headers"] == {"Authorization": "Bearer groq-fixture"}


def test_gemini_primary_key_fails_falls_back_to_gemini_secondary_key():
    """Gemini primary key fails -> Gemini secondary key succeeds (Groq never contacted)."""
    client = ApiClient(gemini_keys=["primary", "secondary"], groq_key="groq-fixture")
    failing = _error(500)
    ok = _ok({"candidates": [{"content": {"parts": [{"text": "desde secundaria"}]}}]})
    client.session.post = Mock(side_effect=[failing, failing, ok])  # 2 attempts on primary, then secondary succeeds

    result = client.gemini_order("texto")

    assert result == "desde secundaria"
    headers_used = [c.kwargs["headers"] for c in client.session.post.call_args_list]
    assert headers_used == [{"X-goog-api-key": "primary"}] * 2 + [{"X-goog-api-key": "secondary"}]


def test_gemini_quota_429_falls_back_to_groq():
    """Fase 7: Gemini RESOURCE_EXHAUSTED/rate-limit (HTTP 429) must reach Groq automatically."""
    client = ApiClient(gemini_keys=["primary"], groq_key="groq-fixture")
    quota_exceeded = _error(429)
    ok = _ok({"choices": [{"message": {"content": "desde groq tras 429"}}]})
    client.session.post = Mock(side_effect=[quota_exceeded, quota_exceeded, ok])  # 429 is transient -> 2 attempts

    result = client.gemini_order("texto")

    assert result == "desde groq tras 429"
    urls_called = [c.args[0] for c in client.session.post.call_args_list]
    assert urls_called == [GEMINI_URL, GEMINI_URL, GROQ_URL]


def test_gemini_temporarily_unavailable_connection_error_falls_back_to_groq():
    """Fase 7: connection/timeout failures (no HTTP response at all) must also reach Groq."""
    client = ApiClient(gemini_keys=["primary"], groq_key="groq-fixture")
    ok = _ok({"choices": [{"message": {"content": "desde groq tras timeout"}}]})
    client.session.post = Mock(side_effect=[
        requests.ConnectionError("fixture: gemini unreachable"),
        requests.Timeout("fixture: gemini timed out"),
        ok,
    ])

    result = client.gemini_order("texto")

    assert result == "desde groq tras timeout"
    urls_called = [c.args[0] for c in client.session.post.call_args_list]
    assert urls_called == [GEMINI_URL, GEMINI_URL, GROQ_URL]


def test_groq_fails_falls_back_to_original_text():
    client = ApiClient(gemini_keys=["primary"], groq_key="groq-fixture")
    gemini_failing = _error(500)
    groq_failing = _error(500)
    client.session.post = Mock(side_effect=[gemini_failing, gemini_failing, groq_failing, groq_failing])

    result = client.gemini_order("  texto original  ")

    assert result == "texto original"


def test_gemini_order_falls_back_to_original_text_when_nothing_configured_or_all_fail():
    client = ApiClient(gemini_keys=[], groq_key="")
    client.session.post = Mock()  # must never be called: no provider configured

    result = client.gemini_order("  texto original  ")

    assert result == "texto original"
    client.session.post.assert_not_called()


def test_workflows_requires_a_configured_ai_provider_before_running_ai_mode(tmp_path):
    from text_audio_video.application.workflows import Workflows
    settings = SettingsStore(tmp_path)
    workflows = Workflows(pipeline=Mock(), settings=settings)

    try:
        workflows._require_ai_credentials("ai")
        raise AssertionError("expected a friendly ValueError with no configured provider")
    except ValueError as error:
        message = str(error)
        assert "Gemini" in message
        # Must be a friendly message, never a raw technical leak.
        assert "Traceback" not in message and "Error" != message.strip()

    workflows._require_ai_credentials("original")  # never required outside AI mode
    workflows._require_ai_credentials("paragraph_breaks")  # never required outside AI mode


def test_manual_job_font_must_be_ttf_or_otf_not_any_existing_file(tmp_path):
    from text_audio_video.application.workflows import Workflows
    from text_audio_video.domain.jobs import ManualJobRequest
    from text_audio_video.domain.errors import UserFacingError

    image = tmp_path / "image.png"
    image.write_bytes(b"\x89PNG")
    not_a_font = tmp_path / "random.bin"
    not_a_font.write_bytes(b"not a font")

    settings = SettingsStore(tmp_path)
    workflows = Workflows(pipeline=Mock(), settings=settings)
    request = ManualJobRequest(image=str(image), text_content="hola", font=str(not_a_font))

    try:
        workflows.validate(request)
        raise AssertionError("expected FONT_NOT_FOUND for a non-.ttf/.otf file")
    except UserFacingError as error:
        assert error.code == "FONT_NOT_FOUND"

    # A genuine .ttf path (even with placeholder bytes) is accepted by validate().
    real_font = tmp_path / "font.ttf"
    real_font.write_bytes(b"\x00\x01\x00\x00")
    request_ok = ManualJobRequest(image=str(image), text_content="hola", font=str(real_font))
    workflows.validate(request_ok)  # must not raise
