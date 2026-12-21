"""Where the prepared images live: assets/s<percent>/<asset>[-r]-<w>x<h>.png (see tools/prepare_assets.py)."""

from __future__ import annotations

from pathlib import Path

ASSETS_DIR = Path(__file__).resolve().parent / "assets"
# Display scales (screen pixels per table unit) the images are prepared at; the window uses
# the largest that fits.
SCALES = (0.6, 0.7, 0.8, 0.9, 1.05)


def scale_dir(root: Path, scale: float) -> Path:
    return root / f"s{round(scale * 100):03d}"


def asset_file(root: Path, scale: float, asset: str, w: int, h: int, rotate: bool = False) -> Path:
    return scale_dir(root, scale) / f"{asset}{'-r' if rotate else ''}-{w}x{h}.png"


def best_scale(fit: float) -> float:
    """The largest prepared scale not above `fit` (the smallest if none fits)."""
    return max((s for s in SCALES if s <= fit + 1e-6), default=SCALES[0])
