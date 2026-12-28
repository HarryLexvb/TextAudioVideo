using System.Text.Json;
using System.Windows;
using TextAudioVideo.Desktop.Services;
namespace TextAudioVideo.Desktop.ViewModels;

public sealed record FontOption(string Id, string DisplayName);

public sealed class SettingsViewModel : ViewModelBase
{
    public const string CustomFontOptionId = "custom";
    private readonly Func<object, Task> save;
    private readonly HashSet<string> configuredKeys;
    private string? activeAddingKey;

    public string OutputDirectory { get; set; }
    public bool CpuOnly { get; set; }
    /// <summary>Populated by the PasswordBox.PasswordChanged code-behind handler (a PasswordBox's
    /// Password cannot be data-bound), keyed by the secret's settings key name.</summary>
    public Dictionary<string, string> ChangedSecrets { get; } = [];
    public List<FontOption> AvailableFonts { get; }
    public string SelectedFontId { get; set; }
    public string CustomFontPath { get; set; }
    public bool IsCustomFontSelected => SelectedFontId == CustomFontOptionId;
    private string error = "";
    public string Error { get => error; private set { error = value; OnPropertyChanged(); } }
    public AsyncCommand SaveCommand { get; }
    public event EventHandler? Saved;

    private bool isOpenAiConfigured, isGeminiConfigured, isGroqConfigured;
    public bool IsOpenAiConfigured
    {
        get => isOpenAiConfigured;
        private set { isOpenAiConfigured = value; OnPropertyChanged(); OnPropertyChanged(nameof(OpenAiAddButtonVisibility)); OnPropertyChanged(nameof(OpenAiDeleteButtonVisibility)); }
    }
    public bool IsGeminiConfigured
    {
        get => isGeminiConfigured;
        private set { isGeminiConfigured = value; OnPropertyChanged(); OnPropertyChanged(nameof(GeminiAddButtonVisibility)); OnPropertyChanged(nameof(GeminiDeleteButtonVisibility)); }
    }
    public bool IsGroqConfigured
    {
        get => isGroqConfigured;
        private set { isGroqConfigured = value; OnPropertyChanged(); OnPropertyChanged(nameof(GroqAddButtonVisibility)); OnPropertyChanged(nameof(GroqDeleteButtonVisibility)); }
    }

    public Visibility OpenAiAddVisibility => Adding("OPENAI_API_KEY");
    public Visibility GeminiAddVisibility => Adding("GEMINI_API_KEY");
    public Visibility GroqAddVisibility => Adding("GROQ_API_KEY");
    private Visibility Adding(string key) => activeAddingKey == key ? Visibility.Visible : Visibility.Collapsed;

    // "Agregar clave" button: only when not configured and no add form is currently open for it.
    public Visibility OpenAiAddButtonVisibility => AddButton("OPENAI_API_KEY", IsOpenAiConfigured);
    public Visibility GeminiAddButtonVisibility => AddButton("GEMINI_API_KEY", IsGeminiConfigured);
    public Visibility GroqAddButtonVisibility => AddButton("GROQ_API_KEY", IsGroqConfigured);
    private Visibility AddButton(string key, bool configured) =>
        !configured && activeAddingKey != key ? Visibility.Visible : Visibility.Collapsed;

    // "Eliminar clave" button + "Configurada" status: whenever the secret is configured.
    public Visibility OpenAiDeleteButtonVisibility => ToVisibility(IsOpenAiConfigured);
    public Visibility GeminiDeleteButtonVisibility => ToVisibility(IsGeminiConfigured);
    public Visibility GroqDeleteButtonVisibility => ToVisibility(IsGroqConfigured);
    private static Visibility ToVisibility(bool value) => value ? Visibility.Visible : Visibility.Collapsed;

    public AsyncCommand BeginAddOpenAiCommand { get; }
    public AsyncCommand BeginAddGeminiCommand { get; }
    public AsyncCommand BeginAddGroqCommand { get; }
    public AsyncCommand CancelAddCommand { get; }
    public AsyncCommand SaveOpenAiCommand { get; }
    public AsyncCommand SaveGeminiCommand { get; }
    public AsyncCommand SaveGroqCommand { get; }

