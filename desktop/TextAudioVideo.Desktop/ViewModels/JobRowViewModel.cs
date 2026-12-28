using System.Windows;
using System.Windows.Media;
using TextAudioVideo.Desktop.Services;

namespace TextAudioVideo.Desktop.ViewModels;

public sealed class JobRowViewModel : ViewModelBase
{
    private static readonly Dictionary<string, string> LabelKeys = new()
    {
        ["pending"] = "Status.Pending", ["running"] = "Status.Running", ["cancelling"] = "Status.Cancelling",
        ["cancelled"] = "Status.Cancelled", ["completed"] = "Status.Completed", ["failed"] = "Status.Failed",
    };
    private static readonly Dictionary<string, string> BrushKeys = new()
    {
        ["pending"] = "Brush.Status.Pending", ["running"] = "Brush.Status.Running",
        ["cancelling"] = "Brush.Status.Cancelling", ["cancelled"] = "Brush.Status.Cancelled",
        ["completed"] = "Brush.Status.Completed", ["failed"] = "Brush.Status.Failed",
    };
    // Used when no Application (and therefore no theme palette) is running, e.g. unit tests.
    private static readonly Dictionary<string, Color> FallbackColors = new()
    {
        ["pending"] = Color.FromRgb(0x58, 0x67, 0x7B), ["running"] = Color.FromRgb(0x25, 0x63, 0xEB),
        ["cancelling"] = Color.FromRgb(0xB4, 0x53, 0x09), ["cancelled"] = Color.FromRgb(0x58, 0x67, 0x7B),
        ["completed"] = Color.FromRgb(0x15, 0x80, 0x3D), ["failed"] = Color.FromRgb(0xB4, 0x23, 0x18),
    };
    private string status = "pending";
    private int progress;
    private string detail = "";
    private string output = "";
    private string stage = "";
    public string JobId { get; init; } = "";
    public string Folder { get; init; } = "";
    public string Status
    {
        get => status;
        set { status = value; OnPropertyChanged(); OnPropertyChanged(nameof(StatusLabel)); OnPropertyChanged(nameof(StatusBrush)); }
    }
    public string StatusLabel => LocalizationService.Text(LabelKeys.TryGetValue(status, out var key) ? key : status);
    public Brush StatusBrush
    {
        get
        {
            var key = BrushKeys.TryGetValue(status, out var brushKey) ? brushKey : BrushKeys["pending"];
            if (Application.Current?.TryFindResource(key) is Brush brush) return brush;
            var color = FallbackColors.TryGetValue(status, out var fallback) ? fallback : FallbackColors["pending"];
            return new SolidColorBrush(color);
        }
    }

    /// <summary>Re-raises StatusBrush so the grid re-reads it after the active theme palette changes.</summary>
    public void RefreshTheme() => OnPropertyChanged(nameof(StatusBrush));
    /// <summary>Re-raises StatusLabel so the grid re-reads it after the active language changes.</summary>
    public void RefreshLanguage() => OnPropertyChanged(nameof(StatusLabel));
    public int Progress { get => progress; set { progress = value; OnPropertyChanged(); } }
    public string Detail { get => detail; set { detail = value; OnPropertyChanged(); } }
    public string Output { get => output; set { output = value; OnPropertyChanged(); } }
    public string Stage { get => stage; set { stage = value; OnPropertyChanged(); } }
}
