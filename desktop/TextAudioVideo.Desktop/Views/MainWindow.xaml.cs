using System.ComponentModel;
using System.Windows;
using Microsoft.Win32;
using TextAudioVideo.Desktop.Services;
using TextAudioVideo.Desktop.ViewModels;
namespace TextAudioVideo.Desktop.Views;

public partial class MainWindow : Window
{
    private readonly ShellViewModel viewModel;
    private bool closing;
    private bool shutdownComplete;
    public MainWindow()
    {
        InitializeComponent();
        viewModel = new(new BackendProcessClient(AppContext.BaseDirectory), action => Dispatcher.BeginInvoke(action));
        Initialize(viewModel);
    }

    /// <summary>Test-only seam: lets the test project drive a real MainWindow with a fake
    /// backend for visual verification, without touching the production constructor above.</summary>
    internal MainWindow(ShellViewModel viewModel)
    {
        InitializeComponent();
        this.viewModel = viewModel;
        Initialize(viewModel);
    }

    private void Initialize(ShellViewModel vm)
    {
        DataContext = vm;
        Loaded += async (_, _) => await vm.InitializeAsync();
        Closing += OnClosing;
        // DataGridColumn isn't a FrameworkElement, so it never receives the notification that
        // MergedDictionaries changed: {DynamicResource} on Header resolves once at creation but
        // does not track a later language swap. Refresh it manually, on load and on every switch.
        RefreshQueueColumnHeaders();
        Loaded += (_, _) => RefreshQueueColumnHeaders();
        LocalizationService.Instance.Changed += (_, _) => Dispatcher.BeginInvoke(RefreshQueueColumnHeaders);
    }
    private void RefreshQueueColumnHeaders()
    {
        if (QueueGrid.Columns.Count < 3) return;
        QueueGrid.Columns[0].Header = LocalizationService.Text("Queue.Column.Status");
        QueueGrid.Columns[1].Header = LocalizationService.Text("Queue.Column.Source");
        QueueGrid.Columns[2].Header = LocalizationService.Text("Queue.Column.Progress");
    }
    private async void OnClosing(object? sender, CancelEventArgs e)
    {
        if (shutdownComplete) return;
        e.Cancel = true;
        if (closing) return;
        closing = true;
        IsEnabled = false;
        try { await viewModel.DisposeAsync(); }
        catch (Exception error) { MessageBox.Show(this, error.Message, LocalizationService.Text("Dialogs.CloseError")); }
        finally { shutdownComplete = true; Close(); }
    }
    private void Queue_Click(object sender, RoutedEventArgs e) => QueueGrid.Focus();
    private async void Output_Click(object sender, RoutedEventArgs e)
    {
        try { var settings = await viewModel.GetSettingsAsync(); await WindowsShell.OpenDirectoryAsync(settings.GetProperty("output_dir").GetString()!); }
        catch (Exception error) { MessageBox.Show(this, error.Message, LocalizationService.Text("Dialogs.OutputFolderError")); }
    }
    private void Manual_Click(object sender, RoutedEventArgs e) => new ManualWindow(viewModel.SubmitManualAsync) { Owner = this }.ShowDialog();
    private async void Automated_Click(object sender, RoutedEventArgs e)
    {
        var picker = new OpenFolderDialog { Title = LocalizationService.Text("Dialogs.AddFoldersToQueueTitle"), Multiselect = true };
        if (picker.ShowDialog(this) != true) return;
        var textMode = TextModeAi.IsChecked == true ? TextProcessingMode.Ai
            : TextModeParagraph.IsChecked == true ? TextProcessingMode.ParagraphBreaks
            : TextProcessingMode.Original;
        try { await viewModel.AddFoldersAsync(picker.FolderNames, textMode); }
        catch (Exception error) { MessageBox.Show(this, error.Message, LocalizationService.Text("Dialogs.AddFolderError")); }
    }
    private async void Settings_Click(object sender, RoutedEventArgs e)
    {
        try
        {
            var settings = await viewModel.GetSettingsAsync();
            new SettingsWindow(settings, viewModel.SaveSettingsAsync) { Owner = this }.ShowDialog();
        }
        catch (Exception error) { MessageBox.Show(this, error.Message, LocalizationService.Text("Dialogs.SettingsError")); }
    }
}