    public SettingsViewModel(JsonElement current, Func<object, Task> save)
    {
        this.save = save;
        OutputDirectory = current.GetProperty("output_dir").GetString() ?? "";
        CpuOnly = current.GetProperty("encoder").GetString() == "cpu";
        configuredKeys = current.GetProperty("configured_keys").EnumerateArray().Select(v => v.GetString()!).ToHashSet();
        IsOpenAiConfigured = configuredKeys.Contains("OPENAI_API_KEY");
        IsGeminiConfigured = configuredKeys.Contains("GEMINI_API_KEY");
        IsGroqConfigured = configuredKeys.Contains("GROQ_API_KEY");

        AvailableFonts = current.GetProperty("available_fonts").EnumerateArray()
            .Select(f => new FontOption(f.GetProperty("id").GetString()!, f.GetProperty("display_name").GetString()!))
            .Append(new FontOption(CustomFontOptionId, LocalizationService.Text("Settings.CustomFontOption")))
            .ToList();
        var fontMode = current.GetProperty("font_mode").GetString();
        SelectedFontId = fontMode == "custom"
            ? CustomFontOptionId
            : current.GetProperty("font_id").GetString() ?? "inter-medium";
        CustomFontPath = current.TryGetProperty("custom_font_path", out var custom) ? custom.GetString() ?? "" : "";

        BeginAddOpenAiCommand = new(() => { Error = ""; SetActiveAdding("OPENAI_API_KEY"); return Task.CompletedTask; });
        BeginAddGeminiCommand = new(() => { Error = ""; SetActiveAdding("GEMINI_API_KEY"); return Task.CompletedTask; });
        BeginAddGroqCommand = new(() => { Error = ""; SetActiveAdding("GROQ_API_KEY"); return Task.CompletedTask; });
        CancelAddCommand = new(() => { ChangedSecrets.Clear(); Error = ""; SetActiveAdding(null); return Task.CompletedTask; });

        SaveOpenAiCommand = new(() => SaveSecretAsync("OPENAI_API_KEY"), onError: ex => Error = ex.Message);
        SaveGeminiCommand = new(() => SaveSecretAsync("GEMINI_API_KEY", "GEMINI_API_KEY_2"), onError: ex => Error = ex.Message);
        SaveGroqCommand = new(() => SaveSecretAsync("GROQ_API_KEY"), onError: ex => Error = ex.Message);

        SaveCommand = new(async () =>
        {
            Error = "";
            var payload = new Dictionary<string, object?>
            {
                ["output_dir"] = OutputDirectory,
                ["encoder"] = CpuOnly ? "cpu" : "auto",
            };
            if (IsCustomFontSelected)
            {
                payload["font_mode"] = "custom";
                payload["custom_font_path"] = CustomFontPath;
            }
            else
            {
                payload["font_mode"] = "bundled";
                payload["font_id"] = SelectedFontId;
            }
            await save(payload);
            Saved?.Invoke(this, EventArgs.Empty);
        }, onError: ex => Error = ex.Message);
    }

    private void SetActiveAdding(string? key)
    {
        activeAddingKey = key;
        OnPropertyChanged(nameof(OpenAiAddVisibility));
        OnPropertyChanged(nameof(GeminiAddVisibility));
        OnPropertyChanged(nameof(GroqAddVisibility));
        OnPropertyChanged(nameof(OpenAiAddButtonVisibility));
        OnPropertyChanged(nameof(GeminiAddButtonVisibility));
        OnPropertyChanged(nameof(GroqAddButtonVisibility));
    }

    private void SetConfigured(string key, bool value)
    {
        if (value) configuredKeys.Add(key); else configuredKeys.Remove(key);
        switch (key)
        {
            case "OPENAI_API_KEY": IsOpenAiConfigured = value; break;
            case "GEMINI_API_KEY": IsGeminiConfigured = value; break;
            case "GROQ_API_KEY": IsGroqConfigured = value; break;
        }
    }

    private async Task SaveSecretAsync(string primaryKey, string? secondaryKey = null)
    {
        Error = "";
        var value = ChangedSecrets.TryGetValue(primaryKey, out var raw) ? raw.Trim() : "";
        if (value.Length == 0) throw new InvalidOperationException(LocalizationService.Text("Validation.EnterKeyBeforeSaving"));
        if (value.Length > 4096) throw new InvalidOperationException(LocalizationService.Text("Validation.KeyTooLong"));
        var secrets = new Dictionary<string, string> { [primaryKey] = value };
        if (secondaryKey is not null && ChangedSecrets.TryGetValue(secondaryKey, out var rawSecondary)
            && !string.IsNullOrWhiteSpace(rawSecondary))
        {
            var secondaryValue = rawSecondary.Trim();
            if (secondaryValue.Length > 4096) throw new InvalidOperationException(LocalizationService.Text("Validation.SecondaryKeyTooLong"));
            secrets[secondaryKey] = secondaryValue;
        }
        await save(new { secrets });
        ChangedSecrets.Remove(primaryKey);
        if (secondaryKey is not null) ChangedSecrets.Remove(secondaryKey);
        SetConfigured(primaryKey, true);
        SetActiveAdding(null);
    }

    /// <summary>Immediate delete with no recoverable trace: send delete_secrets right away
    /// (caller is responsible for confirming with the user first).</summary>
    public async Task DeleteSecretAsync(string primaryKey, string? secondaryKey = null)
    {
        var keys = secondaryKey is null ? new[] { primaryKey } : new[] { primaryKey, secondaryKey };
        await save(new { delete_secrets = keys });
        SetConfigured(primaryKey, false);
    }
}
