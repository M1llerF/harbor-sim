"""The table's looks ("skins") as data.

`art` (the default) is the hand-drawn pixel table: artscene.py lays it out, gui/tools/pixel/art
draws it in memory and strip.py is its control strip. It seats three or four players, so a
five-player game is shown in `photo`, the component photos, whose images are prepared on disk by
tools/prepare_assets.py. The scene names everything by game meaning (`board-orange`,
`container-red`, `ship-teal`). A skin only decides what those names look like."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..components import COLORS, Color
from .assets_index import ASSETS_DIR, asset_file


@dataclass(frozen=True)
class Skin:
    name: str
    folder: Path                          # prepared images: <folder>/s<percent>/<asset>...png (art: the table cache)
    sea: str                              # the canvas colour around the table
    piece_names: dict[Color, str] = field(default_factory=dict)  # colours as the source files name them
    built_by: str = ""                    # how to build the images when they are missing
    art: bool = False                     # drawn in memory on the 640x360 grid (no prepared images)
    max_players: int = 5

    def asset_file(self, scale: float, asset: str, w: int, h: int, angle: int = 0) -> Path:
        return asset_file(self.folder, scale, asset, w, h, angle)

    def available(self) -> bool:
        return self.art or (self.folder / "s050").is_dir()


PHOTO = Skin(
    "photo", ASSETS_DIR, sea="#2b5f8c",
    piece_names={Color.WHITE: "white", Color.GREEN: "green", Color.RED: "red", Color.BLUE: "blue_gray",
                 Color.YELLOW: "yellow"},
    built_by='python -m harbor_sim.gui.tools.prepare_assets --zip "Container Game Photos.zip"')

ART = Skin("art", ASSETS_DIR / "art", sea="#1d2030", piece_names={color: color.value for color in COLORS},
           art=True, max_players=4)

SKINS: dict[str, Skin] = {skin.name: skin for skin in (ART, PHOTO)}
DEFAULT_SKIN = "art"


def resolve(name: Optional[str] = None, players: Optional[int] = None) -> tuple[Skin, str]:
    """The skin to draw with, and a note when it is not the one asked for."""
    wanted = SKINS[name or DEFAULT_SKIN]
    if players is not None and players > wanted.max_players:
        return PHOTO, f"The {wanted.name} table seats up to {wanted.max_players} players. The photo skin is used."
    if wanted.available():
        return wanted, ""
    note = (f"The {wanted.name} skin's images are not built. The photo skin is used. Build them with:\n"
            f"    {wanted.built_by}")
    return PHOTO, note
