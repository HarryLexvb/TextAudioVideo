namespace TextAudioVideo.Desktop.ViewModels;

public sealed class ManualModeViewModel : ViewModelBase
{
    public string Image { get; set; } = "";
    public string TextPath { get; set; } = "";
    public string TextContent { get; set; } = "";
    public string Audio { get; set; } = "";
    public string Font { get; set; } = "";
    public string OutputName { get; set; } = "output.mp4";
    public bool Preview { get; set; }
    private bool isOriginalMode = true;
    public bool IsOriginalMode { get => isOriginalMode; set { if (value) { isOriginalMode = true; isParagraphMode = false; isAiMode = false; RaiseTextModeChanged(); } } }
    private bool isParagraphMode;
    public bool IsParagraphMode { get => isParagraphMode; set { if (value) { isParagraphMode = true; isOriginalMode = false; isAiMode = false; RaiseTextModeChanged(); } } }
    private bool isAiMode;
    public bool IsAiMode { get => isAiMode; set { if (value) { isAiMode = true; isOriginalMode = false; isParagraphMode = false; RaiseTextModeChanged(); } } }
    private void RaiseTextModeChanged()
    {
        OnPropertyChanged(nameof(IsOriginalMode)); OnPropertyChanged(nameof(IsParagraphMode)); OnPropertyChanged(nameof(IsAiMode));
    }
    public TextProcessingMode TextMode => isAiMode ? TextProcessingMode.Ai : isParagraphMode ? TextProcessingMode.ParagraphBreaks : TextProcessingMode.Original;
    private string error = "";
    public string Error { get => error; private set { error = value; OnPropertyChanged(); } }
    public AsyncCommand SubmitCommand { get; }
    public event EventHandler? Submitted;

    public ManualModeViewModel(Func<object, Task> submit)
    {
        SubmitCommand = new(async () =>
        {
            Error = "";
            await submit(new { image = Image, text = TextPath, text_content = TextContent,
                audio = string.IsNullOrWhiteSpace(Audio) ? null : Audio,
                font = string.IsNullOrWhiteSpace(Font) ? null : Font,
                output_name = OutputName, preview = Preview, text_mode = TextMode.ToWireValue() });
            Submitted?.Invoke(this, EventArgs.Empty);
        }, onError: ex => Error = ex.Message);
    }
}
