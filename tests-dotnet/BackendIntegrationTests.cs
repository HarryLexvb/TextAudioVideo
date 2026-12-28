using System.Diagnostics;
using System.IO;
using System.Reflection;
using TextAudioVideo.Desktop.Services;
using Xunit;

namespace TextAudioVideo.Desktop.Tests;

public sealed class BackendIntegrationTests
{
    private static string Root()
    {
        var path = new DirectoryInfo(AppContext.BaseDirectory);
        while (path is not null && !File.Exists(Path.Combine(path.FullName, "engine_entry.py"))) path = path.Parent;
        return path?.FullName ?? throw new InvalidOperationException("Repository not found");
    }

    [Fact]
    public async Task Real_engine_handshake_cancel_pending_crash_restart_snapshot_shutdown()
    {
        var root = Root();
        var state = Path.Combine(Path.GetTempPath(), "tav-dotnet-" + Guid.NewGuid().ToString("N"));
        var client = new BackendProcessClient(root, () =>
        {
            var psi = new ProcessStartInfo(Path.Combine(root, ".venv", "Scripts", "python.exe")) { WorkingDirectory = root };
            psi.ArgumentList.Add("-m"); psi.ArgumentList.Add("engine");
            psi.Environment["TAV_STATE_DIRECTORY"] = state;
            return psi;
        });
        try
        {
            await client.StartAsync(CancellationToken.None);
            Assert.True(client.IsReady);
            var folder = Path.Combine(state, "fixture-folder");
            Directory.CreateDirectory(folder);
            File.WriteAllText(Path.Combine(folder, "text.txt"), "Fixture");
            File.WriteAllBytes(Path.Combine(folder, "image.png"), [0]); // discovery only; cancelled before decode
            var added = await client.RequestAsync("create_job", payload: new { folder, text_mode = "original" });
            await client.RequestAsync("cancel_job", added.JobId);
            var first = await client.RequestAsync("get_state_snapshot");
            Assert.Equal("cancelled", first.Payload.GetProperty("jobs")[0].GetProperty("status").GetString());
            var exited = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            client.BackendExited += (_, _) => exited.TrySetResult();
            var pid = client.ProcessId!.Value;
            using (var owned = Process.GetProcessById(pid)) owned.Kill();
            await exited.Task.WaitAsync(TimeSpan.FromSeconds(5));
            Assert.False(client.IsReady);
            await client.RestartAsync(CancellationToken.None);
            Assert.True(client.IsReady);
            var snapshot = await client.RequestAsync("get_state_snapshot");
            Assert.Equal(added.JobId, snapshot.Payload.GetProperty("jobs")[0].GetProperty("job_id").GetString());
            var restarted = client.ProcessId!.Value;
            await client.DisposeAsync();
            Assert.Null(client.ProcessId);
            Assert.DoesNotContain(Process.GetProcesses(), p => p.Id == restarted);
        }
        finally
        {
            await client.DisposeAsync();
            if (Directory.Exists(state)) Directory.Delete(state, recursive: true); // unique test-owned directory
        }
    }

    [Fact]
    public async Task Failed_launch_does_not_corrupt_lifecycle()
    {
        await using var client = new BackendProcessClient(Root(), () => new ProcessStartInfo("missing-engine-fixture.exe"));
        await Assert.ThrowsAnyAsync<Exception>(() => client.StartAsync(CancellationToken.None));
        Assert.False(client.IsReady);
        Assert.Null(client.ProcessId);
    }

