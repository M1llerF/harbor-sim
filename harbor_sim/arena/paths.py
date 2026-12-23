"""Where the competition lives, whether this code runs from the repo or from the frozen engine copy
(runs/competition/engine/harbor_sim)."""

from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parent.parent.parent  # the folder holding the harbor_sim package
if ENGINE_ROOT.name == "engine" and ENGINE_ROOT.parent.name == "competition":
    COMPETITION = ENGINE_ROOT.parent
else:
    COMPETITION = ENGINE_ROOT / "harbor_sim" / "runs" / "competition"
LOW_PYTHON_DIR = COMPETITION / "arena_python"
