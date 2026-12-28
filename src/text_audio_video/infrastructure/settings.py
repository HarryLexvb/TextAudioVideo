"""Atomic settings and queue metadata. Secrets are protected by Windows DPAPI."""
from __future__ import annotations

import ctypes
import json
import logging
import os
import tempfile
from pathlib import Path
from threading import RLock
from typing import Any

from ..domain.errors import UserFacingError
from ..domain.fonts import DEFAULT_FONT_ID, FONTS_BY_ID, RETIRED_FONT_IDS
from .fonts import FONT_MODES, available_fonts

logger = logging.getLogger(__name__)


def atomic_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=path.parent, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(data, stream, ensure_ascii=False)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


def protect(data: bytes, decrypt: bool = False) -> bytes:
    if os.name != "nt":
        raise RuntimeError("Secret storage requires Windows DPAPI")
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_char))]
    # kernel32/LocalFree must be ready *before* the DPAPI call below can allocate anything,
    # so there is no window in which a successful allocation exists without a guaranteed free.
    kernel = ctypes.WinDLL("kernel32")
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char)))
    target = Blob()
    crypt = ctypes.WinDLL("crypt32", use_last_error=True)
    operation = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    operation.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                          ctypes.c_void_p, ctypes.c_void_p, ctypes.c_ulong, ctypes.POINTER(Blob)]
    operation.restype = ctypes.c_int
    if not operation(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(target.data)


class SettingsStore:
    KEYS = {"OPENAI_API_KEY", "GEMINI_API_KEY", "GEMINI_API_KEY_2", "GROQ_API_KEY"}

    def __init__(self, root: Path):
        self.root = root
        self.lock = RLock()
        self.path = root / "settings.json"
        self.data: dict[str, Any] = {
            "output_dir": str(Path.home() / "Videos" / "Synavelo"),
            "encoder": "auto",
            "font_mode": "bundled",
            "font_id": DEFAULT_FONT_ID,
            "custom_font_path": None,
        }
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if not isinstance(loaded, dict):
                    raise ValueError("settings.json root must be an object")
                self.data.update(loaded)
            except (json.JSONDecodeError, ValueError, OSError, UnicodeDecodeError):
                # Corrupted/unreadable settings must never crash the Engine at startup --
                # fall back to defaults in memory. The file on disk is left untouched (not
                # deleted) so nothing is silently lost; it is only overwritten the next
                # time the user actually saves settings via update().
                logger.exception("settings.json is corrupt or unreadable; using defaults")
        retired = self.data.get("font_id")
        if isinstance(retired, str) and retired in RETIRED_FONT_IDS:
            self.data["font_id"] = RETIRED_FONT_IDS[retired]
            logger.warning("saved font %s is no longer bundled; using %s", retired, self.data["font_id"])
        self.secrets: dict[str, str] = {}
        secrets_path = root / "credentials.dpapi"
        if secrets_path.exists():
            try:
                decrypted = json.loads(protect(secrets_path.read_bytes(), decrypt=True))
                if not isinstance(decrypted, dict):
                    raise ValueError("credentials.dpapi payload must be an object")
                self.secrets = decrypted
            except (json.JSONDecodeError, ValueError, OSError, UnicodeDecodeError):
                # Same fail-safe as above: a corrupted blob, or one that belongs to a
                # different Windows user/machine (DPAPI is CurrentUser-scoped), must not
                # crash the Engine -- the user simply needs to re-enter API keys. The
                # ciphertext file itself is left on disk untouched.
                logger.exception("credentials.dpapi is corrupt or undecryptable; no secrets loaded")

    def key(self, name: str) -> str:
        return self.secrets.get(name) or os.environ.get(name, "")

    def snapshot(self) -> dict[str, Any]:
        with self.lock:
            return {**self.data, "configured_keys": sorted(k for k in self.KEYS if self.key(k)),
                     "available_fonts": available_fonts()}

    def update(self, changes: dict[str, Any]) -> dict[str, Any]:
        with self.lock:
            if set(changes) - {"output_dir", "encoder", "font_mode", "font_id",
                                "custom_font_path", "secrets", "delete_secrets"}:
                raise ValueError("Unknown settings")
            values = dict(self.data)
            if "output_dir" in changes:
                raw = changes["output_dir"]
                if not isinstance(raw, str) or not raw.strip():
                    raise UserFacingError("Output directory required", code="SETTINGS_OUTPUT_DIR_REQUIRED")
                output = Path(raw).expanduser().resolve()
                output.mkdir(parents=True, exist_ok=True)
                values["output_dir"] = str(output)
            if "encoder" in changes:
                if changes["encoder"] not in {"auto", "cpu"}:
                    raise ValueError("Encoder must be auto or cpu")
                values["encoder"] = changes["encoder"]
            if "font_mode" in changes or "font_id" in changes or "custom_font_path" in changes:
                font_mode = changes.get("font_mode", values["font_mode"])
                font_id = changes.get("font_id", values["font_id"])
                custom_font_path = changes.get("custom_font_path", values["custom_font_path"])
                if font_mode not in FONT_MODES:
                    raise ValueError("font_mode must be 'bundled' or 'custom'")
                if font_mode == "bundled" and font_id not in FONTS_BY_ID:
                    raise ValueError(f"Unknown font_id: {font_id!r}")
                if font_mode == "custom":
                    if not isinstance(custom_font_path, str) or not custom_font_path.strip():
                        raise UserFacingError("custom_font_path is required when font_mode is 'custom'",
                                              code="FONT_CUSTOM_NOT_CONFIGURED")
                    candidate = Path(custom_font_path)
                    if candidate.suffix.lower() not in (".ttf", ".otf") or not candidate.is_file():
                        raise UserFacingError("Custom font file not found or unsupported",
                                              code="FONT_CUSTOM_NOT_FOUND")
                values["font_mode"], values["font_id"], values["custom_font_path"] = font_mode, font_id, custom_font_path
            secrets = changes.get("secrets", {})
            if not isinstance(secrets, dict) or set(secrets) - self.KEYS:
                raise ValueError("Unknown secret key")
            if any(not isinstance(v, str) for v in secrets.values()):
                raise ValueError("Secret values must be strings")
            delete_secrets = changes.get("delete_secrets", [])
            if (not isinstance(delete_secrets, list)
                    or any(not isinstance(k, str) for k in delete_secrets)
                    or set(delete_secrets) - self.KEYS):
                raise ValueError("Unknown secret key")
            if secrets or delete_secrets:
                merged = {**self.secrets, **secrets}
                for key in delete_secrets:
                    merged.pop(key, None)
                protected = protect(json.dumps(merged).encode())
                self.root.mkdir(parents=True, exist_ok=True)
                # Ciphertext only; never written to the regular settings file.
                fd, name = tempfile.mkstemp(dir=self.root)
                try:
                    with os.fdopen(fd, "wb") as stream:
                        stream.write(protected)
                    os.replace(name, self.root / "credentials.dpapi")
                finally:
                    Path(name).unlink(missing_ok=True)
                self.secrets = merged
            atomic_json(self.path, values)
            self.data = values
            return self.snapshot()
