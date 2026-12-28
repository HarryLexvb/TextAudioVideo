namespace TextAudioVideo.Desktop.ViewModels;

/// <summary>
/// Explicit text-treatment modes shared by Manual and Automated jobs. AI delegates to the
/// engine's existing ApiClient.gemini_order (Gemini with a Groq fallback) -- this enum only
/// carries the user's choice over IPC; it does not implement any AI logic itself.
/// </summary>
public enum TextProcessingMode { Original, ParagraphBreaks, Ai }

public static class TextProcessingModeExtensions
{
    public static string ToWireValue(this TextProcessingMode mode) => mode switch
    {
        TextProcessingMode.ParagraphBreaks => "paragraph_breaks",
        TextProcessingMode.Ai => "ai",
        _ => "original",
    };
}
