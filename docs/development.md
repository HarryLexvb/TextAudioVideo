# Development

Requirements: Windows 10/11 x64, Python 3.12, .NET SDK 10, a local FFmpeg, and Inno Setup 6 for the installer.

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install -e . --no-deps
dotnet build desktop\TextAudioVideo.Desktop\TextAudioVideo.Desktop.csproj
```

## Running

`python -m engine` starts the engine alone. Set `TAV_MEDIA_DIRECTORY` to a folder with `ffmpeg.exe` and
`ffprobe.exe`. stdout carries JSONL only; logs go to `%LOCALAPPDATA%\Synavelo\engine.log`.

The packaged application runs `engine\Synavelo.Engine.exe` and never falls back to a global Python. For
development, `TEXT_AUDIO_VIDEO_ENGINE` overrides that path.

## Code placement

Job rules belong to `domain` and `application`; HTTP, files, settings and FFmpeg to `infrastructure`;
rendering to `media`; presentation to WPF. Do not add a second Python user interface.

## Dependencies

`requirements.txt` lists direct dependencies. `requirements.lock` pins the runtime graph for Windows x64 and
Python 3.12 and is what development and audits use. Update it deliberately and rerun `pip-audit`.

## Installer

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build-release.ps1 -FfmpegDirectory <folder with ffmpeg.exe and ffprobe.exe> -LocalUseOnly
```

`-LocalUseOnly` acknowledges that the installer must not be distributed; see
[Third-party notices](../THIRD-PARTY-NOTICES.md).

The script checks FFmpeg against `packaging/ffmpeg-checksums.json`, runs the quality gates, packages the
engine with PyInstaller, publishes the self-contained WPF application and compiles the installer to
`packaging/installer-output/Synavelo-Setup.exe`.

## FFmpeg provenance

`packaging/ffmpeg-checksums.json` pins `ffmpeg.exe` and `ffprobe.exe` from `ffmpeg-8.1.1-full_build.zip`, published
on Gyan's FFmpeg builds page: https://www.gyan.dev/ffmpeg/builds/
(zip SHA-256 `49b28c5f16addd40239a66949973458769b7056fb7752c30ac0d53389d09a552`). Both pins were checked against
that file on 2026-12-28. When changing versions, download from the same publication, check the zip SHA-256 and
update the pins.
