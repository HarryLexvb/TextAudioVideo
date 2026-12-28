"""Output allocation and secure per-job temporary workspaces."""
import os
import re
import tempfile
from pathlib import Path
from contextvars import ContextVar

from ..domain.errors import UserFacingError

temp_root: ContextVar[Path | None] = ContextVar("temp_root", default=None)

_FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def _is_reparse_point(path: Path) -> bool:
    """True if `path` is a symlink/junction/mount point (Windows reparse point).

    Checked via `st_file_attributes` (Windows-only stat field) with
    `follow_symlinks=False`, so it inspects the directory entry itself rather
    than whatever it points to.
    """
    try:
        st = os.stat(path, follow_symlinks=False)
    except OSError:
        return False
    attrs = getattr(st, "st_file_attributes", 0)
    return bool(attrs & _FILE_ATTRIBUTE_REPARSE_POINT)

def _new_temp_path(prefix: str, suffix: str) -> Path:
    """Reserva una ruta temporal única y devuelve el path libre."""
    fd, raw_path = tempfile.mkstemp(prefix=prefix, suffix=suffix, dir=temp_root.get())
    os.close(fd)
    path = Path(raw_path)
    path.unlink(missing_ok=True)
    return path

def unique_output_path(output_dir: Path, base_stem: str, reserved: set) -> Path:
    """
    Devuelve una ruta .mp4 dentro de `output_dir` que nunca choca con: (a)
    un archivo que ya exista en disco (de una ejecución anterior del batch),
    ni (b) un nombre ya asignado a otro job de este mismo batch (`reserved`
    — un set compartido entre llamadas; la ruta elegida se agrega antes de
    devolverla, así el siguiente job que pida el mismo `base_stem` recibe el
    siguiente sufijo).

    Nunca sobrescribe: AUDIO1.mp4 → AUDIO1__2.mp4 → AUDIO1__3.mp4 …
    """
    candidate = output_dir / f"{base_stem}.mp4"
    n = 2
    while candidate in reserved or candidate.exists():
        candidate = output_dir / f"{base_stem}__{n}.mp4"
        n += 1
    reserved.add(candidate)
    return candidate

def resolve_automated_output_directory(output_root: Path, input_folder: Path) -> Path:
    """
    Videos generated from an Automated/queue input folder are grouped under their own
    subdirectory of the configured output root, named after the input folder itself:

        output_root / input_folder.name /

    Uses only `input_folder.name` (never the full input path). The resulting directory
    is created if missing and REUSED as-is if it already exists (no automatic
    "(1)"/"_copy"/timestamp suffixing) -- collision-safe individual video naming is
    handled separately by `unique_output_path`, unchanged. Retrying a failed folder
    resolves to this exact same directory again, since it is a deterministic function
    of the folder name.
    """
    name = input_folder.name
    if not name or name in {".", ".."}:
        raise UserFacingError("No se pudo determinar el nombre de la carpeta de entrada.",
                              code="OUTPUT_FOLDER_NAME_UNRESOLVED")
    root_resolved = output_root.resolve()
    candidate = (root_resolved / name).resolve()
    if candidate != root_resolved and root_resolved not in candidate.parents:
        raise UserFacingError("La carpeta de salida calculada quedaría fuera de la carpeta de salida configurada.",
                              code="OUTPUT_FOLDER_OUTSIDE_ROOT")
    candidate.mkdir(parents=True, exist_ok=True)
    if _is_reparse_point(candidate):
        raise UserFacingError("La carpeta de salida calculada quedaría fuera de la carpeta de salida configurada.",
                              code="OUTPUT_FOLDER_OUTSIDE_ROOT")
    return candidate


def safe_manual_output_path(requested_name: str, output_dir: Path) -> Path:
    """Resuelve el nombre manual dentro de OUTPUT sin permitir traversal."""
    raw_name = (requested_name or "").strip().strip('"\'')
    name = Path(raw_name).name
    stem = Path(name).stem
    if not stem or stem in {".", ".."}:
        raise UserFacingError("El nombre de salida no puede estar vacío.", code="OUTPUT_NAME_EMPTY")
    if re.search(r'[<>:"/\\|?*\x00-\x1f]', stem):
        raise UserFacingError("El nombre de salida contiene caracteres no válidos.",
                              code="OUTPUT_NAME_INVALID_CHARACTERS")
    if stem.rstrip(" .").upper().split(".")[0] in {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}:
        raise UserFacingError("El nombre de salida está reservado por Windows.",
                              code="OUTPUT_NAME_RESERVED_BY_WINDOWS")
    output_dir.mkdir(parents=True, exist_ok=True)
    return unique_output_path(output_dir, stem, set())
