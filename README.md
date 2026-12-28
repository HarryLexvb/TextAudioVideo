<div align="center">
  <h1>Synavelo</h1>
  <p>A Windows desktop application for turning text, images, and optional audio into vertical videos.</p>
  <p>
    <img src="https://img.shields.io/badge/Platform-Windows_10%2F11-0078D4" alt="Windows 10 and 11 x64">
    <img src="https://img.shields.io/badge/.NET-10-512BD4?logo=dotnet&amp;logoColor=white" alt=".NET 10">
    <img src="https://img.shields.io/badge/C%23-WPF-512BD4" alt="C# and WPF">
    <img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&amp;logoColor=white" alt="Python 3.12">
    <img src="https://img.shields.io/badge/FFmpeg-media-007808?logo=ffmpeg&amp;logoColor=white" alt="FFmpeg">
    <img src="https://img.shields.io/badge/pytest-testing-0A9EDC?logo=pytest&amp;logoColor=white" alt="pytest">
    <a href="LICENSE">
      <img src="https://img.shields.io/badge/License-MIT-green" alt="MIT License">
    </a>
  </p>
  <p>
    <a href="#features">Features</a> ·
    <a href="#screenshots">Screenshots</a> ·
    <a href="#architecture">Architecture</a> ·
    <a href="#development">Development</a> ·
    <a href="#distribution">Distribution</a> ·
    <a href="#documentation">Documentation</a>
  </p>
</div>

Synavelo is a Windows desktop application designed to create vertical videos from static images, written text, and optional audio.

It combines a native WPF interface with a supervised Python media engine responsible for video composition, job scheduling, rendering, and persistent queue management.

The application supports English and Spanish, manual video composition, folder-based processing, and optional AI-assisted text workflows.

The public product name is **Synavelo**. Internal Python packages, namespaces, and project paths retain the `TextAudioVideo` naming for compatibility.

> [!IMPORTANT]
> The original project code is MIT-licensed. The current installer bundles an FFmpeg build under GPLv3 and is marked for local use only until the redistribution requirements documented in [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) are met.

## Features

| Feature | Description |
| --- | --- |
| Manual composition | Select an image, enter or load text, optionally add audio, choose a font, preview the composition, and render. |
| Vertical video creation | Generate vertical video compositions using images, text, and optional audio. |
| Folder processing | Enqueue folders containing a text file, images, and optional audio. |
| Persistent queue | Preserve queued jobs and restore queue state after an engine restart. |
| FIFO scheduling | Process queued folders in first-in, first-out order. |
| Text formatting | Preserve original text or format line breaks. |
| Optional AI integration | Request text ordering through Gemini, with optional Groq fallback. |
| Progress monitoring | Display job progress through the desktop interface. |
| Job management | Support cancellation, retry, and queue restoration. |
| Hardware encoding | Probe available hardware encoders and fall back to `libx264` when required. |
| Credential protection | Encrypt provider API keys using Windows DPAPI for the current user. |
| Localization | Support English, Spanish, and system language selection. |
| Appearance | Support theme preferences, Inter, and user-selected fonts. |

AI-assisted functionality is optional and requires the user's own provider credentials.

Provider API keys are never returned through the local IPC protocol.

## Screenshots

### Desktop application

<p align="center">
  <img src="https://github.com/user-attachments/assets/82b05b25-2149-421c-a3bb-7b138e6db1c1" alt="Synavelo Windows desktop application showing its initial empty queue" width="100%">
</p>

<p align="center">
  <em>Initial application interface showing an empty job queue and a ready local engine. The capture does not demonstrate a completed media-rendering workflow.</em>
</p>

## Architecture

Synavelo uses a native Windows presentation layer and a separate Python media engine.

The WPF application is responsible for user interaction and presentation, while the Python engine owns the application workflows, queue state, job lifecycle, and media-processing operations.

### Technology stack

