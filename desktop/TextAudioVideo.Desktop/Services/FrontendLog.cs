using System.IO;

namespace TextAudioVideo.Desktop.Services;

public static class FrontendLog
{
    private static readonly object Gate = new();
    public static void Write(string message, string source = "frontend", string? requestId = null, string? jobId = null)
    {
        lock (Gate)
        {
            try
            {
                var root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "Synavelo");
                Directory.CreateDirectory(root);
                var path = Path.Combine(root, "frontend.log");
                if (File.Exists(path) && new FileInfo(path).Length > 4 * 1024 * 1024)
                    File.Move(path, path + ".1", true);
                File.AppendAllText(path, $"{DateTimeOffset.UtcNow:O} INFO process={source} job_id={jobId ?? "-"} request_id={requestId ?? "-"} {LogRedaction.Redact(message)}{Environment.NewLine}");
            }
            catch (IOException) { /* Diagnostic output must not take down the window. */ }
        }
    }
}
