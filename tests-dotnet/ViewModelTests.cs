using System.IO;
using System.Text.Json;
using TextAudioVideo.Desktop.IPC;
using TextAudioVideo.Desktop.Services;
using TextAudioVideo.Desktop.ViewModels;
using Xunit;

namespace TextAudioVideo.Desktop.Tests;

public sealed class FakeBackend : IBackendClient
{
    public bool IsReady { get; private set; }
    public List<(string Type, string? Id)> Commands { get; } = [];
    public List<(string Type, object? Payload)> Requests { get; } = [];
    /// <summary>Optional hook so a test can make one specific command type fail, to exercise
    /// ShellViewModel's real error-handling path (ShowError) without touching production code.</summary>
    public Func<string, Exception?>? Failing;
    public event EventHandler<Envelope>? MessageReceived;
    public event EventHandler<string>? BackendExited;
    public void Emit(string type, object payload, string? id = null) => MessageReceived?.Invoke(this,
        new(1, type, null, id, null, JsonSerializer.SerializeToElement(payload)));
    public void Crash() { IsReady = false; BackendExited?.Invoke(this, "Test crash"); }
    public Task StartAsync(CancellationToken token) { IsReady = true; return Task.CompletedTask; }
    public Task RestartAsync(CancellationToken token) => StartAsync(token);
    public Task<Envelope> RequestAsync(string type, string? jobId = null, object? payload = null, CancellationToken cancellationToken = default)
    {
        Commands.Add((type, jobId));
        Requests.Add((type, payload));
        if (Failing?.Invoke(type) is { } failure) throw failure;
        return Task.FromResult(new Envelope(1, "ack", "r", jobId ?? "added", null, JsonSerializer.SerializeToElement(new { })));
    }
    public ValueTask DisposeAsync() { IsReady = false; return ValueTask.CompletedTask; }
}

