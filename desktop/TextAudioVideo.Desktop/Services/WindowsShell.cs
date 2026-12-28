using System.Diagnostics;
using System.IO;

namespace TextAudioVideo.Desktop.Services;

public static class WindowsShell
{
    public static Task OpenDirectoryAsync(string directory) => Task.Run(() =>
    {
        var path = Path.GetFullPath(directory);
        Directory.CreateDirectory(path);
        var start = new ProcessStartInfo(Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.Windows), "explorer.exe"))
        { UseShellExecute = false };
        start.ArgumentList.Add(path);
        Process.Start(start)?.Dispose();
    });
}
