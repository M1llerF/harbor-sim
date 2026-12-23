"""The player-aid card as an input method, under the human's board as on the real table.

`AID_HOTSPOTS` is data: rectangles in the card image's own 0..1 coordinates (read off
instruction_graphic.png, 1774 x 887 pixels), each naming the `CardAction` it starts. A hotspot
may narrow its action to some options of the flow's first choice (`pick`): the Build panel's
line A is a factory and line B a warehouse; the Container Island and Opponent's Harbor anchor
boxes are Sails to those places.

`AidCard` draws what the card shows about now, on top of the card image:
- the panels of unavailable actions dimmed (a darkened copy of the card, prepared by
  prepare_assets.py, cut to the panel: Tk has no alpha), with the reason on hover;
- the TURN STEPS banner's current stage outlined;
- the actions used this turn ("1 of 2") beside the card, and the human's scoring card left of it;
- an End turn button in the card's empty strip.
What a click does comes from the ActionCatalog (`hotspot_entries`), the same as board clicks
and drags."""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from typing import Any, Callable, Optional

from .. import components as C
from ..interact import describe
from ..interact.catalog import ActionCatalog, Availability, Entry
from ..interact.flow_run import CardAction
from ..state import GameState, Location, Stage
from ..zones import Piece
from .geometry import Rect
from .photo_assets import AID_DIM_ASSET
from .photo_layout import TABLE_SCALE, piece_size
from .renderer import FAMILY, HIGHLIGHT, Renderer
from .sprites import FONT, Layer, Sprite

A = CardAction
AID_SIZE = (1774, 887)  # instruction_graphic.png


def _px(x0: float, y0: float, x1: float, y1: float) -> Rect:
    """A rectangle measured in the card image's pixels, as 0..1 coordinates."""
    w, h = AID_SIZE
    return Rect(x0 / w, y0 / h, x1 / w, y1 / h)


@dataclass(frozen=True)
class Hotspot:
    name: str
    rect: Rect                                     # 0..1 on the card image
    action: CardAction
    pick: Optional[Callable[[Any], bool]] = None   # the options of the flow's first choice it stands for
    none: str = ""                                 # why it is dimmed when no option fits `pick`


def _to(location: Location) -> Callable[[Any], bool]:
    return lambda zone: getattr(zone, "key", None) is location


AID_HOTSPOTS: tuple[Hotspot, ...] = (
    Hotspot("Build A: a factory", _px(13, 123, 265, 380), A.BUILD, lambda v: v is not Piece.WAREHOUSE,
            "no factory you can build and afford"),
    Hotspot("Build B: a warehouse", _px(13, 380, 265, 581), A.BUILD, lambda v: v is Piece.WAREHOUSE,
            "no warehouse you can build and afford"),
    Hotspot("Produce", _px(269, 123, 506, 581), A.PRODUCE),
    Hotspot("Factory Purchase", _px(511, 123, 750, 581), A.FACTORY_PURCHASE),
    Hotspot("Harbor Purchase", _px(755, 123, 1005, 581), A.HARBOR_PURCHASE),
    Hotspot("Sail", _px(1010, 123, 1242, 581), A.SAIL),
    Hotspot("Reprice", _px(1247, 123, 1487, 581), A.REPRICE),
    Hotspot("Call Bank", _px(1492, 123, 1762, 826), A.CALL_BANK),
    Hotspot("Request Loan", _px(20, 657, 527, 768), A.TAKE_LOAN),
    Hotspot("Repay Loan", _px(20, 768, 527, 828), A.REPAY_LOAN),
    Hotspot("Container Island: deliver", _px(561, 658, 860, 824), A.SAIL, _to(Location.CONTAINER_ISLAND),
            "you cannot sail to Container Island now"),
    Hotspot("Off-Shore Bank: load from your holding", _px(875, 658, 1159, 824), A.LOAD),
    Hotspot("Opponent's Harbor: sail there and buy", _px(1173, 658, 1466, 824), A.SAIL, _to(Location.HARBOR),
            "you cannot sail to an opponent's harbor now"),
    Hotspot("End turn", _px(340, 586, 700, 646), A.END_TURN),
)

