using System.Collections.Concurrent;
using System.Diagnostics;
using System.IO;
using System.Text;
using System.Text.Json;
using System.Reflection;
using TextAudioVideo.Desktop.IPC;

namespace TextAudioVideo.Desktop.Services;

public sealed class BackendProcessClient : IBackendClient
{
    private readonly string workingDirectory;
    private readonly Func<ProcessStartInfo>? startInfo;
    private readonly SemaphoreSlim lifecycle = new(1, 1);
    private readonly SemaphoreSlim writeLock = new(1, 1);
    private readonly ConcurrentDictionary<string, TaskCompletionSource<Envelope>> requests = new();
    private Process? process;
    private Task? outputTask;
    private Task? errorTask;
    private CancellationTokenSource? lifetime;
    private TaskCompletionSource ready = NewReady();
    private bool disposed;
    public bool IsReady { get; private set; }
    public event EventHandler<Envelope>? MessageReceived;
    public event EventHandler<string>? BackendExited;
    public int? ProcessId => process is { HasExited: false } ? process.Id : null;
    private static TaskCompletionSource NewReady() => new(TaskCreationOptions.RunContinuationsAsynchronously);

    public BackendProcessClient(string workingDirectory, Func<ProcessStartInfo>? startInfo = null)
    { this.workingDirectory = workingDirectory; this.startInfo = startInfo; }

    private ProcessStartInfo CreateStartInfo()
    {
        if (startInfo is not null) return startInfo();
        var configured = Environment.GetEnvironmentVariable("TEXT_AUDIO_VIDEO_ENGINE");
        var engine = configured ?? Path.Combine(workingDirectory, "engine", "Synavelo.Engine.exe");
        if (!File.Exists(engine)) throw new FileNotFoundException(LocalizationService.Text("Error.EngineExecutableMissing"), engine);
        return new ProcessStartInfo(engine) { WorkingDirectory = workingDirectory };
    }

