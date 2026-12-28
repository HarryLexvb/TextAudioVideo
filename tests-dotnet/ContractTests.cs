using System.IO;
using System.Text.Json;
using TextAudioVideo.Desktop.IPC;
using Xunit;
namespace TextAudioVideo.Desktop.Tests;

public sealed class ContractTests
{
    [Fact]
    public void Shared_backend_events_parse()
    {
        using var fixtures = JsonDocument.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "events-v1.json")));
        foreach (var item in fixtures.RootElement.EnumerateArray())
            Assert.Equal(item.GetProperty("message_type").GetString(), Protocol.Parse(item.GetRawText()).MessageType);
    }
    [Theory]
    [InlineData("{}")]
    [InlineData("{\"protocol_version\":2,\"message_type\":\"ready\",\"payload\":{}}")]
    [InlineData("{\"protocol_version\":1,\"message_type\":\"unknown\",\"payload\":{}}")]
    [InlineData("{\"protocol_version\":1,\"message_type\":\"progress\",\"payload\":{}}")]
    [InlineData("{\"protocol_version\":1,\"message_type\":\"state_snapshot\",\"payload\":{}}")]
    public void Invalid_events_rejected_before_projection(string json) => Assert.Throws<ProtocolException>(() => Protocol.Parse(json));
}
