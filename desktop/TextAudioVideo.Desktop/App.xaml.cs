using System.Windows;
using System.Windows.Threading;
using TextAudioVideo.Desktop.Services;

namespace TextAudioVideo.Desktop;

public partial class App : System.Windows.Application
{
    public App() => DispatcherUnhandledException += OnDispatcherUnhandledException;

    protected override void OnStartup(StartupEventArgs e)
    {
        AppDataMigration.MigrateIfNeeded();
        ThemeService.Instance.Initialize();
        LocalizationService.Instance.Initialize();
        base.OnStartup(e);
    }

    private void OnDispatcherUnhandledException(object sender, DispatcherUnhandledExceptionEventArgs e)
    {
        FrontendLog.Write($"Unhandled UI exception: {LogRedaction.Describe(e.Exception)}");
        MessageBox.Show(
            LocalizationService.Text("Dialogs.UnexpectedError"),
            "Synavelo", MessageBoxButton.OK, MessageBoxImage.Error);
        e.Handled = true;
    }
}
