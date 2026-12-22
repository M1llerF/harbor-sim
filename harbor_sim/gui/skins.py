"""The table's looks ("skins") as data: where a look's prepared images live and its colours.

The scene names everything by game meaning (`board-orange`, `container-red`, `ship-teal`); a
skin only decides what those names look like. `photo` is the component photos; `pixel` is built
from the Mati Studio "Pixel Harbor & Ships" pack, which the user owns a licence for. The pack's
art may not be shared, so the pixel images are git-ignored and built locally:

    python -m harbor_sim.gui.tools.prepare_assets --skin pixel --pack asset_packs/PixelHarbor_Full

If they are missing, `resolve` falls back to the photo skin and says how to build them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..components import COLORS, Color
from .assets_index import ASSETS_DIR, asset_file

BUILT_MARKER = "built.json"  # written last by a pixel build; its absence means "not built"


@dataclass(frozen=True)
class Skin:
    name: str
    folder: Path                          # the prepared images: <folder>/s<percent>/<asset>...png
    sea: str                              # the flat sea colour (the canvas background)
    sea_tile: Optional[tuple[str, int]] = None  # an asset tiled under the table, and its side in table units
    piece_names: dict[Color, str] = field(default_factory=dict)  # colours as the source files name them
    built_by: str = ""                    # how to build the images when they are missing
    shared: frozenset[str] = frozenset()  # assets taken as they are from `shared_from` (the aid card)
    shared_from: Optional[Path] = None
    printed: bool = True                  # the board art carries its numbers (prices, costs, storage)

    def root(self, asset: str) -> Path:
        """The folder an asset's images come from."""
        return self.shared_from if asset in self.shared and self.shared_from is not None else self.folder

    def asset_file(self, scale: float, asset: str, w: int, h: int, angle: int = 0) -> Path:
        return asset_file(self.root(asset), scale, asset, w, h, angle)

    def available(self) -> bool:
        if self.name == "photo":
            return (self.folder / "s050").is_dir()
        return (self.folder / BUILT_MARKER).is_file()


PHOTO = Skin(
    "photo", ASSETS_DIR, sea="#2b5f8c",
    piece_names={Color.WHITE: "white", Color.GREEN: "green", Color.RED: "red", Color.BLUE: "blue_gray",
                 Color.YELLOW: "yellow"},
    built_by='python -m harbor_sim.gui.tools.prepare_assets --zip "Container Game Photos.zip"')

PIXEL = Skin(
    "pixel", ASSETS_DIR / "pixel", sea="#2b63a0", sea_tile=("sea", 48),
    piece_names={color: color.value for color in COLORS},
    built_by="python -m harbor_sim.gui.tools.prepare_assets --skin pixel --pack asset_packs/PixelHarbor_Full",
    # The player-aid card is the user's own art, the same in both skins; so are the bills (money
    # shows as numbers: a bill only flies with a payment).
    shared=frozenset({"aid-card", "aid-card-dim", "bill-01", "bill-10"}), shared_from=ASSETS_DIR,
    # The boards' numbers are drawn by the scene, upright and from the state (a built track cell
    # hides its cost).
    printed=False)

SKINS: dict[str, Skin] = {skin.name: skin for skin in (PIXEL, PHOTO)}
DEFAULT_SKIN = "pixel"


def resolve(name: Optional[str] = None) -> tuple[Skin, str]:
    """The skin to draw with, and a note when it is not the one asked for."""
    wanted = SKINS[name or DEFAULT_SKIN]
    if wanted.available():
        return wanted, ""
    note = (f"The {wanted.name} skin's images are not built; using the photo skin. Build them with:\n"
            f"    {wanted.built_by}")
    return PHOTO, note
