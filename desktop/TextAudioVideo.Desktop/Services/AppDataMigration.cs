using System.IO;

namespace TextAudioVideo.Desktop.Services;

/// <summary>
/// One-time, idempotent rename of the app's LocalAppData folder from the legacy
/// "TextAudioVideo" name to "Synavelo". Must run before anything (ThemeService,
/// LocalizationService, FrontendLog, or the Engine subprocess it launches moments later) touches
/// either folder. DPAPI-protected secrets are scoped to the Windows user account, not to a file
/// path, so relocating credentials.dpapi does not affect decryptability.
/// </summary>
public static class AppDataMigration
{
    public static void MigrateIfNeeded()
    {
        try
        {
            var localAppData = Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData);
            var oldRoot = Path.Combine(localAppData, "TextAudioVideo");
            var newRoot = Path.Combine(localAppData, "Synavelo");
            if (!Directory.Exists(newRoot) && Directory.Exists(oldRoot))
                Directory.Move(oldRoot, newRoot);
        }
        catch
        {
            // Best-effort: if migration fails (e.g. a locked file), leave the legacy folder in
            // place untouched and let the app/Engine start fresh under the new path rather than
            // risking a partially-moved, corrupted state. Never blocks startup.
        }
    }
}