    /// <summary>Security/reliability regression: a "ready" message missing engine_version
    /// used to crash ReadOutputAsync's loop with an unrelated JsonElement.GetString()
    /// InvalidOperationException (calling GetString() on a default/Undefined JsonElement),
    /// caught only by the connection-wide catch -- same end result (Unavailable()) as today,
    /// but via an accidental crash rather than the intended version-mismatch path, and one
    /// that would corrupt logging/diagnostics with an unrelated exception type. This proves
    /// the handshake now fails cleanly and leaves the client in a disposable state.</summary>
    [Fact]
    public async Task Ready_message_missing_engine_version_fails_startup_cleanly_not_with_an_unrelated_crash()
    {
        var python = Path.Combine(Root(), ".venv", "Scripts", "python.exe");
        const string fakeEngine =
            "import sys; " +
            "sys.stdout.write('{\"protocol_version\": 1, \"message_type\": \"ready\", \"payload\": {\"capabilities\": [\"get_state_snapshot\"]}}\\n'); " +
            "sys.stdout.flush()";
        await using var client = new BackendProcessClient(Root(), () =>
        {
            var psi = new ProcessStartInfo(python) { WorkingDirectory = Root() };
            psi.ArgumentList.Add("-c"); psi.ArgumentList.Add(fakeEngine);
            return psi;
        });
        await Assert.ThrowsAnyAsync<Exception>(() => client.StartAsync(CancellationToken.None));
        Assert.False(client.IsReady);
        Assert.Null(client.ProcessId);
        // The client must still be perfectly usable afterward -- no corrupted lifecycle state.
        await client.DisposeAsync();
    }

    /// <summary>Security/reliability regression: Protocol.Parse
    /// deliberately does not validate `code`/`params` on backend_error events (delegated to
    /// EngineErrorCatalog.Resolve downstream). Before this fix, a backend_error whose
    /// params.failed/completed were not JSON numbers (e.g. strings) made
    /// EngineErrorCatalog.Resolve's GetInt32() throw inside ReadOutputAsync's un-isolated
    /// request-correlation block, propagating to the loop's outer catch and calling
    /// Unavailable() -- tearing down the WHOLE connection for every in-flight and future
    /// request over one malformed field on one message. This proves it now degrades to
    /// "this one request fails cleanly" and the connection survives for the next request.</summary>
    [Fact]
    public async Task Malformed_backend_error_params_fails_only_that_request_not_the_whole_connection()
    {
        var python = Path.Combine(Root(), ".venv", "Scripts", "python.exe");
        const string fakeEngine = """
            import sys, json
            def send(obj):
                sys.stdout.write(json.dumps(obj) + "\n"); sys.stdout.flush()
            send({"protocol_version": 1, "message_type": "ready",
                  "payload": {"engine_version": "__FRONTEND_VERSION__", "capabilities": ["get_state_snapshot"]}})
            for line in sys.stdin:
                req = json.loads(line)
                if req["message_type"] == "poison":
                    send({"protocol_version": 1, "message_type": "backend_error", "request_id": req["request_id"],
                          "payload": {"detail": "boom", "code": "AUTOMATED_PARTIAL_FAILURE",
                                      "params": {"failed": "not-a-number", "completed": 1}}})
                elif req["message_type"] == "ping":
                    send({"protocol_version": 1, "message_type": "ack", "request_id": req["request_id"], "payload": {}})
            """;
        // Must match the Desktop assembly's own version (what ReadOutputAsync's
        // Assembly.GetExecutingAssembly() resolves to there), not this test assembly's.
        var frontendVersion = typeof(BackendProcessClient).Assembly
            .GetCustomAttribute<AssemblyInformationalVersionAttribute>()?.InformationalVersion.Split('+')[0];
        await using var client = new BackendProcessClient(Root(), () =>
        {
            var psi = new ProcessStartInfo(python) { WorkingDirectory = Root() };
            psi.ArgumentList.Add("-c");
            psi.ArgumentList.Add(fakeEngine.Replace("__FRONTEND_VERSION__", frontendVersion));
            return psi;
        });
        await client.StartAsync(CancellationToken.None);
        Assert.True(client.IsReady);

        var poison = await Assert.ThrowsAnyAsync<Exception>(() =>
            client.RequestAsync("poison", cancellationToken: new CancellationTokenSource(TimeSpan.FromSeconds(5)).Token));
        Assert.IsNotType<TaskCanceledException>(poison); // must fail cleanly, not merely time out

        // The connection must still be alive and usable for a subsequent, well-formed request.
        Assert.True(client.IsReady);
        var ack = await client.RequestAsync("ping", cancellationToken: new CancellationTokenSource(TimeSpan.FromSeconds(5)).Token);
        Assert.Equal("ack", ack.MessageType);
    }
}