# The TURN STEPS banner: 1 Pay loan interest, 2 Win Bank auction, 3 Take 2 actions.
TURN_STEPS = {Stage.INTEREST: _px(455, 34, 852, 106), Stage.AUCTION: _px(858, 34, 1278, 106),
              Stage.ACTIONS: _px(1284, 34, 1758, 106)}
DIM_STIPPLE_FALLBACK = "gray50"  # used only if the darkened card image is missing


def hotspot_entries(catalog: ActionCatalog, hotspot: Hotspot) -> list[Entry]:
    """What a click on the hotspot offers: its action's catalog entries, narrowed by `pick` to
    the options of the flow's first choice."""
    entries = [entry for entry in catalog.entries() if entry.action is hotspot.action]
    if hotspot.pick is None:
        return entries
    return [choice for entry in entries for choice in catalog.choices(entry)
            if choice.prefill and hotspot.pick(choice.prefill[0][1])]


def availability(catalog: ActionCatalog, by_action: dict[CardAction, Availability], hotspot: Hotspot) -> Availability:
    """The hotspot's action availability; a narrowed hotspot is also unavailable when nothing fits it."""
    found = by_action[hotspot.action]
    if found.available and hotspot.pick is not None and not hotspot_entries(catalog, hotspot):
        return Availability(False, hotspot.none)
    return found


def menu_label(entry: Entry) -> str:
    """An entry as a menu line, with its cost where the label does not say it."""
    extra = {A.PRODUCE: f" (pay the ${C.UNION_WAGE} wage)"}.get(entry.action, "")
    return entry.label + (extra if "$" not in entry.label else "")