    public async Task StartAsync(CancellationToken cancellationToken)
    {
        await lifecycle.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            ObjectDisposedException.ThrowIf(disposed, this);
            if (process is not null) throw new InvalidOperationException("Use Restart to reconnect.");
            ready = NewReady();
            lifetime = new();
            var psi = CreateStartInfo();
            psi.UseShellExecute = false; psi.CreateNoWindow = true;
            psi.RedirectStandardInput = psi.RedirectStandardOutput = psi.RedirectStandardError = true;
            psi.StandardInputEncoding = new UTF8Encoding(false);
            psi.StandardOutputEncoding = psi.StandardErrorEncoding = Encoding.UTF8;
            var child = new Process { StartInfo = psi, EnableRaisingEvents = true };
            child.Exited += (_, _) => Unavailable(string.Format(LocalizationService.Text("Error.EngineExited"), child.ExitCode));
            try
            {
                if (!child.Start()) throw new InvalidOperationException(LocalizationService.Text("Error.EngineNotStarted"));
            }
            catch { child.Dispose(); throw; }
            process = child;
            FrontendLog.Write($"engine started pid={child.Id}");
            outputTask = ReadOutputAsync(child.StandardOutput, lifetime.Token);
            errorTask = ReadErrorsAsync(child.StandardError, lifetime.Token);
            await ready.Task.WaitAsync(TimeSpan.FromSeconds(20), cancellationToken).ConfigureAwait(false);
            IsReady = true;
        }
        catch
        {
            await StopCoreAsync().ConfigureAwait(false);
            throw;
        }
        finally { lifecycle.Release(); }
    }

    public async Task<Envelope> RequestAsync(string type, string? jobId = null, object? payload = null,
                                             CancellationToken cancellationToken = default)
    {
        if (!IsReady || process is null) throw new InvalidOperationException(LocalizationService.Text("Error.EngineUnavailable"));
        string id = Guid.NewGuid().ToString("N");
        var completion = new TaskCompletionSource<Envelope>(TaskCreationOptions.RunContinuationsAsynchronously);
        requests[id] = completion;
        // Unavailable() may have already run its requests.Values sweep before this entry
        // existed (it raced the IsReady check above); re-check here so this request fails
        // fast instead of silently falling back to the full 20s timeout.
        if (!IsReady) completion.TrySetException(new IOException(LocalizationService.Text("Error.EngineUnavailable")));
        FrontendLog.Write($"command type={type}", requestId: id, jobId: jobId);
        try
        {
            await writeLock.WaitAsync(cancellationToken).ConfigureAwait(false);
            try
            {
                await process.StandardInput.WriteLineAsync(Protocol.Command(type, jobId, payload, id)).ConfigureAwait(false);
                await process.StandardInput.FlushAsync(cancellationToken).ConfigureAwait(false);
            }
            finally { writeLock.Release(); }
            return await completion.Task.WaitAsync(TimeSpan.FromSeconds(20), cancellationToken).ConfigureAwait(false);
        }
        finally { requests.TryRemove(id, out _); }
    }

    private void Unavailable(string message)
    {
        IsReady = false;
        ready.TrySetException(new IOException(message));
        foreach (var request in requests.Values) request.TrySetException(new IOException(message));
        FrontendLog.Write(message);
        BackendExited?.Invoke(this, message);
    }

    private async Task ReadOutputAsync(StreamReader reader, CancellationToken token)
    {
        try
        {
            while (await reader.ReadLineAsync(token).ConfigureAwait(false) is { } line)
            {
                var message = Protocol.Parse(line);
                if (message.MessageType == "ready")
                {
                    var frontendVersion = Assembly.GetExecutingAssembly()
                        .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0];
                    // Every accessor here is TryGetProperty/ValueKind-guarded: a malformed or
                    // absent field must fail this one handshake cleanly (a "ready" message
                    // really is fatal to the session if it's unusable), not throw an unrelated
                    // JsonElement exception that would still tear down the connection the same
                    // way, just less legibly and via a code path shared with mid-session events.
                    string? engineVersion = message.Payload.TryGetProperty("engine_version", out var version)
                        && version.ValueKind == JsonValueKind.String ? version.GetString() : null;
                    bool hasCapability = message.Payload.TryGetProperty("capabilities", out var capabilities)
                        && capabilities.ValueKind == JsonValueKind.Array
                        && capabilities.EnumerateArray().Any(c => c.ValueKind == JsonValueKind.String && c.GetString() == "get_state_snapshot");
                    if (string.IsNullOrWhiteSpace(engineVersion) || engineVersion != frontendVersion || !hasCapability)
                    {
                        FrontendLog.Write($"Engine version/capabilities incompatible (frontend {frontendVersion}, engine {engineVersion ?? "?"}).");
                        throw new ProtocolException(LocalizationService.Text("Error.EngineVersionMismatch"));
                    }
                    ready.TrySetResult();
                }
                // Fault-isolated per message: a field this specific handler reads but Protocol.Parse
                // doesn't validate (code/params here; anything a MessageReceived subscriber reads)
                // must fail only this one message/request, never escape to the outer catch below
                // and tear down the whole Engine connection via Unavailable() for every other
                // in-flight and future request.
                try
                {
                    if (message.RequestId is { } id && requests.TryGetValue(id, out var request))
                    {
                        if (message.MessageType == "backend_error")
                        {
                            var detail = message.Payload.GetProperty("detail").GetString() ?? "Command failed.";
                            var code = message.Payload.TryGetProperty("code", out var codeValue)
                                && codeValue.ValueKind == JsonValueKind.String ? codeValue.GetString() : null;
                            var errorParams = message.Payload.TryGetProperty("params", out var paramsValue) ? paramsValue : (JsonElement?)null;
                            request.TrySetException(new ProtocolException(EngineErrorCatalog.Resolve(code, detail, errorParams)));
                        }
                        else if (message.MessageType is "ack" or "state_snapshot" or "settings_updated") request.TrySetResult(message);
                    }
                    MessageReceived?.Invoke(this, message);
                }
                catch (Exception error)
                {
                    FrontendLog.Write($"Ignoring malformed engine message ({message.MessageType}): {error.Message}");
                    if (message.RequestId is { } failedId && requests.TryGetValue(failedId, out var failedRequest))
                        failedRequest.TrySetException(new ProtocolException(LocalizationService.Text("Error.EngineCommunicationFailed")));
                }
            }
            if (!token.IsCancellationRequested) Unavailable(LocalizationService.Text("Error.EnginePipeClosed"));
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (Exception error)
        {
            FrontendLog.Write($"Engine communication failed: {error.Message}");
            Unavailable(LocalizationService.Text("Error.EngineCommunicationFailed"));
        }
    }

    private static async Task ReadErrorsAsync(StreamReader reader, CancellationToken token)
    {
        try
        {
            while (await reader.ReadLineAsync(token).ConfigureAwait(false) is { } line)
                FrontendLog.Write(line, "engine");
        }
        catch (OperationCanceledException) when (token.IsCancellationRequested) { }
        catch (IOException error) { FrontendLog.Write(error.Message); }
    }

    private async Task StopCoreAsync()
    {
        var child = process;
        if (child is null) return;
        try
        {
            if (!child.HasExited)
            {
                if (IsReady)
                {
                    try { await RequestAsync("shutdown").ConfigureAwait(false); }
                    catch (Exception error) { FrontendLog.Write(error.Message); }
                }
                // Guarded by the same writeLock RequestAsync's writers use, so this can
                // never race a concurrent in-flight WriteLineAsync/FlushAsync call.
                await writeLock.WaitAsync().ConfigureAwait(false);
                try { child.StandardInput.Close(); } finally { writeLock.Release(); }
                try { await child.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(25)).ConfigureAwait(false); }
                catch (TimeoutException)
                {
                    FrontendLog.Write("Shutdown deadline exceeded; terminating owned process tree.");
                    child.Kill(entireProcessTree: true);
                    await child.WaitForExitAsync().ConfigureAwait(false);
                }
            }
        }
        finally
        {
            IsReady = false;
            lifetime?.Cancel();
            if (outputTask is not null) await outputTask.ConfigureAwait(false);
            if (errorTask is not null) await errorTask.ConfigureAwait(false);
            child.Dispose(); process = null;
            lifetime?.Dispose(); lifetime = null;
        }
    }

    public async Task RestartAsync(CancellationToken cancellationToken)
    {
        await lifecycle.WaitAsync(cancellationToken).ConfigureAwait(false);
        try { await StopCoreAsync().ConfigureAwait(false); }
        finally { lifecycle.Release(); }
        await StartAsync(cancellationToken).ConfigureAwait(false);
    }

    public async ValueTask DisposeAsync()
    {
        await lifecycle.WaitAsync().ConfigureAwait(false);
        try
        {
            if (disposed) return;
            await StopCoreAsync().ConfigureAwait(false);
            disposed = true;
        }
        finally { lifecycle.Release(); }
    }
}
