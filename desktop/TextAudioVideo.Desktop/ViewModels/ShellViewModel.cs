using System.Collections.ObjectModel;
using System.Text.Json;
using System.Windows;
using System.Windows.Media;
using TextAudioVideo.Desktop.IPC;
using TextAudioVideo.Desktop.Services;

namespace TextAudioVideo.Desktop.ViewModels;

/// <summary>Semantic severity of the engine <see cref="ShellViewModel.Status"/> text.</summary>
public enum StatusSeverity { Connecting, Ready, Error }

public sealed class ShellViewModel : ViewModelBase, IAsyncDisposable
{
    private readonly IBackendClient backend;
    private readonly Action<Action> dispatch;
    private readonly Dictionary<string, JobRowViewModel> index = [];
    private string statusKey = "Status.Connecting";
    private string? rawStatus;
    private StatusSeverity severity = StatusSeverity.Connecting;
    private JobRowViewModel? selectedJob;
    private bool acceptingJobs = true;
    public bool CanAddJobs => IsReady && acceptingJobs;
    public string Summary => string.Format(LocalizationService.Text("Summary.Format"), Jobs.Count,
        Jobs.Count(j => j.Status == "completed"), Jobs.Count(j => j.Status == "failed"), Jobs.Count(j => j.Status == "cancelled"));
    public ObservableCollection<JobRowViewModel> Jobs { get; } = [];
    public Visibility EmptyQueueMessageVisibility => Jobs.Count == 0 ? Visibility.Visible : Visibility.Collapsed;
    public ObservableCollection<string> Activity { get; } = [];
    public string Status => rawStatus ?? LocalizationService.Text(statusKey);
    public StatusSeverity Severity
    {
        get => severity;
        private set { severity = value; OnPropertyChanged(); OnPropertyChanged(nameof(StatusBrush)); OnPropertyChanged(nameof(StatusIcon)); }
    }
    // Status is always shown on the sidebar, which stays dark in both app themes, so these
    // look up sidebar-safe tokens (see Brush.SidebarStatus.* / Brush.SidebarTextMuted).
    public Brush StatusBrush => (Application.Current?.TryFindResource(severity switch
    {
        StatusSeverity.Ready => "Brush.SidebarStatus.Ready",
        StatusSeverity.Error => "Brush.SidebarStatus.Error",
        _ => "Brush.SidebarTextMuted",
    }) as Brush) ?? Brushes.Gray;
    public Geometry? StatusIcon => Application.Current?.TryFindResource(severity switch
    {
        StatusSeverity.Ready => "Icon.Diamond",
        StatusSeverity.Error => "Icon.BoldX",
        _ => "Icon.Dot",
    }) as Geometry;
    public bool IsReady => backend.IsReady;
    public JobRowViewModel? SelectedJob { get => selectedJob; set { selectedJob = value; OnPropertyChanged(); Refresh(); } }
    public AsyncCommand StartCommand { get; }
    public AsyncCommand CancelCommand { get; }
    public AsyncCommand RetryCommand { get; }
    public AsyncCommand RestartCommand { get; }
    public AsyncCommand FinishCommand { get; }

    public ShellViewModel(IBackendClient backend, Action<Action> dispatch)
    {
        this.backend = backend; this.dispatch = dispatch;
        backend.MessageReceived += OnMessage;
        backend.BackendExited += OnExit;
        Services.ThemeService.Instance.Changed += OnThemeChanged;
        Services.LocalizationService.Instance.Changed += OnLanguageChanged;
        StartCommand = new(() => Request("start_queue"), () => IsReady && Jobs.Any(j => j.Status == "pending"), ShowError);
        CancelCommand = new(() => Request("cancel_job", SelectedJob?.JobId), () => IsReady && SelectedJob?.Status is "pending" or "running", ShowError);
        RetryCommand = new(() => Request("retry_job", SelectedJob?.JobId), () => IsReady && SelectedJob?.Status is "failed" or "cancelled", ShowError);
        RestartCommand = new(RestartAsync, onError: ShowError);
        FinishCommand = new(() => Request("finish_queue"), () => CanAddJobs, ShowError);
    }

