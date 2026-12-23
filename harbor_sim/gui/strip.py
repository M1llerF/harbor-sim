"""The control strip along the bottom of the pixel table, as the window's controls.

`StripChrome` is the glue: it has the strip painted (strip_painter.py) for what there is to show
(strip_view.py), draws it as a sprite with the notes above it, and routes clicks
through the same catalog entries as the board and the keys. The log is game_log.py, the menu
game_menu.py."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

import numpy as np

from ..interact.flow_run import CardAction
from ..interact.pieces import Token
from ..state import GameState
from ..zones import SUPPLY, Piece
from .aid import availability, hotspot_entries, menu_label
from .game_log import LogPanel
from .game_menu import open_menu
from .pixels import photo, pixels
from .sheet import Hot, note
from .sprites import Layer, Sprite
from .strip_painter import ICONS, SH, SW, TOP, A, StripPainter
from .strip_view import show

STRIP_ASSET = "strip"
NOTE_ROOM = 204                                   # a note stays in the middle column, clear of the boards' cash


class StripChrome:
    """The strip in the window: paints it for the session's current view, draws it as a sprite with the note
    over it, keeps the log panel, and turns clicks into the app's entry points."""

    MESSAGE_MS = 4500

    def __init__(self, app):
        self.app = app
        self.assets: dict[str, np.ndarray] = {}
        self.painter: Optional[StripPainter] = None
        self.message_text = ""
        self._message_after: Optional[str] = None
        self._note = None                              # the note's picture, while it is on show
        self.log_panel = LogPanel(app)

    # --- the window's face (as legacy.LegacyChrome) ---------------------------------------------
    @property
    def log(self) -> LogPanel:
        return self.log_panel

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
    def paint(self, state: GameState) -> StripPainter:
        painter = StripPainter()
        show(painter, self.app, state, self.log_open)
        return painter

    # --- the window ------------------------------------------------------------------------------
    def sprites(self, state: GameState) -> list[Sprite]:
        """The strip image and the supply's pieces, as sprites for the renderer."""
        self.painter = p = self.paint(state)
        name = STRIP_ASSET
        self.assets[name] = p.rgba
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
        """After the table is drawn: the note above the strip."""
        if self.painter is not None:
            self._place_message()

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
        self.assets[name] = p.rgba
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
            self.open_log(hot.value == "turn")
            return
        if hot.command == "menu":
            self.open_menu(at)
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
            app.offer([(flow.step.text(flow, v), lambda v=v: app.flow_op("choose", v)) for v in flow.options()], at,
                      force_menu=True)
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
        catalog = app.session.catalog_ahead()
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
        """The message, or how a purchase under way goes on."""
        canvas, renderer = self.app.canvas, self.app.renderer
        canvas.delete("toast")
        words = self.message_text or self.app.going_on_text()
        if not words:
            return
        picture = note(words, NOTE_ROOM, *(() if self.message_text else ("asphalt_dk", "white")))
        self._note = photo(self.app.root, picture, renderer.grid)
        x = (SW - picture.shape[1]) // 2
        canvas.create_image(*renderer.to_canvas(x, TOP - 3 - picture.shape[0]), image=self._note, anchor="nw", tags=("toast",))

    def open_log(self, at_turn: bool = False) -> None:
        """Opens or closes the log. `at_turn`: opens it at the turn on show."""
        if at_turn:
            self.log_panel.show_turn()
        else:
            self.log_panel.toggle()
        self.refresh()

    def open_menu(self, at=None) -> None:
        """The menu, at a table point or (by its key) at the middle of the table's lower edge."""
        w, h = self.app.scene.size
        open_menu(self.app, at or (w * 0.4, h * 0.9))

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
