using System.IO;
using System.Text.Json;
using System.Text.Json.Nodes;

namespace TextAudioVideo.Desktop.Services;

/// <summary>Single on-disk file shared by ThemeService and LocalizationService. Reads/writes
/// merge with whatever is already on disk so saving one preference never erases the other, and a
/// file written by an older build that only knows about one key still loads fine.</summary>
internal static class UiPreferencesFile
{
    public static readonly string Path = System.IO.Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
        "Synavelo", "ui-preferences.json");

    public static string? Read(string key)
    {
        try
        {
            if (!File.Exists(Path)) return null;
            using var document = JsonDocument.Parse(File.ReadAllText(Path));
            return document.RootElement.TryGetProperty(key, out var value) ? value.GetString() : null;
        }
        catch { return null; }
    }

    public static void Write(string key, string value)
    {
        try
        {
            Directory.CreateDirectory(System.IO.Path.GetDirectoryName(Path)!);
            JsonObject root = new();
            if (File.Exists(Path))
            {
                try { root = JsonNode.Parse(File.ReadAllText(Path)) as JsonObject ?? new JsonObject(); }
                catch { root = new JsonObject(); }
            }
            root[key] = value;
            File.WriteAllText(Path, root.ToJsonString());
        }
        catch { /* best-effort local preference; never block the UI on it */ }
    }
}
