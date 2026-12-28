using System.Diagnostics;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using System.Windows.Media.Imaging;
using System.Windows.Threading;
using TextAudioVideo.Desktop.Services;
using TextAudioVideo.Desktop.ViewModels;
using TextAudioVideo.Desktop.Views;
using Xunit;

namespace TextAudioVideo.Desktop.Tests;

/// <summary>
/// Test-only visual QA harness. Drives a REAL MainWindow (via the internal test constructor
/// added to MainWindow) through a FakeBackend, so job/status/error states reach the UI through
/// the exact same ShellViewModel.OnMessage code path a real engine would use — nothing here
/// sets Status/JobRowViewModel.Status directly from XAML or bypasses production logic.
/// Captures are plain WPF RenderTargetBitmap snapshots of the window's own client-area content
/// (no desktop/screen capture involved). Not part of the default `dotnet test` run — invoke with
/// `dotnet test --filter Category=VisualQA`.
/// </summary>
[Trait("Category", "VisualQA")]
public sealed class VisualQaHarness
{
    private static string OutputDir =>
        Environment.GetEnvironmentVariable("VISUAL_QA_OUTPUT_DIR")
        ?? Path.Combine(Path.GetTempPath(), "TextAudioVideo-VisualQA");

    [Fact]
    public void Capture_queue_states_and_theme_matrix()
    {
        Exception? failure = null;
        var thread = new Thread(() =>
        {
            try { Run(); }
            catch (Exception ex) { failure = ex; }
        });
        thread.SetApartmentState(ApartmentState.STA);
        thread.Start();
        thread.Join();
        if (failure is not null) throw failure;
    }

    private static void Run()
    {
        Directory.CreateDirectory(OutputDir);

        // ThemeService.SetTheme persists to the REAL user preference file; back it up and
        // restore it afterwards so this harness never leaves a lasting side effect.
        var prefsPath = Path.Combine(
            Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
            "Synavelo", "ui-preferences.json");
        var originalPrefs = File.Exists(prefsPath) ? File.ReadAllText(prefsPath) : null;

        try
        {
            var app = new Application();
            foreach (var name in new[] { "Theme/Typography.xaml", "Theme/Icons.xaml", "Theme/Controls.xaml" })
                app.Resources.MergedDictionaries.Add(new ResourceDictionary
                {
                    Source = new Uri($"pack://application:,,,/Synavelo;component/{name}", UriKind.Absolute)
                });
            // ThemeService itself builds a relative pack URI ("Theme/Palette.X.xaml"), which only
            // resolves correctly when Application.ResourceAssembly points at the Desktop assembly.
            // In this test host that property is already fixed to the test host's own assembly by
            // the time WPF's Application type initializes, so we still call SetTheme (for its real
            // Changed-event side effect that ShellViewModel subscribes to) but then guarantee the
            // actual palette content with an absolute URI, overriding whatever ThemeService inserted.
            try { ThemeService.Instance.SetTheme(AppTheme.Dark); } catch { /* see comment above */ }
            ApplyPaletteAbsolute(app, dark: true);

            var backend = new FakeBackend();
            var vm = new ShellViewModel(backend, action => Dispatcher.CurrentDispatcher.Invoke(action));
            var window = new MainWindow(vm) { WindowStartupLocation = WindowStartupLocation.Manual, Left = 40, Top = 40 };

            backend.StartAsync(CancellationToken.None).GetAwaiter().GetResult();
            vm.InitializeAsync().GetAwaiter().GetResult();

            window.Show();
            Pump(); Pump();

            // --- Multi-state queue, dark theme: Pending/Running/Completed/Failed/Cancelled together ---
            backend.Emit("state_snapshot", new { jobs = MultiStateJobs(), accepting_jobs = true });
            Pump(); Pump();
            vm.SelectedJob = vm.Jobs.First(j => j.JobId == "j4"); // failed job -> shows red detail line
            Pump();
            Screenshot(window, "queue_multistate_dark.png");

            // --- Real (safe, reversible) error state via a failing command, same ShowError path
            //     production uses for a real IPC failure ---
            backend.Failing = type => type == "start_queue"
                ? new InvalidOperationException("No se pudo iniciar la cola: el motor no respondió a tiempo.")
                : null;
            vm.StartCommand.ExecuteAsync().GetAwaiter().GetResult();
            Pump(); Pump();
            Screenshot(window, "queue_error_dark.png");
            backend.Failing = null;
            File.WriteAllText(Path.Combine(OutputDir, "diagnostic.txt"),
                $"window.IsEnabled: {window.IsEnabled}\n" +
                $"vm.IsReady: {vm.IsReady}\n" +
                $"vm.CanAddJobs: {vm.CanAddJobs}\n" +
                $"vm.RestartCommand.CanExecute: {vm.RestartCommand.CanExecute(null)}\n" +
                $"vm.FinishCommand.CanExecute: {vm.FinishCommand.CanExecute(null)}\n");

            // --- Same multi-state data, light theme (contrast/badge check) ---
            try { ThemeService.Instance.SetTheme(AppTheme.Light); } catch { /* see comment above */ }
            ApplyPaletteAbsolute(app, dark: false);
            foreach (var job in vm.Jobs) job.RefreshTheme();
            Pump(); Pump();
            Screenshot(window, "queue_multistate_light.png");
            try { ThemeService.Instance.SetTheme(AppTheme.Dark); } catch { /* see comment above */ }
            ApplyPaletteAbsolute(app, dark: true);
            foreach (var job in vm.Jobs) job.RefreshTheme();
            Pump();

            // --- 1000 synthetic rows: virtualization + scroll/selection/perf sanity ---
            var sw = Stopwatch.StartNew();
            backend.Emit("state_snapshot", new { jobs = ManyJobs(1000), accepting_jobs = true });
            Pump(); Pump();
            sw.Stop();
            Screenshot(window, "queue_1000rows_dark.png");

            var grid = FindDataGrid(window) ?? throw new InvalidOperationException("DataGrid not found.");
            var realizedBefore = CountRealizedRows(grid);
            grid.ScrollIntoView(vm.Jobs[500]);
            Pump(); Pump();
            Screenshot(window, "queue_1000rows_scrolled_dark.png");
            var realizedAfterScroll = CountRealizedRows(grid);
            vm.SelectedJob = vm.Jobs[500];
            Pump();
            Screenshot(window, "queue_1000rows_selected_dark.png");

            File.WriteAllText(Path.Combine(OutputDir, "1000rows_report.txt"),
                $"Total items bound: {vm.Jobs.Count}\n" +
                $"Emit+layout elapsed: {sw.ElapsedMilliseconds} ms\n" +
                $"Realized DataGridRow containers (top of list): {realizedBefore}\n" +
                $"Realized DataGridRow containers (after ScrollIntoView index 500): {realizedAfterScroll}\n" +
                $"EnableRowVirtualization: {grid.EnableRowVirtualization}\n" +
                $"VirtualizationMode: {VirtualizingPanel.GetVirtualizationMode(grid)}\n");

            window.Close();
            app.Shutdown();
        }
        finally
        {
            if (originalPrefs is null) { if (File.Exists(prefsPath)) File.Delete(prefsPath); }
            else File.WriteAllText(prefsPath, originalPrefs);
        }
    }

