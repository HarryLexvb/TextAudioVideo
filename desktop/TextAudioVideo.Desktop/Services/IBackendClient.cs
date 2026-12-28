using TextAudioVideo.Desktop.IPC;

namespace TextAudioVideo.Desktop.Services;

public interface IBackendClient : IAsyncDisposable
{
    event EventHandler<Envelope>? MessageReceived;
    event EventHandler<string>? BackendExited;
    bool IsReady { get; }
    Task StartAsync(CancellationToken cancellationToken);
    Task RestartAsync(CancellationToken cancellationToken);
    Task<Envelope> RequestAsync(string type, string? jobId = null, object? payload = null,
                                CancellationToken cancellationToken = default);
}