| Component | Technology |
| --- | --- |
| Desktop programming language | C# |
| Desktop framework | WPF |
| Desktop runtime | .NET 10 |
| Presentation architecture | MVVM |
| Media engine | Python 3.12 |
| Image processing | Pillow |
| Numerical processing | NumPy and numexpr |
| Video processing | FFmpeg and FFprobe |
| Hardware encoding | Encoder probing with software fallback |
| Inter-process communication | JSON Lines (JSONL v1) |
| Credential protection | Windows DPAPI |
| Python testing | pytest |
| Code quality | Ruff and mypy |
| Python compilation checks | compileall |
| Desktop testing | .NET test framework |
| Dependency auditing | pip-audit |
| Python packaging | PyInstaller |
| Desktop packaging | Self-contained .NET publish |
| Installer | Inno Setup 6 |

### System architecture

```mermaid
flowchart TD
    UI["Windows Desktop UI — WPF / MVVM"]
    IPC["JSONL v1 — stdin / stdout"]
    Engine["Python Media Engine"]
    App["Application Workflows and Scheduler"]
    Domain["Domain Rules and Job State"]
    Media["Media Composition"]
    Infra["FFmpeg and Filesystem Adapters"]
    FFmpeg["FFmpeg / FFprobe"]
    AI["Optional AI Provider APIs"]

    UI <--> IPC
    IPC <--> Engine

    Engine --> App
    App --> Domain
    App --> Media

    Media --> Infra
    Infra --> FFmpeg

    Engine -.-> AI
```

### Component responsibilities

| Component | Responsibility |
| --- | --- |
| WPF desktop application | User interface, input selection, previews, settings, and presentation of engine state. |
| IPC protocol | Versioned communication between the desktop application and Python engine. |
| Python engine | Command dispatch, application workflows, job scheduling, and lifecycle management. |
| Domain layer | Business rules, job state, cancellation, and processing behavior. |
| Media layer | Video composition and media-processing workflows. |
| Infrastructure layer | FFmpeg execution, filesystem operations, and external adapters. |
| AI integrations | Optional provider-assisted workflows using user-supplied credentials. |

### Process communication

The desktop application and Python engine communicate through a versioned JSON Lines protocol over local standard input and output.

The engine acts as the source of truth for:

- Queue order.
- Job lifecycle.
- Processing state.
- Cancellation.
- Application settings.
- Media operations.

The WPF interface displays a projection of the engine state rather than maintaining a separate authoritative job lifecycle.

No network port is opened for communication between the desktop interface and media engine.

See [Architecture](docs/architecture.md) and [JSONL IPC v1](docs/ipc-protocol.md) for additional implementation details.

## Development

### Requirements

- Windows 10 or Windows 11, x64.
- Python 3.12.
- .NET SDK 10.
- FFmpeg and FFprobe available locally for development renders.
- Inno Setup 6, only when building the installer.

### 1. Create the Python environment

From the repository root, open PowerShell and execute:

```powershell
py -3.12 -m venv .venv
```

Upgrade pip:

```powershell
.\.venv\Scripts\python.exe -m pip install --upgrade pip
```

### 2. Install dependencies

Install the runtime and development dependencies:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.lock -r requirements-dev.txt
```

Install the project in editable mode:

```powershell
.\.venv\Scripts\python.exe -m pip install -e . --no-deps
```

### 3. Build the desktop application

```powershell
dotnet build desktop\TextAudioVideo.Desktop\TextAudioVideo.Desktop.csproj
```

### 4. Configure the development engine

For the development runtime, configure `TEXT_AUDIO_VIDEO_ENGINE` to reference the appropriate engine executable.

The Python engine can also be started directly using:

```powershell
.\.venv\Scripts\python.exe -m engine
```

See [Development documentation](docs/development.md) for the complete desktop runtime configuration, media directory requirements, installer build process, and dependency update workflow.

## Testing and quality assurance

The repository contains Python and .NET tests covering the application engine, protocol contracts, desktop client, and view models.

### Python linting

```powershell
.\.venv\Scripts\python.exe -m ruff check .
```

### Python compilation checks

```powershell
.\.venv\Scripts\python.exe -m compileall -q engine src
```

### Static type checking

```powershell
.\.venv\Scripts\python.exe -m mypy
```

### Python automated tests

```powershell
.\.venv\Scripts\python.exe -m pytest
```

### .NET protocol and contract tests

```powershell
dotnet test tests-dotnet\TextAudioVideo.Desktop.Tests.csproj --filter "FullyQualifiedName~Contract|FullyQualifiedName~Protocol"
```

> [!NOTE]
> The complete .NET test suite includes tests that start processes and may read or write user-profile state. Review [Testing documentation](docs/testing.md) before running the complete suite.

See [Testing](docs/testing.md) for test coverage areas, execution requirements, and verification boundaries.

## Project layout

```text
desktop/
    WPF desktop application
    View models
    Engine process client
    Localization

