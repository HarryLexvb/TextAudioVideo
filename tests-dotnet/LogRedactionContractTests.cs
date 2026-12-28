using TextAudioVideo.Desktop.Services;
using Xunit;

namespace TextAudioVideo.Desktop.Tests;

public sealed class LogRedactionContractTests
{
    [Theory]
    [InlineData(@"cannot open C:\Users\someone\Private Client\a b.mp4: denied")]
    [InlineData(@"cannot open \\server\Private Client\a.mp4")]
    [InlineData("cannot open /home/someone/Private Client/a.mp4")]
    [InlineData("  File \"C:\\Users\\O'Brien\\Private Client\\x.py\", line 3")]
    [InlineData("see file:///C:/Private%20Client/a.mp4")]
    public void PathFragmentsAreRemoved(string text)
    {
        var redacted = LogRedaction.Redact(text);
        Assert.DoesNotContain("Private", redacted);
        Assert.Contains("<path>", redacted);
    }

    [Fact]
    public void OrdinaryTextIsKept() =>
        Assert.Equal("video 1/2 and/or https://example.invalid", LogRedaction.Redact("video 1/2 and/or https://example.invalid"));

    [Fact]
    public void ExceptionMessagesAreNotDescribed()
    {
        var error = new InvalidOperationException("Private Client", new System.IO.IOException("Private Client"));
        var text = LogRedaction.Describe(error);
        Assert.DoesNotContain("Private", text);
        Assert.Contains("IOException", text);
    }
}
