"""Application version shared with MSBuild and installer."""
from pathlib import Path
import sys

_root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[2]))
APP_VERSION = (_root / "version.txt").read_text(encoding="utf-8").strip()
