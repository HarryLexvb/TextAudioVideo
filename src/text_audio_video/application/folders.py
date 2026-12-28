"""Automated workflow with injected pipeline, API and immutable render defaults."""
import time
from contextlib import nullcontext
from pathlib import Path
from PIL import Image
from ..config import FINAL_WIDTH, FINAL_HEIGHT
from ..media.image import fit_to_vertical
from ..media.text import build_text_assets
from ..infrastructure.filesystem import unique_output_path
from ..infrastructure.diagnostics import report
from ..domain.execution import Execution, checkpoint, current_execution, execution_scope
from .automated import FolderTask
from ..domain.redaction import describe_error
from ..domain.text_processing import AI, PARAGRAPH_BREAKS, convert_single_line_breaks


def process_folder(task: FolderTask, output_dir: Path, codec, codec_flags, vaapi,
                   whisper_cache: dict, reserved_names: set, openai_key: str | None,
                   job_id: str | None = None, *, pipeline, api, font_path: str | None = None) -> dict:
    """Render every video of a folder, in order and without any interaction.

    Returns the folder path, one result per video and the elapsed time. A failed video is
    recorded and the folder continues with the next one. Log lines carry indexes and
    timings only, never user paths or file names.
    """
    report(f"Folder started: images={len(task.images)} audios={len(task.audios)} "
           f"videos={task.total_videos} text_mode={task.text_mode}")

    checkpoint()
    raw = task.txt_path.read_text(encoding="utf-8")
    if task.text_mode == AI:
        raw = api.gemini_order(raw)
    elif task.text_mode == PARAGRAPH_BREAKS:
        raw = convert_single_line_breaks(raw)

    W, H = FINAL_WIDTH, FINAL_HEIGHT
    text_assets = build_text_assets(raw, W, H, font_path=font_path)

    jobs = []
    if task.audios:
        for image in task.images:
            for audio in task.audios:
                jobs.append((image, audio))
    else:
        for image in task.images:
            jobs.append((image, None))

    results    = []
    folder_t0  = time.perf_counter()

    for idx, (image, audio) in enumerate(jobs, start=1):
        checkpoint()
        base_stem = audio.stem if audio else image.stem
        out_path  = unique_output_path(output_dir, base_stem, reserved_names)
        report(f"Video {idx}/{len(jobs)} started")

        job_t0 = time.perf_counter()
        try:
            bg = Image.open(image).convert("RGB")
            bg = fit_to_vertical(bg)
            if bg.size != (W, H):
                bg = bg.resize((W, H), Image.LANCZOS)

            # Procesamiento SECUENCIAL entre videos: este job corre
            # completo (hasta tener su MP4 terminado) antes de que arranque
            # el siguiente — nunca dos videos renderizándose a la vez. Las
            # optimizaciones INTERNAS de cada render (numexpr, double
            # buffer, GPU, FFmpeg multihilo) siguen activas: la
            # restricción es solo entre videos distintos, nunca dentro del
            # render de uno.
            parent = current_execution.get()
            label = f"{idx}/{len(jobs)} — {image.name} + {audio.name if audio else 'sin audio'}"
            child = Execution(parent.job_id, parent.cancelled,
                lambda value, stage, current=idx, owner=parent, description=label: owner.progress((current - 1 + value) / len(jobs), description)) if parent else None
            # Same cancellation/ownership, progress projected over the whole folder.
            with execution_scope(child) if child else nullcontext():
                pipeline.process_video(
                bg=bg, text_assets=text_assets, W=W, H=H,
                out_path=str(out_path), codec=codec, codec_flags=codec_flags,
                vaapi=vaapi,
                audio_path=str(audio) if audio else None,
                openai_key=openai_key,
                whisper_cache=whisper_cache,
                auto_confirm=True,
                job_id=job_id,
                )
            checkpoint()
            if parent:
                parent.completed_outputs.append(str(out_path))
                parent.progress(idx / len(jobs), "video_completed")
            job_elapsed = time.perf_counter() - job_t0
            report(f"Video {idx}/{len(jobs)} completed in {job_elapsed:.2f}s")
            results.append(dict(
                ok=True, out_name=out_path.name, image_name=image.name,
                audio_name=audio.name if audio else None,
                elapsed=job_elapsed, error=None,
            ))
        except Exception as exc:
            out_path.unlink(missing_ok=True)
            checkpoint()
            # Un job fallido se registra y la carpeta CONTINÚA con el
            # siguiente — no debe borrar ni afectar los videos anteriores.
            job_elapsed = time.perf_counter() - job_t0
            report(f"Video {idx}/{len(jobs)} failed: {describe_error(exc)}")
            results.append(dict(
                ok=False, out_name=out_path.name, image_name=image.name,
                audio_name=audio.name if audio else None,
                elapsed=job_elapsed, error=describe_error(exc),
            ))

    folder_elapsed = time.perf_counter() - folder_t0
    return dict(path=task.path, results=results, elapsed=folder_elapsed)