public sealed class ViewModelTests
{
    [Fact]
    public async Task Snapshot_progress_and_terminal_events_update_existing_rows()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        backend.Emit("state_snapshot", new { jobs = new[] { new { job_id = "a", folder = "A", status = "running", progress = 10 } } });
        var original = Assert.Single(vm.Jobs);
        vm.SelectedJob = original;
        Assert.True(vm.CancelCommand.CanExecute(null));
        backend.Emit("progress", new { progress = 50 }, "a");
        Assert.Same(original, Assert.Single(vm.Jobs));
        Assert.Equal(50, original.Progress);
        await vm.CancelCommand.ExecuteAsync();
        Assert.Contains(("cancel_job", "a"), backend.Commands);
        backend.Emit("job_cancelled", new { }, "a");
        Assert.False(vm.CancelCommand.CanExecute(null));
        Assert.True(vm.RetryCommand.CanExecute(null));
        await vm.RetryCommand.ExecuteAsync();
        Assert.Contains(("retry_job", "a"), backend.Commands);
    }

    [Fact]
    public async Task Empty_queue_message_toggles_with_job_count()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        Assert.Equal(System.Windows.Visibility.Visible, vm.EmptyQueueMessageVisibility);
        backend.Emit("job_added", new { folder = "A" }, "a");
        Assert.Equal(System.Windows.Visibility.Collapsed, vm.EmptyQueueMessageVisibility);
    }

    [Fact]
    public async Task Job_status_gets_a_localizable_label_and_a_distinct_color_per_state()
    {
        // No WPF Application runs in this host, so LocalizationService.Text falls back to
        // returning the semantic key itself (mirrors StatusBrush's FallbackColors below) --
        // the real running app resolves these through Strings/Strings.es.xaml or .en.xaml.
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        backend.Emit("job_added", new { folder = "A" }, "a");
        var row = Assert.Single(vm.Jobs);
        Assert.Equal("Status.Pending", row.StatusLabel);
        backend.Emit("job_started", new { }, "a");
        Assert.Equal("Status.Running", row.StatusLabel);
        var runningColor = ((System.Windows.Media.SolidColorBrush)row.StatusBrush).Color;
        backend.Emit("job_failed", new { detail = "x" }, "a");
        Assert.Equal("Status.Failed", row.StatusLabel);
        var failedColor = ((System.Windows.Media.SolidColorBrush)row.StatusBrush).Color;
        Assert.NotEqual(runningColor, failedColor);
    }

    [Fact]
    public async Task Crash_disables_commands_and_restart_requests_snapshot()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        backend.Emit("job_added", new { folder = "A" }, "a");
        Assert.True(vm.StartCommand.CanExecute(null));
        backend.Crash();
        Assert.False(vm.StartCommand.CanExecute(null));
        Assert.Contains("crash", vm.Status);
        await vm.RestartCommand.ExecuteAsync();
        Assert.True(vm.IsReady);
        Assert.Equal(2, backend.Commands.Count(c => c.Type == "get_state_snapshot"));
    }

    [Fact]
    public async Task Thousand_rows_are_not_recreated_on_progress()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        backend.Emit("state_snapshot", new { jobs = Enumerable.Range(0, 1000).Select(i => new { job_id = i.ToString(), folder = "folder", status = "pending", progress = 0 }) });
        var rows = vm.Jobs.ToArray();
        for (var i = 0; i < 300; i++) backend.Emit("progress", new { progress = i % 100 }, "0");
        Assert.Equal(1000, vm.Jobs.Count);
        Assert.True(rows.Zip(vm.Jobs).All(pair => ReferenceEquals(pair.First, pair.Second)));
    }

    [Fact]
    public async Task Manual_request_preserves_optional_audio_text_preview_and_font()
    {
        JsonElement sent = default;
        var vm = new ManualModeViewModel(value => { sent = JsonSerializer.SerializeToElement(value); return Task.CompletedTask; })
        { Image = "image.png", TextContent = "Texto", Preview = true, Font = "font.ttf", OutputName = "movie.mp4" };
        await vm.SubmitCommand.ExecuteAsync();
        Assert.Equal("Texto", sent.GetProperty("text_content").GetString());
        Assert.Equal(JsonValueKind.Null, sent.GetProperty("audio").ValueKind);
        Assert.True(sent.GetProperty("preview").GetBoolean());
        Assert.Equal("font.ttf", sent.GetProperty("font").GetString());
    }

    [Fact]
    public async Task Settings_save_never_bundles_secrets_they_are_saved_per_provider_immediately()
    {
        JsonElement sent = default;
        var vm = new SettingsViewModel(JsonSerializer.SerializeToElement(new
        {
            output_dir = "out", encoder = "auto", configured_keys = new[] { "OPENAI_API_KEY" },
            font_mode = "bundled", font_id = "inter-medium", custom_font_path = (string?)null,
            available_fonts = new[]
            {
                new { id = "inter-medium", display_name = "Inter", bundled = true, available = true },
                new { id = "other-font", display_name = "Other", bundled = true, available = true },
            },
        }), value => { sent = JsonSerializer.SerializeToElement(value); return Task.CompletedTask; });
        vm.CpuOnly = true;
        await vm.SaveCommand.ExecuteAsync();
        Assert.Equal("cpu", sent.GetProperty("encoder").GetString());
        Assert.False(sent.TryGetProperty("secrets", out _)); // secrets never travel with the general settings save
        Assert.Equal("bundled", sent.GetProperty("font_mode").GetString());
        Assert.Equal("inter-medium", sent.GetProperty("font_id").GetString());
        Assert.False(sent.TryGetProperty("custom_font_path", out _));
    }

    [Fact]
    public async Task Settings_add_secret_sends_only_that_provider_key_immediately()
    {
        JsonElement sent = default;
        var vm = new SettingsViewModel(JsonSerializer.SerializeToElement(new
        {
            output_dir = "out", encoder = "auto", configured_keys = Array.Empty<string>(),
            font_mode = "bundled", font_id = "inter-medium", custom_font_path = (string?)null,
            available_fonts = new[]
            {
                new { id = "inter-medium", display_name = "Inter", bundled = true, available = true },
            },
        }), value => { sent = JsonSerializer.SerializeToElement(value); return Task.CompletedTask; });
        await vm.BeginAddOpenAiCommand.ExecuteAsync();
        vm.ChangedSecrets["OPENAI_API_KEY"] = "fixture-only-not-a-real-api-key";
        await vm.SaveOpenAiCommand.ExecuteAsync();
        var secrets = sent.GetProperty("secrets");
        Assert.Equal("fixture-only-not-a-real-api-key", secrets.GetProperty("OPENAI_API_KEY").GetString());
        Assert.Single(secrets.EnumerateObject());
        Assert.True(vm.IsOpenAiConfigured);
        Assert.Empty(vm.ChangedSecrets);
    }

    [Fact]
    public async Task Settings_delete_secret_sends_delete_secrets_and_clears_configured_flag()
    {
        JsonElement sent = default;
        var vm = new SettingsViewModel(JsonSerializer.SerializeToElement(new
        {
            output_dir = "out", encoder = "auto", configured_keys = new[] { "GROQ_API_KEY" },
            font_mode = "bundled", font_id = "inter-medium", custom_font_path = (string?)null,
            available_fonts = new[]
            {
                new { id = "inter-medium", display_name = "Inter", bundled = true, available = true },
            },
        }), value => { sent = JsonSerializer.SerializeToElement(value); return Task.CompletedTask; });
        Assert.True(vm.IsGroqConfigured);
        await vm.DeleteSecretAsync("GROQ_API_KEY");
        Assert.Equal("GROQ_API_KEY", sent.GetProperty("delete_secrets")[0].GetString());
        Assert.False(vm.IsGroqConfigured);
    }

    [Fact]
    public async Task Settings_default_font_selection_is_inter()
    {
        var vm = new SettingsViewModel(JsonSerializer.SerializeToElement(new
        {
            output_dir = "out", encoder = "auto", configured_keys = Array.Empty<string>(),
            font_mode = "bundled", font_id = "inter-medium", custom_font_path = (string?)null,
            available_fonts = new[]
            {
                new { id = "inter-medium", display_name = "Inter", bundled = true, available = true },
                new { id = "other-font", display_name = "Other", bundled = true, available = true },
            },
        }), _ => Task.CompletedTask);
        Assert.Equal("inter-medium", vm.SelectedFontId);
        Assert.False(vm.IsCustomFontSelected);
        Assert.Contains(vm.AvailableFonts, f => f.Id == "inter-medium");
        Assert.Contains(vm.AvailableFonts, f => f.Id == SettingsViewModel.CustomFontOptionId);
    }

    [Fact]
    public async Task Settings_custom_font_selection_sends_custom_mode_and_path()
    {
        JsonElement sent = default;
        var vm = new SettingsViewModel(JsonSerializer.SerializeToElement(new
        {
            output_dir = "out", encoder = "auto", configured_keys = Array.Empty<string>(),
            font_mode = "bundled", font_id = "inter-medium", custom_font_path = (string?)null,
            available_fonts = new[]
            {
                new { id = "inter-medium", display_name = "Inter", bundled = true, available = true },
            },
        }), value => { sent = JsonSerializer.SerializeToElement(value); return Task.CompletedTask; });
        vm.SelectedFontId = SettingsViewModel.CustomFontOptionId;
        vm.CustomFontPath = @"C:\fonts\custom.otf";
        await vm.SaveCommand.ExecuteAsync();
        Assert.Equal("custom", sent.GetProperty("font_mode").GetString());
        Assert.Equal(@"C:\fonts\custom.otf", sent.GetProperty("custom_font_path").GetString());
        Assert.False(sent.TryGetProperty("font_id", out _));
    }

    [Fact]
    public async Task Failed_async_command_exposes_error_and_can_run_again()
    {
        var count = 0;
        var vm = new ManualModeViewModel(_ => { count++; throw new InvalidOperationException("Fixture error"); });
        await vm.SubmitCommand.ExecuteAsync();
        Assert.Equal("Fixture error", vm.Error);
        Assert.True(vm.SubmitCommand.CanExecute(null));
        await vm.SubmitCommand.ExecuteAsync();
        Assert.Equal(2, count);
    }

    /// <summary>UI language is purely presentational: it must never reach the Engine over IPC,
    /// and it must never influence which fields a payload carries (in particular it must stay
    /// completely independent from text_mode/gemini_order's fallback order).</summary>
    [Fact]
    public async Task Language_preference_never_travels_over_ipc()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        await vm.AddFoldersAsync(new[] { "folder" }, TextProcessingMode.Ai);
        var manual = new ManualModeViewModel(value => vm.SubmitManualAsync(value));
        manual.Image = "image.png"; manual.TextContent = "Texto";
        await manual.SubmitCommand.ExecuteAsync();
        await vm.SaveSettingsAsync(new { output_dir = "out", encoder = "auto" });
        foreach (var (_, payload) in backend.Requests)
        {
            if (payload is null) continue;
            var json = JsonSerializer.Serialize(payload);
            Assert.DoesNotContain("language", json, StringComparison.OrdinalIgnoreCase);
        }
    }

    [Fact]
    public void Theme_and_language_preferences_share_the_file_without_clobbering_each_other()
    {
        var path = UiPreferencesFile.Path;
        var original = File.Exists(path) ? File.ReadAllText(path) : null;
        try
        {
            File.Delete(path);
            UiPreferencesFile.Write("theme", "Dark");
            UiPreferencesFile.Write("language", "Spanish");
            Assert.Equal("Dark", UiPreferencesFile.Read("theme"));
            Assert.Equal("Spanish", UiPreferencesFile.Read("language"));
            UiPreferencesFile.Write("theme", "Light");
            Assert.Equal("Light", UiPreferencesFile.Read("theme"));
            Assert.Equal("Spanish", UiPreferencesFile.Read("language")); // not clobbered by the theme write
        }
        finally
        {
            if (original is not null) File.WriteAllText(path, original); else File.Delete(path);
        }
    }

    [Fact]
    public async Task Job_failed_with_a_known_code_shows_the_localized_key_not_the_raw_detail()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        backend.Emit("job_added", new { folder = "A" }, "a");
        backend.Emit("job_failed", new { detail = "Configure OpenAI for audio synchronization",
            code = "OPENAI_CREDENTIAL_REQUIRED_FOR_AUDIO", @params = new { } }, "a");
        var row = Assert.Single(vm.Jobs);
        // No live Application in this host: EngineErrorCatalog/LocalizationService fall back to
        // returning the resource KEY itself for a recognized code -- proving the code, not the
        // raw engine-language detail, drove what is shown (the real app resolves the key to text).
        Assert.Equal("Error.OpenAiCredentialRequiredForAudio", row.Detail);
    }

    [Fact]
    public async Task Job_failed_with_an_unrecognized_code_falls_back_to_raw_detail()
    {
        var backend = new FakeBackend();
        await using var vm = new ShellViewModel(backend, action => action());
        await vm.InitializeAsync();
        backend.Emit("job_added", new { folder = "A" }, "a");
        backend.Emit("job_failed", new { detail = "some engine-language text", code = (string?)null }, "a");
        var row = Assert.Single(vm.Jobs);
        Assert.Equal("some engine-language text", row.Detail);
    }

    [Fact]
    public void UiPreferencesFile_stays_backward_compatible_with_a_theme_only_legacy_file()
    {
        var path = UiPreferencesFile.Path;
        var original = File.Exists(path) ? File.ReadAllText(path) : null;
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(path)!);
            File.WriteAllText(path, "{\"theme\":\"dark\"}");
            Assert.Equal("dark", UiPreferencesFile.Read("theme"));
            Assert.Null(UiPreferencesFile.Read("language")); // absent -> LocalizationService defaults to System
        }
        finally
        {
            if (original is not null) File.WriteAllText(path, original); else File.Delete(path);
        }
    }
}
