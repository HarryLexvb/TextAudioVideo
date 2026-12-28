"""Keeps the dependency direction of the Python package."""
import ast
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "src" / "text_audio_video"
FORBIDDEN = {
    "domain": {"application", "infrastructure", "media"},
    "infrastructure": {"application", "media"},
    "media": {"application"},
}


def imported_layers(path: Path) -> set[str]:
    package = ["text_audio_video", *path.relative_to(PACKAGE).parent.parts]
    layers = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
        if isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            modules = [".".join(base + ([node.module] if node.module else []))]
        elif isinstance(node, ast.Import):
            modules = [alias.name for alias in node.names]
        else:
            continue
        for module in modules:
            parts = module.split(".")
            if parts[0] == "text_audio_video" and len(parts) > 1:
                layers.add(parts[1])
    return layers


def test_lower_layers_do_not_import_higher_layers():
    violations = [
        f"{path.relative_to(PACKAGE).as_posix()} imports {target}"
        for layer, forbidden in FORBIDDEN.items()
        for path in (PACKAGE / layer).rglob("*.py")
        for target in sorted(imported_layers(path) & forbidden)
    ]
    assert violations == []


def test_image_math_is_not_used():
    """Keeps the unpatched Pillow advisory GHSA-rr9w-vmjp-9cg9 unreachable."""
    sources = [*PACKAGE.rglob("*.py"), *(PACKAGE.parents[1] / "engine").rglob("*.py")]
    assert not [p.name for p in sources if "ImageMath" in p.read_text(encoding="utf-8-sig")]
