using System.Text.Json;
using TextAudioVideo.Desktop.IPC;
using Xunit;

namespace TextAudioVideo.Desktop.Tests;

public sealed class ProtocolTests
{
    [Fact]
    public void Command_contains_versioned_envelope()
    {
        using var document = JsonDocument.Parse(Protocol.Command("cancel_job", "job-1"));
        var root = document.RootElement;
        Assert.Equal(Protocol.Version, root.GetProperty("protocol_version").GetInt32());
        Assert.Equal("cancel_job", root.GetProperty("message_type").GetString());
        Assert.Equal("job-1", root.GetProperty("job_id").GetString());
        Assert.True(root.TryGetProperty("request_id", out _));
        Assert.True(root.TryGetProperty("payload", out _));
    }

    [Fact]
    public void Envelope_deserializes_progress()
    {
        const string json = "{\"protocol_version\":1,\"message_type\":\"progress\",\"request_id\":\"r\",\"job_id\":\"j\",\"payload\":{\"current\":2}}";
        var envelope = JsonSerializer.Deserialize<Envelope>(json, Protocol.JsonOptions);
        Assert.NotNull(envelope);
        Assert.Equal("progress", envelope!.MessageType);
        Assert.Equal(2, envelope.Payload.GetProperty("current").GetInt32());
    }
}
