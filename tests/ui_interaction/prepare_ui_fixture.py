"""Create only test-owned local data for the real-window interaction smoke."""
import json
import sys
from pathlib import Path

from PIL import Image
from text_audio_video.domain.jobs import Job, ManualJobRequest

root = Path(sys.argv[1]).resolve()
root.mkdir(parents=True, exist_ok=False)
Image.new("RGB", (90, 160), (45, 80, 145)).save(root / "image.png")
state = root / "state"
state.mkdir()
(state / "settings.json").write_text(json.dumps({"output_dir": str(root / "output"), "encoder": "cpu"}))
jobs = [Job(f"ui-{i}", ManualJobRequest(image=str(root / "image.png"),
    text_content="Texto de prueba. " * (200 if i < 2 else 1))).snapshot() for i in range(1000)]
(state / "queue-state.json").write_text(json.dumps(jobs), encoding="utf-8")
