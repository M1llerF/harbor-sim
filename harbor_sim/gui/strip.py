"""The control strip along the bottom of the pixel table, as the window's controls.

`StripChrome` is the glue: it has the strip painted (strip_painter.py) for what there is to show
(strip_view.py), draws it as a sprite with its native text and passing messages, and routes clicks
through the same catalog entries as the board and the keys. The log is game_log.py, the menu
game_menu.py."""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass
from tkinter import font as tkfont
from typing import Callable, Optional

import numpy as np

from ..interact.flow_run import CardAction
from ..interact.pieces import Token
from ..state import GameState
from ..zones import SUPPLY, Piece
from .aid import availability, hotspot_entries, menu_label
from .game_log import LogPanel
from .game_menu import open_menu
from .pixels import hex_colour, pixels
from .sprites import Layer, Sprite
from .strip_painter import FLOW_X, ICONS, SH, SW, TEXT_SIZE, TOP, A, Hot, StripPainter
from .strip_view import show

STRIP_ASSET = "strip"
FAMILY = "Segoe UI"


class StripChrome:
    """The strip in the window: paints it for the session's current view, draws it as a sprite with its
    native text, the passing message and the log panel, and turns clicks into the app's entry points."""

    MESSAGE_MS = 4500

    def __init__(self, app):
        self.app = app
        self.assets: dict[str, np.ndarray] = {}
        self.painter: Optional[StripPainter] = None
        self.message_text = ""
        self._message_after: Optional[str] = None
        self._fonts: dict[tuple, tkfont.Font] = {}
        self.log_panel = LogPanel(app)

    # --- the window's face (as legacy.LegacyChrome) ---------------------------------------------
    @property
    def log(self) -> tk.Text:
        return self.log_panel.text

    @property
    def log_open(self) -> bool:
        return self.log_panel.open

    def start(self, scene) -> None:
        self.message("")

    def draw(self, catalog, stage) -> None:
        """Nothing after drawing: the strip's buttons were painted with what is possible."""

    def paused_changed(self) -> None:
        self.refresh()

    # --- painting --------------------------------------------------------------------------------
    def measure(self, label: str, size: float) -> float:
        """A native label's width in logical pixels."""
        return self._font(size, 1).measure(label)

    def _font(self, size: float, scale: int) -> tkfont.Font:
        key = (size, scale)
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(root=self.app.root, family=FAMILY, size=-max(6, round(size * scale)),
                                           weight="bold")
        return self._fonts[key]

    def paint(self, state: GameState) -> StripPainter:
        painter = StripPainter(lambda s, size: self._font(size, 4).measure(s) / 4)
        show(painter, self.app, state, self.log_open)
        return painter

    # --- the window ------------------------------------------------------------------------------
    def sprites(self, state: GameState) -> list[Sprite]:
        """The strip image and the supply's pieces, as sprites for the renderer."""
        self.painter = p = self.paint(state)
        name = STRIP_ASSET
        self.assets[name] = np.dstack([p.a, np.full((SH, SW), 255, np.uint8)])
        self.app.renderer.images.forget(name)           # one strip image, repainted
        sprites = [Sprite(SW / 2, TOP + SH / 2, SW, SH, Layer.SURFACE, name)]
        for piece, token, rgba, x, y in p.pieces:
            key = f"strip-{piece}"
            self.assets[key] = rgba
            h, w = rgba.shape[:2]
            sprites.append(Sprite(x + w / 2, y + h / 2, w, h, Layer.PIECE, key, token=token, zone=SUPPLY))
        if state.bank.auction_tokens and not state.game_over:      # the BANK button lends its icon to the token
            hot = next((h for h in p.hot if h.action is A.CALL_BANK), None)
            if hot is not None and hot.enabled:
                self.assets["strip-token"] = pixels(ICONS["bank"], {"k": "yellow"})
                cx = (hot.rect.x0 + hot.rect.x1) // 2
                x, y = cx - 6, hot.rect.y0 + 2
                sprites.append(Sprite(x + 6, y + 5.5, 12, 11, Layer.PIECE, "strip-token",
                                      token=Token(Piece.AUCTION_TOKEN), zone=SUPPLY))
        return sprites

    def place(self) -> None:
        """After the table is drawn: the strip's native text, the message and the log panel."""
        canvas = self.app.canvas
        renderer = self.app.renderer
        canvas.delete("strip-text")
        if self.painter is None:
            return
        scale = renderer.scale
        for x, y, label, size, colour, anchor in self.painter.native:
            cx, cy = renderer.to_canvas(x, TOP + y)
            font = self._font(size, scale)
            if anchor == "nw" and x < FLOW_X[1]:
                label = _clip(label, font, (FLOW_X[1] - 3 - x) * scale)
            canvas.create_text(cx, cy, text=label, anchor=anchor, fill=hex_colour(colour), font=font, tags=("strip-text",))
        self._place_message()
        self.log_panel.place()

    def refresh(self) -> None:
        """Repaints the strip in place (an option highlight, a typed amount) without redrawing the table."""
        app = self.app
        if app.session is None or app.drawn_state is None or not app.renderer.sprites:
            return
        index = next((k for k, s in enumerate(app.renderer.sprites) if s.asset == STRIP_ASSET), None)
        if index is None:
            return
        self.painter = p = self.paint(app.drawn_state)
        name = app.renderer.sprites[index].asset
        self.assets[name] = np.dstack([p.a, np.full((SH, SW), 255, np.uint8)])
        app.renderer.images.forget(name)
        image = app.renderer.images.get(name, SW, SH)
        for item in app.renderer.items[index]:
            app.canvas.itemconfigure(item, image=image)
        self.place()

    def hotspot_at(self, x: float, y: float) -> Optional[Hot]:
        if self.painter is None or y < TOP:
            return None
        return next((h for h in self.painter.hot if h.rect.contains(x, y)), None)

    def tooltip(self, hot: Hot) -> str:
        return hot.tip

    def click(self, hot: Hot, at) -> None:
        app = self.app
        session = app.session
        if hot.command == "log":
            self.toggle_log()
            return
        if hot.command == "menu":
            open_menu(app, at)
            return
        if hot.command == "next":
            app.next()
            return
        if hot.command == "undo":
            app.undo()
            return
        if not hot.command and hot.action is None:
            return                                   # an information area: its tip says it all
        if session.spectating:
            app.message("Watching the bots.")
            return
        if hot.action is not None:
            self._action(hot, at)
            return
        flow = session.flow
        if hot.command == "choose":
            app.flow_op("choose", hot.value)
        elif hot.command == "amount":
            options = flow.options()
            keys = app.keys
            value = int(keys.amount) if keys.amount else options[0]
            keys.amount = str(max(options[0], min(options[-1], value + hot.value)))
            app.show_keys()
        elif hot.command == "options":
            step = flow.step
            app.offer([(f"{k + 1}. {step.text(flow, v)}", lambda v=v: app.flow_op("choose", v))
                       for k, v in enumerate(flow.options())], at, force_menu=True)
        elif hot.command == "entry":
            app.start_entry(hot.value)
        elif hot.command == "entries":
            app.offer([(menu_label(e), lambda e=e: app.start_entry(e)) for e in hot.value], at, force_menu=True)
        elif hot.command == "done":
            app.done()
        elif hot.command in ("back", "cancel"):
            app.flow_op(hot.command)

    def _action(self, hot: Hot, at) -> None:
        """A toolbar button or chip: its action's entries, as the card's panels started them."""
        app = self.app
        catalog = app.session.catalog()
        actions = hot.value if isinstance(hot.value, tuple) else (hot.action,)
        rows = []
        for action in actions:
            spot = SPOTS.get(action) or _Spot(action.value, action)
            found = availability(catalog, catalog.by_action(), spot)
            if not found.available:
                if len(actions) == 1:
                    app.message(f"{action.value}: {found.reason}.")
                    return
                continue
            if action is A.END_TURN:
                app.end_turn()
                return
            rows += [(menu_label(entry), lambda e=entry: app.start_entry(e)) for entry in hotspot_entries(catalog, spot)]
        if rows:
            app.offer(rows, at)

    # --- message and log ----------------------------------------------------------------------
    def message(self, text: str) -> None:
        """A passing note over the strip: why something cannot be done, or what just happened."""
        self.message_text = text
        if self._message_after is not None:
            self.app.root.after_cancel(self._message_after)
            self._message_after = None
        if text:
            self._message_after = self.app.root.after(self.MESSAGE_MS, lambda: self.message(""))
        self._place_message()

    def _place_message(self) -> None:
        canvas, renderer = self.app.canvas, self.app.renderer
        canvas.delete("toast")
        if not self.message_text:
            return
        scale = renderer.scale
        x, y = renderer.to_canvas((FLOW_X[0] + FLOW_X[1]) / 2, TOP - 4)
        item = canvas.create_text(x, y, text=self.message_text, anchor="s", fill=hex_colour("ink"),
                                  font=self._font(TEXT_SIZE, scale), tags=("toast",),
                                  width=(FLOW_X[1] - FLOW_X[0] + 120) * scale)
        x0, y0, x1, y1 = canvas.bbox(item)
        pad = scale * 2
        plate = canvas.create_rectangle(x0 - pad * 2, y0 - pad, x1 + pad * 2, y1 + pad, fill=hex_colour("yellow"),
                                        outline=hex_colour("ink"), width=max(1, scale // 2), tags=("toast",))
        canvas.tag_lower(plate, item)

    def toggle_log(self) -> None:
        self.log_panel.open = not self.log_open
        self.refresh()
        self.log_panel.place()

    def log_clear(self) -> None:
        self.log_panel.clear()

    def log_append(self, lines: list[tuple[str, str]]) -> None:
        self.log_panel.append(lines)


@dataclass(frozen=True)
class _Spot:
    """A strip button as the aid's hotspot helpers expect one: a name and an action, nothing narrowed."""
    name: str
    action: CardAction
    pick: Optional[Callable] = None
    none: str = ""


SPOTS = {   # a button that lists its action's first choices at once (Build: each factory colour, a warehouse)
    A.BUILD: _Spot("Build", A.BUILD, lambda value: True, "nothing you can build and afford"),
}


def _clip(label: str, font: tkfont.Font, width: float) -> str:
    """The label cut with an ellipsis to fit `width` screen pixels."""
    if font.measure(label) <= width:
        return label
    while label and font.measure(label + "…") > width:
        label = label[:-1]
    return label + "…"
