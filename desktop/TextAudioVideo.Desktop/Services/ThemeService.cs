using System.Windows;
using Microsoft.Win32;

namespace TextAudioVideo.Desktop.Services;

public enum AppTheme { System, Light, Dark }

/// <summary>
/// Swaps the active colour palette (Theme/Palette.Light.xaml or Theme/Palette.Dark.xaml) in
/// Application.Resources.MergedDictionaries. This is a purely presentational, local-only
/// preference: it never touches the backend settings contract.
/// </summary>
public sealed class ThemeService
{
    public static ThemeService Instance { get; } = new();

    public AppTheme Current { get; private set; } = AppTheme.System;
    public event EventHandler? Changed;

    private ThemeService() { }

    public void Initialize()
    {
        Current = Load();
        Apply(notify: false);
    }

    public void SetTheme(AppTheme theme)
    {
        if (theme == Current) return;
        Current = theme;
        Apply(notify: true);
        Save(theme);
    }

    private void Apply(bool notify)
    {
        var dark = Current == AppTheme.Dark || (Current == AppTheme.System && SystemPrefersDark());
        var uri = new Uri(dark ? "Theme/Palette.Dark.xaml" : "Theme/Palette.Light.xaml", UriKind.Relative);
        var dictionaries = Application.Current.Resources.MergedDictionaries;
        var existing = dictionaries.FirstOrDefault(d => d.Source is { } source && source.OriginalString.Contains("Theme/Palette"));
        var incoming = new ResourceDictionary { Source = uri };
        if (existing is not null) dictionaries[dictionaries.IndexOf(existing)] = incoming;
        else dictionaries.Insert(0, incoming);
        if (notify) Changed?.Invoke(this, EventArgs.Empty);
    }

    private static bool SystemPrefersDark()
    {
        try
        {
            using var key = Registry.CurrentUser.OpenSubKey(@"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize");
            return key?.GetValue("AppsUseLightTheme") is int value && value == 0;
        }
        catch { return false; }
    }

    private static AppTheme Load()
    {
        var raw = UiPreferencesFile.Read("theme");
        return Enum.TryParse<AppTheme>(raw, ignoreCase: true, out var theme) ? theme : AppTheme.System;
    }

    private static void Save(AppTheme theme) => UiPreferencesFile.Write("theme", theme.ToString());
}