    public async Task InitializeAsync()
    {
        try { await backend.StartAsync(CancellationToken.None); await ResyncAsync(); }
        catch (Exception error) { ShowError(error); }
    }

    public async Task AddFoldersAsync(IEnumerable<string> folders, TextProcessingMode textMode)
    {
        foreach (var folder in folders)
            await backend.RequestAsync("create_job", payload: new { folder, text_mode = textMode.ToWireValue() });
    }

    public async Task SubmitManualAsync(object request)
    {
        var added = await backend.RequestAsync("create_manual_job", payload: request);
        await backend.RequestAsync("start_job", added.JobId);
    }

    public async Task<JsonElement> GetSettingsAsync() => (await backend.RequestAsync("get_settings")).Payload.Clone();
    public async Task SaveSettingsAsync(object settings) => await backend.RequestAsync("set_settings", payload: settings);

    /// <summary>Sets Status from a semantic key (e.g. "Status.Ready"), localized at read-time.</summary>
    private void SetStatus(string key, StatusSeverity level) { statusKey = key; rawStatus = null; Severity = level; OnPropertyChanged(nameof(Status)); }
    /// <summary>Sets Status from already-formatted free text (engine/exception messages), shown
    /// verbatim and never localized -- these originate outside the WPF layer.</summary>
    private void SetRawStatus(string text, StatusSeverity level) { rawStatus = text; Severity = level; OnPropertyChanged(nameof(Status)); }
    private async Task Request(string kind, string? id = null) => await backend.RequestAsync(kind, id);
    private async Task ResyncAsync()
    {
        await backend.RequestAsync("get_state_snapshot");
        SetStatus("Status.Ready", StatusSeverity.Ready);
        Refresh();
    }
    private async Task RestartAsync()
    {
        SetStatus("Status.Restarting", StatusSeverity.Connecting);
        await backend.RestartAsync(CancellationToken.None);
        await ResyncAsync();
    }

    private void OnExit(object? sender, string message) => dispatch(() => { SetRawStatus(message, StatusSeverity.Error); Refresh(); });
    private void OnThemeChanged(object? sender, EventArgs e) => dispatch(() =>
    {
        foreach (var job in Jobs) job.RefreshTheme();
        OnPropertyChanged(nameof(StatusBrush));
        OnPropertyChanged(nameof(StatusIcon));
    });
    private void OnLanguageChanged(object? sender, EventArgs e) => dispatch(() =>
    {
        foreach (var job in Jobs) job.RefreshLanguage();
        OnPropertyChanged(nameof(Status));
        OnPropertyChanged(nameof(Summary));
    });
    private void ShowError(Exception error) { SetRawStatus(error.Message, StatusSeverity.Error); Record(LogRedaction.Redact(error.Message)); Refresh(); }

    private void Record(string text)
    {
        Activity.Add($"{DateTime.Now:HH:mm:ss} {text}");
        while (Activity.Count > 200) Activity.RemoveAt(0);
    }

    private void Refresh()
    {
        OnPropertyChanged(nameof(IsReady));
        OnPropertyChanged(nameof(CanAddJobs));
        OnPropertyChanged(nameof(Summary));
        OnPropertyChanged(nameof(EmptyQueueMessageVisibility));
        StartCommand.Refresh(); CancelCommand.Refresh(); RetryCommand.Refresh(); RestartCommand.Refresh();
        FinishCommand.Refresh();
    }

