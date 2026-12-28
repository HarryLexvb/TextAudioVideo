"""Composition of the existing manual/automated media rules."""
from pathlib import Path

from PIL import Image

from ..config import FINAL_WIDTH, FINAL_HEIGHT, PREVIEW_WIDTH, PREVIEW_HEIGHT
from ..domain.errors import UserFacingError
from ..domain.jobs import ManualJobRequest, AutomatedJobRequest
from ..domain.text_processing import AI, PARAGRAPH_BREAKS, convert_single_line_breaks
from ..infrastructure.filesystem import resolve_automated_output_directory, safe_manual_output_path
from ..infrastructure.fonts import resolve as resolve_font
from ..media.image import fit_to_vertical
from ..media.text import build_text_assets
from .automated import validate_and_prepare_folder
from .folders import process_folder
from ..domain.execution import checkpoint, current_execution


class Workflows:
    def __init__(self, pipeline, settings):
        self.pipeline = pipeline
        self.settings = settings
        self.cache = {}

    def default_font_path(self) -> str:
        """Resolve the persisted font preference. Raises FontUnavailableError
        instead of silently substituting a different font -- including when
        the mandatory Inter default is missing/corrupt."""
        return str(resolve_font(self.settings.data["font_mode"], self.settings.data["font_id"],
                                self.settings.data["custom_font_path"]))

    def _require_ai_credentials(self, text_mode: str) -> None:
        """Preflight check only -- gemini_order's own provider/fallback logic is untouched."""
        if text_mode != AI:
            return
        has_gemini = any(self.settings.key(k) for k in ("GEMINI_API_KEY", "GEMINI_API_KEY_2"))
        has_groq = bool(self.settings.key("GROQ_API_KEY"))
        if not has_gemini and not has_groq:
            raise UserFacingError(
                "Configura una clave de Google Gemini (o Groq) en Configuración para usar «Ordenar con IA».",
                code="AI_CREDENTIAL_REQUIRED",
            )

    def validate(self, request):
        """Fast boundary validation; the workflow revalidates before processing."""
        if isinstance(request, AutomatedJobRequest):
            task = validate_and_prepare_folder(request.folder)
            if task.audios and not self.settings.key("OPENAI_API_KEY"):
                raise UserFacingError("Configure OpenAI before adding a folder with audio",
                                      code="OPENAI_CREDENTIAL_REQUIRED_FOR_AUDIO")
            self._require_ai_credentials(request.text_mode)
            return
        if not isinstance(request, ManualJobRequest):
            raise ValueError("Unsupported job request")
        if not Path(request.image).is_file():
            raise UserFacingError("Image file does not exist", code="IMAGE_NOT_FOUND")
        if not request.text_content and not Path(request.text).is_file():
            raise UserFacingError("Text file does not exist", code="TEXT_FILE_NOT_FOUND")
        if request.audio and not Path(request.audio).is_file():
            raise UserFacingError("Audio file does not exist", code="AUDIO_NOT_FOUND")
        if request.audio and not self.settings.key("OPENAI_API_KEY"):
            raise UserFacingError("Configure OpenAI for audio synchronization",
                                  code="OPENAI_CREDENTIAL_REQUIRED_FOR_AUDIO")
        if request.font and (Path(request.font).suffix.lower() not in (".ttf", ".otf")
                              or not Path(request.font).is_file()):
            raise UserFacingError("Font file does not exist", code="FONT_NOT_FOUND")
        self._require_ai_credentials(request.text_mode)

    def run(self, request):
        checkpoint()
        self.validate(request)
        output_dir = Path(self.settings.data["output_dir"])
        output_dir.mkdir(parents=True, exist_ok=True)
        tools = self.pipeline.tools
        tools.api.gemini_keys = [self.settings.key(k) for k in ("GEMINI_API_KEY", "GEMINI_API_KEY_2") if self.settings.key(k)]
        tools.api.groq_key = self.settings.key("GROQ_API_KEY")
        preview = isinstance(request, ManualJobRequest) and request.preview
        if self.settings.data["encoder"] == "cpu" and not preview:
            codec, flags = "libx264", ["-preset", "medium", "-crf", "18", "-threads", "0"]
        else:
            codec, flags, _ = tools.pick_encoder(preview)
        checkpoint()
        if isinstance(request, AutomatedJobRequest):
            task = validate_and_prepare_folder(request.folder)
            task.text_mode = request.text_mode
            if task.audios and not self.settings.key("OPENAI_API_KEY"):
                raise UserFacingError("Configure OpenAI for audio synchronization",
                                      code="OPENAI_CREDENTIAL_REQUIRED_FOR_AUDIO")
            folder_output_dir = resolve_automated_output_directory(output_dir, task.path)
            result = process_folder(task, folder_output_dir, codec, flags, codec == "h264_vaapi",
                                    self.cache, set(), self.settings.key("OPENAI_API_KEY"),
                                    pipeline=self.pipeline, api=tools.api, font_path=self.default_font_path())
            checkpoint()
            outputs = [str(folder_output_dir / r["out_name"]) for r in result["results"] if r["ok"]]
            failures = [r for r in result["results"] if not r["ok"]]
            if failures:
                raise UserFacingError(
                    f"{len(failures)} videos failed; {len(outputs)} completed. " + failures[0]["error"],
                    code="AUTOMATED_PARTIAL_FAILURE", failed=len(failures), completed=len(outputs),
                )
            return outputs
        if not isinstance(request, ManualJobRequest):
            raise ValueError("Unsupported job request")
        image_path = Path(request.image)
        if not image_path.is_file():
            raise UserFacingError("Image file does not exist", code="IMAGE_NOT_FOUND")
        raw = request.text_content if request.text_content else Path(request.text).read_text(encoding="utf-8")
        if request.audio:
            if not Path(request.audio).is_file():
                raise UserFacingError("Audio file does not exist", code="AUDIO_NOT_FOUND")
            if not self.settings.key("OPENAI_API_KEY"):
                raise UserFacingError("Configure OpenAI for audio synchronization",
                                      code="OPENAI_CREDENTIAL_REQUIRED_FOR_AUDIO")
        if request.text_mode == AI:
            raw = tools.api.gemini_order(raw)
        elif request.text_mode == PARAGRAPH_BREAKS:
            raw = convert_single_line_breaks(raw)
        checkpoint()
        width, height = (PREVIEW_WIDTH, PREVIEW_HEIGHT) if preview else (FINAL_WIDTH, FINAL_HEIGHT)
        with Image.open(image_path) as source:
            image = fit_to_vertical(source.convert("RGB")).resize((width, height), Image.Resampling.LANCZOS)
        font_path = request.font or self.default_font_path()
        assets = build_text_assets(raw, width, height, font_path)
        output = safe_manual_output_path(request.output_name, output_dir)
        execution = current_execution.get()
        if execution:
            execution.progress(0.01, "preparing")
        try:
            self.pipeline.process_video(image, assets, width, height, str(output), codec, flags,
                                        codec == "h264_vaapi", audio_path=request.audio,
                                        openai_key=self.settings.key("OPENAI_API_KEY"),
                                        whisper_cache=self.cache, auto_confirm=True)
            checkpoint()
            return [str(output)]
        except BaseException:
            output.unlink(missing_ok=True)
            raise
