using System.Globalization;
using System.Windows;

namespace TextAudioVideo.Desktop.Services;

/// <summary>
/// Swaps the active UI string table (Strings/Strings.es.xaml or Strings/Strings.en.xaml) in
/// Application.Resources.MergedDictionaries, mirroring how ThemeService swaps the colour
/// palette. Purely presentational: it is never sent over IPC and never influences the Python
/// engine or the existing "Ordenar con IA" (gemini_order) algorithm in any way.
/// </summary>
public sealed class LocalizationService
{
    public static LocalizationService Instance { get; } = new();

    /// <summary>The persisted preference (System/Spanish/English).</summary>
    public AppLanguage Preference { get; private set; } = AppLanguage.System;

    /// <summary>The concrete language actually applied (System resolves to Spanish or English).</summary>
    public AppLanguage Effective { get; private set; } = AppLanguage.English;

    public event EventHandler? Changed;

    private LocalizationService() { }

    public void Initialize()
    {
        Preference = Load();
        Apply(notify: false);
    }

    public void SetLanguage(AppLanguage language)
    {
        if (language == Preference) return;
        Preference = language;
        Apply(notify: true);
        Save(language);
    }

    private void Apply(bool notify)
    {
        Effective = Preference == AppLanguage.System ? ResolveSystemLanguage() : Preference;
        var uri = new Uri(Effective == AppLanguage.Spanish ? "Strings/Strings.es.xaml" : "Strings/Strings.en.xaml", UriKind.Relative);
        var dictionaries = Application.Current.Resources.MergedDictionaries;
        var existing = dictionaries.FirstOrDefault(d => d.Source is { } source && source.OriginalString.Contains("Strings/Strings"));
        var incoming = new ResourceDictionary { Source = uri };
        if (existing is not null) dictionaries[dictionaries.IndexOf(existing)] = incoming;
        else dictionaries.Insert(0, incoming);
        if (notify) Changed?.Invoke(this, EventArgs.Empty);
    }

    /// <summary>Windows UI culture starting with "es" -> Spanish, otherwise -> English.</summary>
    private static AppLanguage ResolveSystemLanguage()
    {
        try
        {
            return CultureInfo.InstalledUICulture.TwoLetterISOLanguageName.StartsWith("es", StringComparison.OrdinalIgnoreCase)
                ? AppLanguage.Spanish : AppLanguage.English;
        }
        catch { return AppLanguage.English; }
    }

    private static AppLanguage Load()
    {
        var raw = UiPreferencesFile.Read("language");
        return Enum.TryParse<AppLanguage>(raw, ignoreCase: true, out var language) ? language : AppLanguage.System;
    }

    private static void Save(AppLanguage language) => UiPreferencesFile.Write("language", language.ToString());

    /// <summary>Null-safe lookup for code-behind/ViewModel strings (mirrors the existing
    /// Application.Current?.TryFindResource pattern already used for StatusBrush/StatusIcon, so it
    /// behaves correctly in the xUnit test host where Application.Current is null).</summary>
    public static string Text(string key) =>
        Application.Current?.TryFindResource(key) as string ?? key;
}