class AidCard:
    """The card's live parts, drawn over the card image in table units (`rect`, from the scene)."""

    def __init__(self, renderer: Renderer, rect: Rect):
        self.renderer = renderer
        self.rect = rect
        self.state: dict[str, Availability] = {}   # hotspot name -> availability, as last drawn
        self._crops: dict[tuple, tk.PhotoImage] = {}

    def hotspot_rect(self, hotspot: Hotspot) -> Rect:
        return hotspot.rect.on(self.rect)

    def hotspot_at(self, x: float, y: float) -> Optional[Hotspot]:
        return next((h for h in AID_HOTSPOTS if self.hotspot_rect(h).contains(x, y)), None)

    def tooltip(self, hotspot: Hotspot) -> str:
        found = self.state.get(hotspot.name)
        if found is None:
            return hotspot.name
        return f"{hotspot.name}: {found.reason}" if not found.available else f"{hotspot.name}: click to start"

    def sprites(self, state: GameState, human: Optional[int]) -> list[Sprite]:
        """The human's scoring card left of the aid card, and the actions used this turn to its right."""
        sprites = []
        card = self.rect
        if state.pending is not None and not state.game_over:
            used = min(state.turn_state.actions_used, C.ACTIONS_PER_TURN)
            whose = "Your" if state.current == human else f"{state.players[state.current].color.value.title()}'s"
            sprites.append(Sprite(card.x1 + 95, card.y0 + 40, 170, FONT, Layer.LABEL,
                                  text=f"{whose} actions:\n{used} of {C.ACTIONS_PER_TURN} used", font=FONT * 1.1,
                                  style="plate"))
        if human is None:
            return sprites
        box = Rect(card.x0 - 300, card.y0 + 6, card.x0 - 16, card.y0 + 168)
        sprites.append(Sprite(*box.center, round(box.w), round(box.h), Layer.FRAME, text="Your scoring card",
                              frame=True, style="caption"))
        size = piece_size(Piece.CONTAINER, TABLE_SCALE)
        step = (box.w - 16) / 5
        for k, (color, value) in enumerate(describe.scoring_card_rows(state.players[human].scoring_card)):
            x = box.x0 + 8 + step * (k + 0.5)
            sprites.append(Sprite(x, box.y0 + 46, *size, Layer.PIECE, f"container-{color.value}"))
            short = f"${C.TWO_VALUE_FULL}/{C.TWO_VALUE_PARTIAL}*" if len(value) > 3 else value
            sprites.append(Sprite(x, box.y0 + 76, round(step), FONT, Layer.LABEL, text=short, font=FONT * 1.05,
                                  style="plate"))
        sprites.append(Sprite(box.center[0], box.y0 + 128, round(box.w - 12), FONT, Layer.LABEL, font=FONT * 0.72,
                              text=f"* ${C.TWO_VALUE_FULL} with all 5 colours on your island, else "
                                   f"${C.TWO_VALUE_PARTIAL}.\nYour most common island colour scores nothing."))
        return sprites

    def draw(self, catalog: Optional[ActionCatalog], stage: Optional[Stage]) -> None:
        """Dims unavailable panels (none when there is no human seat), outlines the current turn
        step and draws the End turn button."""
        canvas = self.renderer.canvas
        canvas.delete("aid")
        self.state = {}
        if stage is not None:
            self._outline(TURN_STEPS[stage])
        if catalog is None:
            return
        by_action = catalog.by_action()
        for hotspot in AID_HOTSPOTS:
            found = availability(catalog, by_action, hotspot)
            self.state[hotspot.name] = found
            if hotspot.action is A.END_TURN:
                self._button(hotspot, found.available)
            elif not found.available:
                self._dim(hotspot)

    def _canvas_rect(self, rect01: Rect) -> tuple[float, float, float, float]:
        r = rect01.on(self.rect)
        x0, y0 = self.renderer.to_canvas(r.x0, r.y0)
        x1, y1 = self.renderer.to_canvas(r.x1, r.y1)
        return x0, y0, x1, y1

    def _outline(self, rect01: Rect) -> None:
        width = max(2, round(4 * self.renderer.scale))
        self.renderer.canvas.create_rectangle(*self._canvas_rect(rect01), outline=HIGHLIGHT, width=width,
                                              tags=("aid",))

    def _dim(self, hotspot: Hotspot) -> None:
        canvas, images = self.renderer.canvas, self.renderer.images
        card = self.rect
        dim = images.get(AID_DIM_ASSET, round(card.w), round(card.h))
        x0, y0, x1, y1 = self._canvas_rect(hotspot.rect)
        if dim is None:
            canvas.create_rectangle(x0, y0, x1, y1, fill="#0c1c2c", stipple=DIM_STIPPLE_FALLBACK, outline="",
                                    tags=("aid",))
            return
        w, h = dim.width(), dim.height()
        r = hotspot.rect
        box = (round(r.x0 * w), round(r.y0 * h), round(r.x1 * w), round(r.y1 * h))
        key = (images.scale, hotspot.name, w, h)
        if key not in self._crops:
            crop = tk.PhotoImage(master=canvas, width=box[2] - box[0], height=box[3] - box[1])
            crop.tk.call(crop, "copy", dim, "-from", *box, "-to", 0, 0)
            self._crops[key] = crop
        left, top = self.renderer.to_canvas(*card.center)
        left, top = left - w // 2, top - h // 2  # where Tk puts the centred card image's corner
        canvas.create_image(left + box[0], top + box[1], image=self._crops[key], anchor="nw", tags=("aid",))

    def _button(self, hotspot: Hotspot, enabled: bool) -> None:
        canvas = self.renderer.canvas
        x0, y0, x1, y1 = self._canvas_rect(hotspot.rect)
        pad = max(1, round(3 * self.renderer.scale))
        canvas.create_rectangle(x0 + pad, y0 + pad, x1 - pad, y1 - pad, fill="#b8432f" if enabled else "#4a5561",
                                outline="#f4e7c8" if enabled else "#6b7783", width=max(1, pad // 2 + 1),
                                tags=("aid",))
        canvas.create_text((x0 + x1) / 2, (y0 + y1) / 2, text="END TURN", fill="#ffffff" if enabled else "#a7b0b9",
                           font=(FAMILY, -max(7, round((y1 - y0) * 0.55)), "bold"), tags=("aid",))
