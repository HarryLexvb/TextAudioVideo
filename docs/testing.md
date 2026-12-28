# Testing

```powershell
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m compileall -q engine src
.venv\Scripts\python.exe -m mypy
.venv\Scripts\python.exe -m pytest
.venv\Scripts\python.exe -m pip check
.venv\Scripts\python.exe -m pip_audit -r requirements.lock --progress-spinner off
dotnet test tests-dotnet\TextAudioVideo.Desktop.Tests.csproj --nologo
```

The Python suite uses a real FFmpeg for manual renders with and without audio, the automated image by audio
pairing, FIFO order, partial failure, cancellation, shutdown, end of input and crash. Paid APIs are replaced
by test doubles. `mypy` covers only the files listed in `pyproject.toml`.

The C# tests cover the protocol, view models and a real engine client. Some of them start processes and read
or write the user profile; to run only the ones that do not:

```powershell
dotnet test tests-dotnet\TextAudioVideo.Desktop.Tests.csproj --filter "FullyQualifiedName~Contract|FullyQualifiedName~Protocol"
```

## UI interaction harness

```powershell
.venv\Scripts\python.exe tests\ui_interaction\prepare_ui_fixture.py <temporary folder>
powershell -ExecutionPolicy Bypass -File tests\ui_interaction\Test-WpfInteraction.ps1 -Executable <path to exe> -FixtureDirectory <temporary folder>
```

It opens the real window and exercises 1000 rows, scrolling, resizing, settings during a render, cancel, the
next job and closing during a render. A pass on a development machine does not prove a clean machine works.
