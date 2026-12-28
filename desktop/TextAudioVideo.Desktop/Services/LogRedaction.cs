using System.Text.RegularExpressions;

namespace TextAudioVideo.Desktop.Services;

/// <summary>Removes private path fragments from log text; mirrors domain/redaction.py.</summary>
public static class LogRedaction
{
    // Paths may contain spaces and quotes, so everything up to the end of the line is dropped.
    private static readonly Regex PathTail = new(
        @"(?<![A-Za-z0-9])(?:file:/{2,}|[A-Za-z]:[\\/]|\\\\(?=[^\\\s])|/(?=[^/\s""'<>]+/))[^\r\n]*",
        RegexOptions.Compiled);

    public static string Redact(string text)
    {
        var result = PathTail.Replace(text, "<path>");
        var user = Environment.UserName;
        return user.Length < 3 ? result : Regex.Replace(result, $@"(?<!\w){Regex.Escape(user)}(?!\w)", "<user>", RegexOptions.IgnoreCase);
    }

    /// <summary>Exception types and stack frames, without exception messages.</summary>
    public static string Describe(Exception error)
    {
        var lines = new List<string>();
        for (Exception? current = error; current is not null; current = current.InnerException)
        {
            lines.Add(current.GetType().Name);
            if (current.StackTrace is { } trace) lines.Add(Redact(trace));
        }
        return string.Join(Environment.NewLine, lines);
    }
}
