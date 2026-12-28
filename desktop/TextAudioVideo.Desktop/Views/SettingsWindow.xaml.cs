using System.Text.Json;
using System.Windows;
using System.Windows.Controls;
using Microsoft.Win32;
using TextAudioVideo.Desktop.Services;
using TextAudioVideo.Desktop.ViewModels;
namespace TextAudioVideo.Desktop.Views;

public partial class SettingsWindow : Window
{
    private readonly SettingsViewModel model;
    public SettingsWindow(JsonElement current, Func<object, Task> save)
    {
        InitializeComponent();
        model = new(current, save);
        model.Saved += (_, _) => Close();
        DataContext = model;
        UpdateCustomFontVisibility();
        var activeTheme = ThemeService.Instance.Current;
        (activeTheme switch { AppTheme.Light => ThemeLight, AppTheme.Dark => ThemeDark, _ => ThemeSystem }).IsChecked = true;
        var activeLanguage = LocalizationService.Instance.Preference;
        (activeLanguage switch { AppLanguage.Spanish => LanguageSpanish, AppLanguage.English => LanguageEnglish, _ => LanguageSystem }).IsChecked = true;
    }

    private void ThemeOption_Checked(object sender, RoutedEventArgs e)
    {
        if (sender is RadioButton { Tag: string tag } && Enum.TryParse<AppTheme>(tag, out var theme))
            ThemeService.Instance.SetTheme(theme);
    }
    private void LanguageOption_Checked(object sender, RoutedEventArgs e)
    {
        if (sender is RadioButton { Tag: string tag } && Enum.TryParse<AppLanguage>(tag, out var language))
            LocalizationService.Instance.SetLanguage(language);
    }
    private void Browse_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFolderDialog { Title = LocalizationService.Text("Accessibility.OutputFolderField") };
        if (dialog.ShowDialog(this) == true)
        { OutputDirectory.Text = dialog.FolderName; OutputDirectory.GetBindingExpression(TextBox.TextProperty)?.UpdateSource(); }
    }
    private void FontCombo_SelectionChanged(object sender, SelectionChangedEventArgs e) => UpdateCustomFontVisibility();
    private void UpdateCustomFontVisibility() => CustomFontPanel.Visibility = model.IsCustomFontSelected ? Visibility.Visible : Visibility.Collapsed;
    private void BrowseFont_Click(object sender, RoutedEventArgs e)
    {
        var dialog = new OpenFileDialog
        {
            Title = LocalizationService.Text("Dialogs.SelectCustomFontTitle"),
            Filter = $"{LocalizationService.Text("FilePicker.FontsParenthetical")}|*.ttf;*.otf"
        };
        if (dialog.ShowDialog(this) == true)
        { CustomFontPathBox.Text = dialog.FileName; CustomFontPathBox.GetBindingExpression(TextBox.TextProperty)?.UpdateSource(); }
    }
    private void Secret_Changed(object sender, RoutedEventArgs e)
    {
        var field = (PasswordBox)sender;
        var key = (string)field.Tag;
        if (field.Password.Length > 0) model.ChangedSecrets[key] = field.Password;
        else model.ChangedSecrets.Remove(key);
    }

    private async void DeleteSecret_Click(object sender, RoutedEventArgs e)
    {
        // Tag format: "PRIMARY_KEY,SECONDARY_KEY_OR_EMPTY,Display Name"
        var parts = ((string)((Button)sender).Tag).Split(',');
        var (primaryKey, secondaryKey, displayName) = (parts[0], parts[1].Length > 0 ? parts[1] : null, parts[2]);
        var confirmed = MessageBox.Show(this,
            string.Format(LocalizationService.Text("Dialogs.DeleteCredentialConfirmMessage"), displayName),
            string.Format(LocalizationService.Text("Dialogs.DeleteCredentialTitle"), displayName),
            MessageBoxButton.YesNo, MessageBoxImage.Warning, MessageBoxResult.No);
        if (confirmed != MessageBoxResult.Yes) return;
        try { await model.DeleteSecretAsync(primaryKey, secondaryKey); }
        catch (Exception error) { MessageBox.Show(this, error.Message, LocalizationService.Text("Dialogs.DeleteCredentialError")); }
    }

    private void Cancel_Click(object sender, RoutedEventArgs e) => Close();
}
