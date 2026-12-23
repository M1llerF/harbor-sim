"""Rebuilds a skin's prepared images (build time only, needs Pillow).

    python -m harbor_sim.gui.tools.prepare_assets [--zip "Container Game Photos.zip"] [--aid instruction_graphic.png]

For the photo skin (the pixel table is drawn in memory and needs nothing prepared).
The zip holds one zip per kind of piece. Each photo is trimmed to its visible pixels and
written at every size and angle the scene draws it (photo_assets.asset_requests()), once per
display scale in SCALES, because tkinter's PhotoImage can neither scale by fractions nor rotate
at runtime. Boards and the pieces on them are turned by quarter turns, ships and their cargo by
the 24 headings. The player-aid card comes from instruction_graphic.png, plus a darkened,
greyed copy that the window cuts into the panels of unavailable actions (Tk has no alpha
blending). Output:
assets/s<percent>/<asset>[-a<angle>]-<w>x<h>.png, where w x h is the unturned size in table
units and the angle is clockwise in degrees."""

from __future__ import annotations

import argparse
import io
import shutil
import zipfile
from pathlib import Path

from PIL import Image, ImageEnhance

from ...components import COLORS, PLAYER_COLORS
from ..assets_index import ASSETS_DIR, SCALES, asset_file
from ..photo_assets import AID_ASSET, AID_DIM_ASSET, asset_requests
from ..skins import PHOTO

PHOTO_COLORS = PHOTO.piece_names

HOME = Path(__file__).resolve().parents[3]  # the folder above harbor_sim/
DEFAULT_ZIP = HOME / "Container Game Photos.zip"
DEFAULT_AID = HOME / "instruction_graphic.png"


def sources() -> dict[str, str]:
    """The photo's file name in the zip, by asset name."""
    names = {
        "offshore-island": "offshore_island_photo.png",
        "container-island": "container_island_photo.png",
        "warehouse": "warehouse_photo.png",
        "bid-marker": "bid_origin_marker_photo.png",
        "auction-token": "bidding_token_photo.png",
        "bill-01": "denomination_01_photo.png",
        "bill-10": "denomination_10_photo.png",
    }
    for color in PLAYER_COLORS:
        names[f"board-{color.value}"] = f"{color.value}_board_photo.png"
        names[f"ship-{color.value}"] = f"ship_{color.value}_photo.png"
    for color in COLORS:
        names[f"container-{color.value}"] = f"container_{PHOTO_COLORS[color]}_photo.png"
        names[f"factory-{color.value}"] = f"factory_{PHOTO_COLORS[color]}_photo.png"
    return names


def read_photos(zip_path: Path) -> dict[str, bytes]:
    """Every PNG in the zip and in the zips inside it, by file name (macOS metadata skipped)."""
    photos: dict[str, bytes] = {}

    def walk(archive: zipfile.ZipFile) -> None:
        for name in archive.namelist():
            if "__MACOSX" in name or name.endswith("/"):
                continue
            data = archive.read(name)
            if name.lower().endswith(".zip"):
                walk(zipfile.ZipFile(io.BytesIO(data)))
            elif name.lower().endswith(".png"):
                photos[Path(name).name] = data

    with zipfile.ZipFile(zip_path) as archive:
        walk(archive)
    return photos


def trimmed(data: bytes) -> Image.Image:
    image = Image.open(io.BytesIO(data)).convert("RGBA")
    return image.crop(image.getchannel("A").getbbox())


def fitted(image: Image.Image, width: int, height: int) -> Image.Image:
    """The image scaled to fit inside width x height, keeping its proportions."""
    ratio = min(width / image.width, height / image.height)
    size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    return image.resize(size, Image.Resampling.LANCZOS)


def turned(image: Image.Image, angle: int) -> Image.Image:
    """The image turned clockwise by `angle` degrees, its canvas grown to hold it."""
    quarter = {90: Image.Transpose.ROTATE_270, 180: Image.Transpose.ROTATE_180, 270: Image.Transpose.ROTATE_90}
    if angle % 360 == 0:
        return image
    if angle in quarter:
        return image.transpose(quarter[angle])
    return image.rotate(-angle, resample=Image.Resampling.BICUBIC, expand=True)


def dimmed(image: Image.Image) -> Image.Image:
    """The card as an unavailable panel looks: greyed and darkened toward the table's sea."""
    grey = ImageEnhance.Color(image).enhance(0.25)
    dark = ImageEnhance.Brightness(grey).enhance(0.42)
    sea = Image.new("RGBA", image.size, (20, 45, 75, 255))
    return Image.blend(dark, sea, 0.3)


def clear_scales(out: Path) -> None:
    """Removes the scale folders (s050...) only: the art table's cache lives in a subfolder."""
    for folder in out.glob("s[0-9][0-9][0-9]"):
        shutil.rmtree(folder)


def build(zip_path: Path, aid_path: Path, out: Path = ASSETS_DIR) -> int:
    photos = read_photos(zip_path)
    names = sources()
    cards = {AID_ASSET, AID_DIM_ASSET}
    missing = sorted({names[a] for a, *_ in asset_requests() if a not in cards and names.get(a) not in photos})
    if missing:
        raise SystemExit(f"not in {zip_path.name}: {', '.join(missing)}")
    if not aid_path.is_file():
        raise SystemExit(f"no player-aid card at {aid_path}: pass --aid")
    clear_scales(out)
    sources_cache: dict[str, Image.Image] = {}
    sized: dict[tuple, Image.Image] = {}
    written = 0
    for asset, w, h, angle in sorted(asset_requests()):
        if asset not in sources_cache:
            if asset in cards:
                card = Image.open(aid_path).convert("RGBA")
                sources_cache[asset] = dimmed(card) if asset == AID_DIM_ASSET else card
            else:
                sources_cache[asset] = trimmed(photos[names[asset]])
        for scale in SCALES:
            size = max(1, round(w * scale)), max(1, round(h * scale))
            key = asset, size
            if key not in sized:
                sized[key] = fitted(sources_cache[asset], *size)
            path = asset_file(out, scale, asset, w, h, angle)
            path.parent.mkdir(parents=True, exist_ok=True)
            turned(sized[key], angle).save(path, optimize=True)
            written += 1
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--zip", type=Path, default=DEFAULT_ZIP, help="the component photo zip")
    parser.add_argument("--aid", type=Path, default=DEFAULT_AID, help="the player-aid card image")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    out = args.out or ASSETS_DIR
    count = build(args.zip, args.aid, out)
    size = sum(p.stat().st_size for folder in out.glob("s[0-9][0-9][0-9]") for p in folder.rglob("*.png"))
    print(f"wrote {count} images to {out} ({size / 2**20:.1f} MB)")


if __name__ == "__main__":
    main()
