"""Where the prepared images live: assets/s<percent>/<asset>[-a<angle>]-<w>x<h>.png (see tools/prepare_assets.py)."""

from __future__ import annotations

from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
# Display scales (screen pixels per table unit) the images are prepared at, about 8% apart;
# the window uses the largest that fits, so the table fills the window closely.
SCALES = (0.5, 0.55, 0.6, 0.65, 0.7, 0.75, 0.8, 0.875, 0.95)


def scale_dir(root: Path, scale: float) -> Path:
    return root / f"s{round(scale * 100):03d}"


def asset_file(root: Path, scale: float, asset: str, w: int, h: int, angle: int = 0) -> Path:
    """w x h is the unturned size in table units; `angle` the clockwise turn in degrees."""
    return scale_dir(root, scale) / f"{asset}{f'-a{angle:03d}' if angle else ''}-{w}x{h}.png"


def best_scale(fit: float) -> float:
    """The largest prepared scale not above `fit` (the smallest if none fits)."""
    return max((s for s in SCALES if s <= fit + 1e-6), default=SCALES[0])
