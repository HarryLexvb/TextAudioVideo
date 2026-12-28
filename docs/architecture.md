# Architecture

```text
WPF views -> view models -> BackendProcessClient -> JSONL v1 -> EngineServer
  -> Scheduler -> Workflows -> media (Pillow/NumPy/numexpr) -> FFmpegRunner -> FFmpeg/ffprobe
```

## Module map

| Path | Responsibility |
|---|---|
| `desktop/TextAudioVideo.Desktop/Views`, `Theme`, `Strings` | WPF presentation and localization |
| `.../ViewModels` | Observable projection of engine state |
| `.../Services` | Engine process client, preferences, logs, shell integration |
| `.../IPC`, `engine/protocol.py`, `contracts/` | Versioned protocol and shared fixtures |
| `engine/server.py` | Composition root and command dispatch |
| `src/text_audio_video/application` | Scheduler, manual and automated workflows |
| `src/text_audio_video/domain` | Jobs, errors, fonts, text rules, cancellation context |
| `src/text_audio_video/media` | Text and image composition, timing, render algorithms |
| `src/text_audio_video/infrastructure` | FFmpeg processes, AI HTTP clients, files, settings, fonts |

## Dependency direction

`application` uses `media`, `infrastructure` and `domain`; `media` uses `infrastructure` and `domain`;
`infrastructure` uses `domain`. `tests/test_architecture.py` enforces that no lower layer imports a higher one.
WPF talks to the engine only through `IBackendClient` and the protocol.

## Jobs and data flow

The engine owns the job queue, FIFO order, progress, retry, cancellation and FFmpeg lifecycle.
`get_state_snapshot` rebuilds the UI projection at startup or after a restart.

Valid transitions: `pending -> running -> completed | failed`, `running -> cancelling -> cancelled` and
`pending -> cancelled`. Retry creates a new job; a terminal state is never changed.

WPF reads stdout and stderr in background tasks and correlates requests, so the UI thread does not block.
The engine renders one job at a time; HTTP calls run in bounded, cancellable workers. Progress is coalesced
to about 10 events per second.

On Windows the engine joins a Job Object before creating children, and each FFmpeg process also has one tied
to its job, so shutdown, end of input, a crash or closing the UI ends its own processes. The queue is written
atomically; an interrupted job is restored as `failed` and needs a retry.

## Fonts

`domain/fonts.py` and `infrastructure/fonts.py` resolve the configured font to a file. Inter is the default and
the only bundled font; a custom file is the alternative. A missing or corrupt selection raises
`FontUnavailableError`; there is no silent fallback. A saved id of a retired font is migrated to Inter with a
log warning.

## Outputs

Automated jobs write to `<output_dir>/<input folder name>/`, created if needed and reused otherwise. Existing
videos are never overwritten (`__2`, `__3`). Manual jobs write directly to `output_dir`.

## Preferences and migration

`Services/AppDataMigration.cs` moves `LocalAppData\TextAudioVideo` to `LocalAppData\Synavelo` once, before
preferences are read. DPAPI is bound to the Windows user, not to the path. Theme and language share
`ui-preferences.json`. Language is presentation only and never crosses IPC.

## Constraints

- Windows only; one user; one render at a time.
- `media/video.py` holds the render algorithms. The test suite checks behavior, not pixel equality, so
  changes there need a visual comparison.
- Logs never contain exception messages or absolute paths: `infrastructure/diagnostics.py` writes exception
  types, a known reason and code locations, and `domain/redaction.py` (mirrored by `Services/LogRedaction.cs`)
  strips paths and the user name. Serialized error texts pass through the same filter.
- `queue-state.json` and protocol requests and results do contain the user's paths, because jobs need them.
  The on-screen activity list shows input folder names.
- The Python sources `gui.py` (Tkinter) and `main.py` (CLI) were retired; the WPF application is the only UI.