engine/
    Python process entry point
    JSONL command dispatch

src/
    Application layer
    Domain layer
    Media processing
    Infrastructure adapters

contracts/
    Shared IPC protocol fixtures

tests/
    Python automated tests
    Desktop UI interaction harness

tests-dotnet/
    .NET protocol tests
    Process client tests
    View-model tests

packaging/
    Release scripts
    FFmpeg version pins
    Installer configuration

docs/
    Architecture
    Development
    IPC protocol
    Security
    Testing
    Troubleshooting
```

Internal project paths retain the `TextAudioVideo` naming for compatibility, while the desktop application uses the Synavelo product name.

## Security and data privacy

Synavelo is designed as a single-user Windows desktop application.

### Local data

The following information is maintained locally by the application:

- Job and queue state.
- Selected media file paths.
- Application settings.
- Local processing information.

Queue state retains the file paths required to restore and resume jobs.

Application logs use redaction to reduce accidental exposure of sensitive information.

### API credentials

Provider API keys are encrypted using Windows Data Protection API (DPAPI) for the current Windows user.

Keys are not returned through the desktop-to-engine IPC protocol.

### Optional AI services

Optional AI-assisted text ordering and transcription send the relevant request data to the provider selected by the user.

AI integrations:

- Are optional.
- Require user-supplied credentials.
- Are not required for local video rendering.
- May transmit relevant content to external providers.

Review the applicable provider privacy terms before processing confidential or sensitive content.

See [Security](docs/security.md) for the threat model, credential handling, accepted risks, and advisory status.

## Distribution

Synavelo includes packaging components for creating a Windows desktop distribution.

| Component | Purpose |
| --- | --- |
| PyInstaller | Package the Python media engine. |
| Self-contained .NET publish | Package the Windows desktop application and required .NET runtime. |
| Inno Setup 6 | Build the Windows installer. |
| FFmpeg and FFprobe | Provide media processing and inspection capabilities. |

### Distribution status

The current installer is marked for local use only.

The original project code is licensed under MIT. The bundled FFmpeg build is licensed under GPLv3, and third-party software, components, fonts, and assets retain their respective licenses.

The documented redistribution requirements must be addressed before distributing the current installer.

See [Third-party notices](THIRD-PARTY-NOTICES.md) for licensing and distribution details.

For installer build instructions, see [Development](docs/development.md).

## Documentation

| Document | Description |
| --- | --- |
| [Architecture](docs/architecture.md) | Module responsibilities, job lifecycle, IPC, storage, and process handling. |
| [Development](docs/development.md) | Environment setup, local engine configuration, installer builds, and dependency management. |
| [JSONL IPC v1](docs/ipc-protocol.md) | Protocol envelopes, commands, events, and communication limits. |
| [Security](docs/security.md) | Threat model, credential protection, accepted risks, and security advisories. |
| [Testing](docs/testing.md) | Automated testing, quality checks, and verification boundaries. |
| [Troubleshooting](docs/troubleshooting.md) | Runtime issues and development setup troubleshooting. |
| [Third-party notices](THIRD-PARTY-NOTICES.md) | Third-party software, font, FFmpeg, runtime, and distribution terms. |

## License

The original project code is distributed under the [MIT License](LICENSE).

Third-party software and assets retain their respective licenses. See [THIRD-PARTY-NOTICES.md](THIRD-PARTY-NOTICES.md) for additional information.

Copyright (c) 2026 Harold Alejandro Villanueva Borda.

## Author

**Harold Alejandro Villanueva Borda**

[GitHub](https://github.com/HarryLexvb) · [Email](mailto:harrylex8@gmail.com)