    private JobRowViewModel Upsert(string id, JsonElement payload)
    {
        if (!index.TryGetValue(id, out var row))
        {
            row = new JobRowViewModel { JobId = id,
                Folder = payload.TryGetProperty("folder", out var folder) ? folder.GetString() ?? "" : "" };
            index[id] = row; Jobs.Add(row);
        }
        if (payload.TryGetProperty("status", out var state)) row.Status = state.GetString() ?? "pending";
        if (payload.TryGetProperty("progress", out var value)) row.Progress = (int)value.GetDouble();
        if (payload.TryGetProperty("stage", out var stage) && stage.ValueKind == JsonValueKind.String) row.Stage = stage.GetString() ?? "";
        if (payload.TryGetProperty("error", out var error) && error.ValueKind == JsonValueKind.String) row.Detail = error.GetString() ?? "";
        if (payload.TryGetProperty("outputs", out var outputs) && outputs.ValueKind == JsonValueKind.Array)
            row.Output = string.Join(Environment.NewLine, outputs.EnumerateArray().Select(v => v.GetString()));
        return row;
    }

    private void OnMessage(object? sender, Envelope message) => dispatch(() =>
    {
        try
        {
            if (message.Payload.TryGetProperty("accepting_jobs", out var accepting)) acceptingJobs = accepting.GetBoolean();
            if (message.MessageType == "state_snapshot")
            {
                var ids = new HashSet<string>();
                if (message.Payload.TryGetProperty("jobs", out var jobs))
                    foreach (var item in jobs.EnumerateArray())
                    {
                        if (!item.TryGetProperty("job_id", out var jobId) || jobId.GetString() is not { } id) continue;
                        ids.Add(id); Upsert(id, item);
                    }
                foreach (var id in index.Keys.Where(id => !ids.Contains(id)).ToArray())
                { Jobs.Remove(index[id]); index.Remove(id); }
            }
            else if (message.MessageType == "backend_error")
            {
                var detail = message.Payload.TryGetProperty("detail", out var detailValue)
                    ? detailValue.GetString() ?? LocalizationService.Text("Status.ErrorFallback")
                    : LocalizationService.Text("Status.ErrorFallback");
                var code = message.Payload.TryGetProperty("code", out var codeValue) ? codeValue.GetString() : null;
                var errorParams = message.Payload.TryGetProperty("params", out var paramsValue) ? paramsValue : (JsonElement?)null;
                SetRawStatus(EngineErrorCatalog.Resolve(code, detail, errorParams), StatusSeverity.Error);
            }
            else if (message.JobId is { } id && message.MessageType != "ack")
            {
                var row = Upsert(id, message.Payload);
                switch (message.MessageType)
                {
                    case "job_added": row.Status = "pending"; break;
                    case "job_started": row.Status = "running"; break;
                    case "job_cancelling": row.Status = "cancelling"; break;
                    case "job_completed": row.Status = "completed"; row.Progress = 100; break;
                    case "job_failed": row.Status = "failed";
                        if (message.Payload.TryGetProperty("detail", out var error))
                        {
                            var jobCode = message.Payload.TryGetProperty("code", out var jobCodeValue) ? jobCodeValue.GetString() : null;
                            var jobParams = message.Payload.TryGetProperty("params", out var jobParamsValue) ? jobParamsValue : (JsonElement?)null;
                            row.Detail = EngineErrorCatalog.Resolve(jobCode, error.GetString() ?? "", jobParams);
                        }
                        else row.Detail = "";
                        break;
                    case "job_cancelled": row.Status = "cancelled"; break;
                }
                if (message.MessageType != "progress") Record($"{message.MessageType}: {System.IO.Path.GetFileName(row.Folder.TrimEnd('\\', '/'))} {LogRedaction.Redact(row.Detail)}");
            }
        }
        catch (Exception error)
        {
            FrontendLog.Write($"Ignoring malformed engine message ({message.MessageType}): {error.Message}");
        }
        Refresh();
    });

    public async ValueTask DisposeAsync()
    {
        backend.MessageReceived -= OnMessage;
        backend.BackendExited -= OnExit;
        Services.ThemeService.Instance.Changed -= OnThemeChanged;
        Services.LocalizationService.Instance.Changed -= OnLanguageChanged;
        await backend.DisposeAsync();
    }
}
