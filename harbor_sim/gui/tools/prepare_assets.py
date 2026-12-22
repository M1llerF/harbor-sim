"""Rebuilds a skin's prepared images (build time only; needs Pillow).

    python -m harbor_sim.gui.tools.prepare_assets [--zip "Container Game Photos.zip"] [--aid instruction_graphic.png]
    python -m harbor_sim.gui.tools.prepare_assets --skin pixel --pack asset_packs/PixelHarbor_Full

Photo skin (the default):

The zip holds one zip per kind of piece. Each photo is trimmed to its visible pixels and
written at every size and angle the scene draws it (scene.asset_requests()), once per display
scale in SCALES, because tkinter's PhotoImage can neither scale by fractions nor rotate at
runtime. Boards and the pieces on them are turned by quarter turns; ships and their cargo by
the 24 headings. The player-aid card comes from instruction_graphic.png, plus a darkened,
greyed copy that the window cuts into the panels of unavailable actions (Tk has no alpha
blending). Output:
assets/s<percent>/<asset>[-a<angle>]-<w>x<h>.png, where w x h is the unturned size in table
units and the angle is clockwise in degrees.

Pixel skin (--skin pixel): every request is drawn from the "Pixel Harbor & Ships" pack's zips
(tools/pixel/): surfaces composed on the scene's regions, pieces rendered from voxel slices, plus
the sea tile. The player-aid card and the bills are not copied: the pixel skin reads them from the
photo skin's images.
The output, gui/assets/pixel/, is git-ignored: the pack's art must not be shared."""

from __future__ import annotations

import argparse
import io
import json
import shutil
import time
import zipfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageEnhance

from ...components import COLORS, PLAYER_COLORS
from ..assets_index import ASSETS_DIR, SCALES, asset_file
from ..scene import AID_ASSET, AID_DIM_ASSET, asset_requests
from ..skins import BUILT_MARKER, PIXEL, PHOTO

PHOTO_COLORS = PHOTO.piece_names

HOME = Path(__file__).resolve().parents[3]  # the folder above harbor_sim/
DEFAULT_ZIP = HOME / "Container Game Photos.zip"
DEFAULT_AID = HOME / "instruction_graphic.png"
DEFAULT_PACK = HOME / "asset_packs" / "PixelHarbor_Full"


def sources() -> dict[str, str]:
    """Asset name -> photo file name in the zip."""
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
    """Removes the scale folders (s050...) only: other skins may live in subfolders."""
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


def build_pixel(pack_dir: Path, out: Path = PIXEL.folder) -> int:
    """Every request of the scene, drawn from the pack, at every display scale (the shared
    player-aid card and bills excepted: they are read from the photo skin's images); then the
    marker file the game checks before it uses the pixel skin."""
    from .pixel import compose, pieces
    from .pixel.palette import measure_outline, measure_shade
    from .pixel.slices import Pack

    pack = Pack(pack_dir)
    started = time.perf_counter()
    out.mkdir(parents=True, exist_ok=True)
    (out / BUILT_MARKER).unlink(missing_ok=True)
    clear_scales(out)
    written = 0
    for asset, w, h, angle in sorted(asset_requests()):
        if asset in PIXEL.shared:  # read from the photo skin's images
            continue
        for scale in SCALES:
            path = asset_file(out, scale, asset, w, h, angle)
            if asset in compose.SURFACE_ASSETS:
                save_png(compose.surface_image(pack, asset, w, h, angle, scale), path)
            else:
                save_png(pieces.asset_image(pack, asset, w, h, angle, scale), path)
            written += 1
    name, side = PIXEL.sea_tile
    for scale in SCALES:
        save_png(compose.sea_image(pack, scale), asset_file(out, scale, name, side, side))
        written += 1
    size = sum(p.stat().st_size for p in out.rglob("*.png"))
    (out / BUILT_MARKER).write_text(json.dumps({
        "pack": pack_dir.name, "images": written, "bytes": size, "seconds": round(time.perf_counter() - started, 1),
        "outline": measure_outline(pack), "shade": measure_shade(pack), "sea": compose.sea_color(pack),
    }, indent=1))
    return written


def save_png(image: Image.Image, path: Path) -> None:
    """Pixel art keeps few colours: a palette PNG, lossless up to 256 colours; beyond that (the
    soft edges of scaled art) quantised to 256 without dithering."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = np.array(image.convert("RGBA"))
    packed = data.reshape(-1, 4).copy().view(np.uint32).ravel()
    colors, index = np.unique(packed, return_inverse=True)
    if len(colors) > 256:
        image.quantize(256, method=Image.Quantize.FASTOCTREE, dither=Image.Dither.NONE).save(path, optimize=True)
        return
    table = colors.view(np.uint8).reshape(-1, 4)
    indexed = Image.fromarray(index.reshape(data.shape[:2]).astype(np.uint8), "P")
    indexed.putpalette(table[:, :3].ravel().tolist())
    indexed.save(path, optimize=True, transparency=bytes(table[:, 3].tolist()))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skin", choices=("photo", "pixel"), default="photo", help="which skin to build")
    parser.add_argument("--zip", type=Path, default=DEFAULT_ZIP, help="the component photo zip (photo skin)")
    parser.add_argument("--pack", type=Path, default=DEFAULT_PACK,
                        help="the folder with the PixelHarbor zips (pixel skin)")
    parser.add_argument("--aid", type=Path, default=DEFAULT_AID, help="the player-aid card image")
    parser.add_argument("--out", type=Path, default=None)
    args = parser.parse_args()
    if args.skin == "pixel":
        out = args.out or PIXEL.folder
        count = build_pixel(args.pack, out)
    else:
        out = args.out or ASSETS_DIR
        count = build(args.zip, args.aid, out)
    pngs = [p for p in out.rglob("*.png") if args.skin == "pixel" or PIXEL.folder not in p.parents]
    size = sum(p.stat().st_size for p in pngs)
    print(f"wrote {count} images to {out} ({size / 2**20:.1f} MB)")


if __name__ == "__main__":
    main()
