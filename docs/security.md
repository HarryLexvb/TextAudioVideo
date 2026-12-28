# Security

Threat model: a single-user Windows desktop application. Nothing listens on a network port.

## Controls

- AI provider keys encrypted with Windows DPAPI; `settings.json` lists only which keys exist.
- Subprocesses use argument lists with `shell=False`; the bundled FFmpeg is preferred.
- Per-job temporary files; output names cannot traverse directories or use reserved DOS names.
- HTTP with session reuse, timeouts, retry of transient errors and cancellation.
- Validated local JSONL protocol; Job Objects contain child processes.
- `pip-audit` is part of the release gates.

## Provider credentials

Providers: OpenAI, Google Gemini (with an optional secondary key) and Groq. Each user supplies their own keys;
none is packaged.

- `SettingsStore` (`src/text_audio_video/infrastructure/settings.py`) encrypts each key with DPAPI for the
  current user into `%LOCALAPPDATA%\Synavelo\credentials.dpapi`.
- `set_settings` accepts `secrets` and `delete_secrets`. No IPC command returns a key value; do not add one.
- The UI shows only whether a key is configured. To change a key, delete it and add the new one.
- "Order with AI" uses Gemini first and Groq if Gemini fails or is not configured.
- `.env` is loaded only in development; the packaged engine never reads it.

Never log settings payloads, `Authorization` headers or secrets. `frontend.log` and `engine.log` rotate at 4 MiB.
Logs and serialized errors are filtered for paths; see [Architecture](architecture.md#constraints).

## Defensive review of 2026-09-09

Fixed at that time: an output-directory containment race (junction planted before `mkdir`); a malformed
`backend_error` dropping the whole UI connection; the scheduler thread dying if event delivery failed;
locking and ownership races in `FFmpegRunner` and `BackendProcessClient`; a DPAPI buffer leak on an error
path; AI calls blocking forever on a half-sent response; and manual jobs accepting a non-font file as a font.

## Accepted risks

- `TEXT_AUDIO_VIDEO_ENGINE` overrides the engine executable (same user; needed for development).
- No ACL or ownership check on the configured output directory.
- The FFmpeg pin is trust on first use; there is no upstream signature.
- The 2 MiB protocol limit applies after `ReadLineAsync`, so it bounds acceptance, not memory.

## Accepted dependency advisories

Reviewed on 2026-12-28 with `pip-audit`, the GitHub Advisory Database and PyPI.

| Advisory | Package | Severity | Affected condition | Status |
|---|---|---|---|---|
| [GHSA-rr9w-vmjp-9cg9](https://github.com/advisories/GHSA-rr9w-vmjp-9cg9) (CVE-2026-137940) | Pillow 13.0.0 and earlier | medium (crash) | an `ImageMath` integer division or modulo of `INT32_MIN` by `-1` | open: no patched release exists |

This project never imports `PIL.ImageMath`, and `tests/test_architecture.py` fails if that changes, so the
affected code is not reached. Upgrade Pillow when a release lists the fix.
