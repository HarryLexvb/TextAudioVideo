using System.IO;
using System.Text.Json;
using System.Xml.Linq;
using TextAudioVideo.Desktop.Services;
using Xunit;

namespace TextAudioVideo.Desktop.Tests;

public sealed class LocalizationErrorTests
{
    private static string RepoRoot()
    {
        var path = new DirectoryInfo(AppContext.BaseDirectory);
        while (path is not null && !File.Exists(Path.Combine(path.FullName, "engine_entry.py"))) path = path.Parent;
        return path?.FullName ?? throw new InvalidOperationException("Repository not found");
    }
    private static readonly string DesktopDir = Path.Combine(RepoRoot(), "desktop", "TextAudioVideo.Desktop");

    private static HashSet<string> ReadKeys(string relativePath)
    {
        var path = Path.Combine(DesktopDir, relativePath);
        var doc = XDocument.Load(path);
        XNamespace x = "http://schemas.microsoft.com/winfx/2006/xaml";
        return doc.Descendants().Where(e => e.Attribute(x + "Key") is not null)
                                .Select(e => e.Attribute(x + "Key")!.Value).ToHashSet();
    }

    [Fact]
    public void Spanish_and_english_resource_dictionaries_have_exactly_the_same_keys()
    {
        var spanish = ReadKeys(Path.Combine("Strings", "Strings.es.xaml"));
        var english = ReadKeys(Path.Combine("Strings", "Strings.en.xaml"));
        var onlyInSpanish = spanish.Except(english).ToArray();
        var onlyInEnglish = english.Except(spanish).ToArray();
        Assert.True(spanish.Count > 0);
        Assert.Empty(onlyInSpanish);
        Assert.Empty(onlyInEnglish);
        Assert.Equal(spanish.Count, english.Count);
    }

    [Fact]
    public void Every_known_engine_error_code_has_a_translation_in_both_languages()
    {
        var spanish = ReadKeys(Path.Combine("Strings", "Strings.es.xaml"));
        var english = ReadKeys(Path.Combine("Strings", "Strings.en.xaml"));
        foreach (var code in EngineErrorCatalog.KnownCodes)
        {
            // Reach the mapped key indirectly: Resolve() with no live Application falls back
            // to returning the key itself, which is exactly what we want to assert exists.
            var key = EngineErrorCatalog.Resolve(code, "unused-detail", null);
            Assert.NotEqual("unused-detail", key); // proves the code WAS recognized
            Assert.Contains(key, spanish);
            Assert.Contains(key, english);
        }
    }

    [Fact]
    public void Unknown_code_falls_back_to_raw_detail_verbatim()
    {
        Assert.Equal("some raw engine detail", EngineErrorCatalog.Resolve("NOT_A_REAL_CODE", "some raw engine detail", null));
        Assert.Equal("some raw engine detail", EngineErrorCatalog.Resolve(null, "some raw engine detail", null));
    }

    [Fact]
    public void Automated_partial_failure_params_are_accepted_without_throwing()
    {
        var payload = JsonSerializer.SerializeToElement(new { failed = 3, completed = 2 });
        var result = EngineErrorCatalog.Resolve("AUTOMATED_PARTIAL_FAILURE", "3 videos failed; 2 completed. x", payload);
        Assert.False(string.IsNullOrEmpty(result));
    }

    [Fact]
    public void Font_default_missing_params_are_accepted_without_throwing()
    {
        var payload = JsonSerializer.SerializeToElement(new { display_name = "Inter" });
        var result = EngineErrorCatalog.Resolve("FONT_DEFAULT_MISSING", "raw detail", payload);
        Assert.False(string.IsNullOrEmpty(result));
    }
}
