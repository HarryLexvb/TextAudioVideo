using System.Text.Json;
using System.Text.Json.Serialization;

namespace TextAudioVideo.Desktop.IPC;

public sealed record Envelope(
    [property: JsonPropertyName("protocol_version")] int ProtocolVersion,
    [property: JsonPropertyName("message_type")] string MessageType,
    [property: JsonPropertyName("request_id")] string? RequestId,
    [property: JsonPropertyName("job_id")] string? JobId,
    [property: JsonPropertyName("timestamp")] string? Timestamp,
    [property: JsonPropertyName("payload")] JsonElement Payload);

public static class Protocol
{
    public const int Version = 1;
    public static readonly JsonSerializerOptions JsonOptions = new(JsonSerializerDefaults.Web);

    public static string Command(string type, string? jobId = null, object? payload = null, string? requestId = null) =>
        JsonSerializer.Serialize(new
        {
            protocol_version = Version,
            message_type = type,
            request_id = requestId ?? Guid.NewGuid().ToString("N"),
            job_id = jobId,
            timestamp = DateTimeOffset.UtcNow,
            payload = payload ?? new { }
        }, JsonOptions);

    private static readonly HashSet<string> Events = ["hello", "ready", "ack", "job_added",
        "job_started", "job_cancelling", "job_cancelled", "job_completed", "job_failed",
        "progress", "state_snapshot", "settings_updated", "backend_error", "backend_status"];

    public static Envelope Parse(string line)
    {
        if (line.Length > 2_000_000) throw new ProtocolException("Backend message exceeds limit.");
        var result = JsonSerializer.Deserialize<Envelope>(line, JsonOptions)
            ?? throw new ProtocolException("Empty backend message.");
        if (result.ProtocolVersion != Version) throw new ProtocolException("Incompatible protocol version.");
        if (!Events.Contains(result.MessageType)) throw new ProtocolException("Unknown backend event.");
        if (result.Payload.ValueKind != JsonValueKind.Object) throw new ProtocolException("Invalid payload.");
        if (result.MessageType is "progress" or "job_added" or "job_started" or "job_cancelling" or "job_cancelled" or "job_completed" or "job_failed")
            if (string.IsNullOrWhiteSpace(result.JobId)) throw new ProtocolException("Job event requires job_id.");
        if (result.MessageType == "progress" &&
            (!result.Payload.TryGetProperty("progress", out var progress) || !progress.TryGetDouble(out var number) ||
             !double.IsFinite(number) || number < 0 || number > 100)) throw new ProtocolException("Invalid progress.");
        if (result.MessageType is "backend_error" or "job_failed")
            Require(result.Payload, "detail", JsonValueKind.String);
        if (result.MessageType == "state_snapshot")
        {
            Require(result.Payload, "jobs", JsonValueKind.Array);
            foreach (var job in result.Payload.GetProperty("jobs").EnumerateArray())
            {
                if (job.ValueKind != JsonValueKind.Object) throw new ProtocolException("Invalid snapshot job.");
                Require(job, "job_id", JsonValueKind.String);
                Require(job, "status", JsonValueKind.String);
                Require(job, "folder", JsonValueKind.String);
                Require(job, "progress", JsonValueKind.Number);
            }
        }
        return result;
    }

    private static void Require(JsonElement payload, string key, JsonValueKind kind)
    {
        if (!payload.TryGetProperty(key, out var value) || value.ValueKind != kind)
            throw new ProtocolException($"Invalid event field: {key}.");
    }
}

public sealed class ProtocolException(string message) : Exception(message);