    private static object[] MultiStateJobs() =>
    [
        new { job_id = "j1", folder = @"C:\Videos\Campaña Verano", status = "pending", progress = 0 },
        new { job_id = "j2", folder = @"C:\Videos\Testimonios Cliente", status = "running", progress = 62, stage = "Renderizando video 2/3" },
        new { job_id = "j3", folder = @"C:\Videos\Lanzamiento Producto", status = "completed", progress = 100 },
        new { job_id = "j4", folder = @"C:\Videos\Promo Octubre", status = "failed", progress = 40, error = "No se encontró ningún archivo .txt en la carpeta." },
        new { job_id = "j5", folder = @"C:\Videos\Serie Tutorial", status = "cancelled", progress = 15 },
    ];

    private static object[] ManyJobs(int count) => Enumerable.Range(1, count).Select(i => (object)new
    {
        job_id = $"job-{i:D4}",
        folder = $@"C:\Videos\Carpeta {i:D4}",
        status = (i % 6) switch { 0 => "pending", 1 => "running", 2 => "completed", 3 => "failed", 4 => "cancelled", _ => "cancelling" },
        progress = (i * 37) % 101,
    }).ToArray();

    /// <summary>Mirrors ThemeService.Apply's insertion logic but with an absolute pack URI, since
    /// this test host's Application.ResourceAssembly cannot be pointed at the Desktop assembly.</summary>
    private static void ApplyPaletteAbsolute(Application app, bool dark)
    {
        var uri = new Uri($"pack://application:,,,/Synavelo;component/Theme/Palette.{(dark ? "Dark" : "Light")}.xaml", UriKind.Absolute);
        var dictionaries = app.Resources.MergedDictionaries;
        var existing = dictionaries.FirstOrDefault(d => d.Source is { } source && source.OriginalString.Contains("Theme/Palette"));
        var incoming = new ResourceDictionary { Source = uri };
        if (existing is not null) dictionaries[dictionaries.IndexOf(existing)] = incoming;
        else dictionaries.Insert(0, incoming);
    }

    private static void Pump()
    {
        // A couple of passes at successively lower priorities so layout/measure/arrange/render
        // (and any wrapped multi-line text re-measure) fully settle before a screenshot.
        for (var i = 0; i < 3; i++)
        {
            var frame = new DispatcherFrame();
            Dispatcher.CurrentDispatcher.BeginInvoke(DispatcherPriority.ContextIdle, new Action(() => frame.Continue = false));
            Dispatcher.PushFrame(frame);
        }
    }

    private static void Screenshot(Window window, string fileName)
    {
        window.UpdateLayout();
        var dpi = VisualTreeHelper.GetDpi(window);
        int w = Math.Max(1, (int)(window.ActualWidth * dpi.DpiScaleX));
        int h = Math.Max(1, (int)(window.ActualHeight * dpi.DpiScaleY));
        var rtb = new RenderTargetBitmap(w, h, dpi.PixelsPerInchX, dpi.PixelsPerInchY, PixelFormats.Pbgra32);
        rtb.Render(window);
        var encoder = new PngBitmapEncoder();
        encoder.Frames.Add(BitmapFrame.Create(rtb));
        using var stream = File.Create(Path.Combine(OutputDir, fileName));
        encoder.Save(stream);
    }

    private static DataGrid? FindDataGrid(DependencyObject root)
    {
        if (root is DataGrid dg) return dg;
        var count = VisualTreeHelper.GetChildrenCount(root);
        for (var i = 0; i < count; i++)
        {
            var found = FindDataGrid(VisualTreeHelper.GetChild(root, i));
            if (found is not null) return found;
        }
        return null;
    }

    private static int CountRealizedRows(DependencyObject root)
    {
        var count = 0;
        void Walk(DependencyObject d)
        {
            if (d is DataGridRow) count++;
            var n = VisualTreeHelper.GetChildrenCount(d);
            for (var i = 0; i < n; i++) Walk(VisualTreeHelper.GetChild(d, i));
        }
        Walk(root);
        return count;
    }
}
