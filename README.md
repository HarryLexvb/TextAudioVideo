# Synavelo

<p align="center">
  <strong>A focused Windows desktop workflow for turning text, images, and optional audio into vertical videos.</strong><br>
  Built with a WPF front end and a supervised Python media engine.
</p>

<p align="center">
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-2563eb.svg"></a>
  <img alt="Platform: Windows 10 and 11 x64" src="https://img.shields.io/badge/platform-Windows%2010%2F11-0078D4.svg">
  <img alt=".NET 10" src="https://img.shields.io/badge/.NET-10-512BD4.svg">
  <img alt="Python 3.12" src="https://img.shields.io/badge/Python-3.12-3776AB.svg">
</p>

<p align="center">
  <a href="#overview">Overview</a> · <a href="#screenshots">Screenshots</a> · <a href="#features">Features</a> ·
  <a href="#architecture">Architecture</a> · <a href="#development-setup">Development</a> ·
  <a href="#documentation">Documentation</a>
</p>

> **Distribution note:** the source is MIT-licensed. The current installer bundles an FFmpeg build under GPLv3 and is marked for local use only until the redistribution requirements in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) are met.

## Overview

Synavelo creates vertical videos from a still image, written text, and optional audio. It offers a Windows desktop interface in English and Spanish, a persistent job queue, and a Python engine that owns media processing and job state.

The product name is **Synavelo**. The `TextAudioVideo` names remain in Python packages, namespaces, and project paths for compatibility.

## Screenshots

<p align="center">
  <img src="https://github.com/user-attachments/assets/82b05b25-2149-421c-a3bb-7b138e6db1c1" alt="Synavelo desktop application showing its initial empty queue" width="100%">
</p>
<p align="center"><em>Initial interface only: the queue is empty and the local engine is ready. No media-render workflow is shown.</em></p>

## Features

- **Manual composition:** choose an image, enter or load text, optionally add audio, choose a font, preview, and render.
- **Folder queue:** enqueue folders containing one text file, images, and optional audio; processing follows FIFO order.
- **Text handling:** preserve text, format line breaks, or request ordering with Gemini and optional Groq fallback. AI use is explicit and requires the user's own key.
- **Reliable job controls:** progress, cancellation, retry, and queue restoration after an engine restart.
- **Credential protection:** provider keys are encrypted with Windows DPAPI for the current user and are never returned through IPC.
- **Rendering choices:** probe hardware encoders and fall back to `libx264` when needed.
- **Localization and appearance:** English or Spanish, system language selection, theme preferences, Inter or a user-selected font.

## Technology stack

| Area | Technologies |
|---|---|
| Desktop UI | C#, WPF, .NET 10, MVVM |
| Media engine | Python 3.12, Pillow, NumPy, numexpr |
| Rendering | FFmpeg and FFprobe; hardware encoder probe with software fallback |
| Process boundary | Versioned JSON Lines over local standard input/output |
| Tests and quality | pytest, Ruff, mypy, compileall, .NET tests, pip-audit |
| Packaging | PyInstaller, self-contained .NET publish, Inno Setup 6 |

## Architecture

```mermaid
flowchart LR
    UI[WPF / MVVM] <-->|JSONL v1 over stdin/stdout| Engine[Python engine]
    Engine --> App[Application workflows and scheduler]
    App --> Domain[Domain rules and job state]
    App --> Media[Media composition]
    Media --> Infra[FFmpeg and filesystem adapters]
    Infra --> FFmpeg[FFmpeg / FFprobe]
    Engine --> AI[Optional provider APIs]
```

The engine is the source of truth for queue order, job lifecycle, cancellation, settings, and media operations. WPF renders a projection of engine state and communicates through a versioned local protocol. No network port is opened for UI-to-engine communication.

See [Architecture](docs/architecture.md) for module boundaries, state transitions, storage, and process lifecycle.

## Development setup

### Requirements

- Windows 10 or 11, x64
- Python 3.12
- .NET SDK 10
- FFmpeg and FFprobe available locally for development renders
- Inno Setup 6 only when building the installer

### Create an environment and install the engine

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.lock -r requirements-dev.txt
.venv\Scripts\python.exe -m pip install -e . --no-deps
```

Build the desktop application:

```powershell
dotnet build desktop\TextAudioVideo.Desktop\TextAudioVideo.Desktop.csproj
```

For the development runtime, set `TEXT_AUDIO_VIDEO_ENGINE` to the engine executable or start the Python engine directly with `python -m engine`. See [Development](docs/development.md) for the media directory, installer build, and dependency update workflow.

### Run quality checks

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m compileall -q engine src
.venv\Scripts\python.exe -m mypy
.venv\Scripts\python.exe -m pytest
dotnet test tests-dotnet\TextAudioVideo.Desktop.Tests.csproj --filter "FullyQualifiedName~Contract|FullyQualifiedName~Protocol"
```

The complete .NET suite includes tests that start processes and may read or write user-profile state. See [Testing](docs/testing.md) before running it.

## Data and privacy

Synavelo is a single-user Windows application. Jobs, queue state, and selected file paths are local. Provider keys are encrypted with DPAPI. Optional AI text ordering and transcription send the relevant request to the provider selected by the user; those integrations are not required for local rendering. Logs are redacted, but the queue state must retain paths so jobs can resume. Review [Security](docs/security.md) before handling sensitive media.

## Repository map

```text
desktop/       WPF application, view models, process client, localization
engine/        Python process entry point and JSONL command dispatch
src/           application, domain, media, and infrastructure layers
contracts/     shared protocol fixtures
tests/         Python tests and desktop UI interaction harness
tests-dotnet/  .NET protocol, client, and view-model tests
packaging/     release scripts, FFmpeg pins, and installer project
docs/          architecture, development, protocol, security, and testing guides
```

## Documentation

| Guide | Purpose |
|---|---|
| [Architecture](docs/architecture.md) | Module ownership, job lifecycle, IPC, and process handling |
| [Development](docs/development.md) | Setup, local engine, installer build, and dependency workflow |
| [JSONL IPC v1](docs/ipc-protocol.md) | Message envelope, commands, events, and limits |
| [Security](docs/security.md) | Threat model, credential handling, accepted risks, and advisory status |
| [Testing](docs/testing.md) | Quality commands and test scope |
| [Troubleshooting](docs/troubleshooting.md) | Runtime and setup issues |
| [Third-party notices](THIRD-PARTY-NOTICES.md) | Font, FFmpeg, runtime, and distribution terms |

## License and attribution

Original project code is licensed under the [MIT License](LICENSE). Copyright (c) 2026 Harold Alejandro Villanueva Borda. Third-party software and assets retain their own licenses; see [Third-party notices](THIRD-PARTY-NOTICES.md).

Maintainer: [HarryLexvb](https://github.com/HarryLexvb).
