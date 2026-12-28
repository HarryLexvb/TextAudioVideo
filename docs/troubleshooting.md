# Troubleshooting

- **Engine unavailable**: use "Restart engine" and check `%LOCALAPPDATA%\Synavelo\frontend.log` and `engine.log`.
- **FFmpeg not found**: reinstall; a valid installation includes `ffmpeg\ffmpeg.exe` and `ffprobe.exe`.
- **Audio asks for OpenAI**: add the key in Settings.
- **"Order with AI" asks for a key**: configure Google Gemini or Groq in Settings, AI services.
- **Changing a provider key**: keys cannot be edited; delete and add again.
- **GPU encoder does not start**: `libx264` is used automatically; CPU only can also be selected.
- **Default font missing or corrupt**: there is no fallback; reinstall, or select a custom font.
- **Job interrupted by a crash**: it is shown as failed; use Retry.
- **Output already exists**: `__2`, `__3` and so on are created; nothing is overwritten.
- **Automated output location**: `<output folder>\<input folder name>\`.
- **Release**: each build is kept under `packaging\releases\<version>\<timestamp>`; the latest installer is copied to `packaging\installer-output`.
- **Upgrade from "TextAudioVideo"**: on first start the data folder is moved to `LocalAppData\Synavelo`. New
  installations write to `Videos\Synavelo`; a custom output folder is not changed.
- **Language**: Settings, Appearance, Language. "System" uses Spanish when Windows is set to Spanish, otherwise English.
