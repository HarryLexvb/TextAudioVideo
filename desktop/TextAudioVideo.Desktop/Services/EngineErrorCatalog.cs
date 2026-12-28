using System.Text.Json;

namespace TextAudioVideo.Desktop.Services;

/// <summary>
/// Resolves a stable machine-readable error `code` (+ optional structured `params`), as
/// emitted by the Python Engine over `backend_error`/`job_failed`, into a fully localized
/// message. Unknown or absent codes fall back to the raw `detail` text verbatim -- exactly
/// the behavior before this catalog existed, so nothing regresses for any exception that
/// was not deliberately opted into the code+params classification.
/// </summary>
public static class EngineErrorCatalog
{
    private static readonly Dictionary<string, string> Keys = new()
    {
        ["AI_CREDENTIAL_REQUIRED"] = "Error.AiCredentialRequired",
        ["OPENAI_CREDENTIAL_REQUIRED_FOR_AUDIO"] = "Error.OpenAiCredentialRequiredForAudio",
        ["IMAGE_NOT_FOUND"] = "Error.ImageNotFound",
        ["TEXT_FILE_NOT_FOUND"] = "Error.TextFileNotFound",
        ["AUDIO_NOT_FOUND"] = "Error.AudioNotFound",
        ["FONT_NOT_FOUND"] = "Error.FontNotFound",
        ["MANUAL_IMAGE_AND_TEXT_REQUIRED"] = "Error.ManualImageAndTextRequired",
        ["AUTOMATED_NO_TEXT_FILE"] = "Error.AutomatedNoTextFile",
        ["AUTOMATED_MULTIPLE_TEXT_FILES"] = "Error.AutomatedMultipleTextFiles",
        ["AUTOMATED_NO_IMAGES"] = "Error.AutomatedNoImages",
        ["AUTOMATED_EMPTY_PATH"] = "Error.AutomatedEmptyPath",
        ["AUTOMATED_FOLDER_NOT_FOUND"] = "Error.AutomatedFolderNotFound",
        ["AUTOMATED_FOLDER_ALREADY_QUEUED"] = "Error.AutomatedFolderAlreadyQueued",
        ["AUTOMATED_PARTIAL_FAILURE"] = "Error.AutomatedPartialFailure",
        ["RENDER_FAILED_GENERIC"] = "Error.RenderFailedGeneric",
        ["QUEUE_CLOSED"] = "Error.QueueClosed",
        ["ENGINE_SHUTTING_DOWN"] = "Error.EngineShuttingDown",
        ["SETTINGS_LOCKED_DURING_JOB"] = "Error.SettingsLockedDuringJob",
        ["AUDIO_FILE_TOO_LARGE"] = "Error.AudioFileTooLarge",
        ["FONT_CUSTOM_NOT_CONFIGURED"] = "Error.FontCustomNotConfigured",
        ["FONT_CUSTOM_NOT_FOUND"] = "Error.FontCustomNotFound",
        ["FONT_UNKNOWN_ID"] = "Error.FontUnknownId",
        ["FONT_DEFAULT_MISSING"] = "Error.FontDefaultMissing",
        ["OUTPUT_FOLDER_NAME_UNRESOLVED"] = "Error.OutputFolderNameUnresolved",
        ["OUTPUT_FOLDER_OUTSIDE_ROOT"] = "Error.OutputFolderOutsideRoot",
        ["OUTPUT_NAME_EMPTY"] = "Error.OutputNameEmpty",
        ["OUTPUT_NAME_INVALID_CHARACTERS"] = "Error.OutputNameInvalidCharacters",
        ["OUTPUT_NAME_RESERVED_BY_WINDOWS"] = "Error.OutputNameReserved",
        ["SETTINGS_OUTPUT_DIR_REQUIRED"] = "Error.SettingsOutputDirRequired",
    };

    /// <summary>Every code this catalog knows how to localize. Exposed for completeness tests.</summary>
    public static IReadOnlyCollection<string> KnownCodes => Keys.Keys;

    /// <summary>Resolves (code, detail, params) from an Engine envelope into a localized
    /// message. Falls back to `detail` verbatim when `code` is null/unrecognized.</summary>
    public static string Resolve(string? code, string detail, JsonElement? paramsElement)
    {
        if (code is null || !Keys.TryGetValue(code, out var key)) return detail;
        var template = LocalizationService.Text(key);
        if (paramsElement is not { ValueKind: JsonValueKind.Object } p) return template;
        return code switch
        {
            "AUTOMATED_PARTIAL_FAILURE" => string.Format(template,
                p.TryGetProperty("failed", out var failed) && failed.ValueKind == JsonValueKind.Number
                    && failed.TryGetInt32(out var failedCount) ? failedCount : 0,
                p.TryGetProperty("completed", out var completed) && completed.ValueKind == JsonValueKind.Number
                    && completed.TryGetInt32(out var completedCount) ? completedCount : 0),
            "FONT_DEFAULT_MISSING" => string.Format(template,
                p.TryGetProperty("display_name", out var displayName) && displayName.ValueKind == JsonValueKind.String
                    ? displayName.GetString() : ""),
            _ => template,
        };
    }
}
