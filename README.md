# Synavelo

Author and maintainer: Harold Alejandro Villanueva Borda - https://github.com/HarryLexvb/TextAudioVideo

Windows 11 x64 desktop application for personal use that produces vertical videos from an image, text and
optional audio. The user interface is available in Spanish and English.

The product is distributed as "Synavelo"; the C# namespaces and the Python package keep the earlier name
`TextAudioVideo` / `text_audio_video`.

## Install

Build the installer (see [Development](docs/development.md)) and run `Synavelo-Setup.exe`. The installed
application needs no Python, .NET SDK or FFmpeg of its own.

## Architecture

```text
WPF / MVVM (.NET 10, self-contained)
        | JSONL IPC v1 over stdin/stdout
        v
Packaged Python engine: application -> media, infrastructure -> domain
        v
Pillow / NumPy / numexpr -> bundled FFmpeg / ffprobe
```

The engine is the only source of truth for the queue, job states, cancellation and media. WPF shows a
projection of that state. Details: [Architecture](docs/architecture.md).

## Features

- Manual mode: image, text file or typed text, optional audio and font, preview, output name.
- Automated mode: a FIFO queue of folders, each with exactly one TXT, images and optional audio.
  With audio, every image is paired with every audio file.
- Text treatment in both modes: original, format line breaks (no AI) or order with AI (Gemini, with Groq as fallback).
- Explicit retry of failed or cancelled jobs; the job list is restored when the engine restarts.
- OpenAI, Gemini and Groq keys stored with Windows DPAPI and never shown again.
- GPU encoder probe with a `libx264` fallback.
- Interface language: system, Spanish or English, applied without restarting.
- Fonts: Inter (bundled, SIL OFL 1.1) or a custom `.ttf`/`.otf`.

## Development

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install -e . --no-deps
dotnet build desktop\TextAudioVideo.Desktop\TextAudioVideo.Desktop.csproj
```

| Document | Content |
|---|---|
| [Architecture](docs/architecture.md) | Module map, data flow, constraints |
| [Development](docs/development.md) | Setup, running, dependencies, installer |
| [Testing](docs/testing.md) | Verification commands and their scope |
| [IPC protocol](docs/ipc-protocol.md) | Messages between the UI and the engine |
| [Security](docs/security.md) | Controls, accepted risks, advisories |
| [Troubleshooting](docs/troubleshooting.md) | Common problems |

## Licensing

The original code of this project is licensed under the [MIT License](LICENSE),
Copyright (c) 2026 Harold Alejandro Villanueva Borda.

The license does not cover third-party material: the Inter font (SIL Open Font License), the dependencies, or
the FFmpeg build the installer bundles, which stays under the GPLv3. The installer is for local use only.
See [Third-party notices](THIRD-PARTY-NOTICES.md).
