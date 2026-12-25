"""The one pointer controller: every piece, every move, by drag or by click.

Press picks up the piece under the pointer and lights up the zones it may go to: the current
flow step's targets, or those of the flows the drag could start (`session.drag_targets`). The
piece follows the pointer. Release drops it on the zone under the pointer, or the nearest one it
may go to if that is close, through `session.drop`. An accepted drop redraws the table from the
flow's preview, so the piece snaps into its slot. A refused one slides back and the reason is shown.

A press and release without moving is a click, handed to the window (`host.click`, with the
Shift/Ctrl state): a click on the control strip or a board place, or click-to-place: click a piece
(`select`), then click where it goes, which is the same `session.drop` as a drag.

Several containers move together: dragging one of the window's selected containers (see
select.py) carries them all, and the drop is one group move (`host.drop_group`). A drag across
empty table draws a box that selects the movable containers inside it (`host.band`)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from ..interact.draft import Verdict
from ..interact.pieces import Token
from ..interact.reasons import sentence
from ..interact.session import GameSession
from ..interact.specs import tray
from ..state import GameState, Side
from ..zones import ZoneId
from .animate import Animator
from .artscene import ArtScene
from .outlines import rect_points
from .panels import Panels
from .renderer import Renderer
from .sprites import Sprite

RETURN_MS = 180
CLICK_SLOP = 4  # screen pixels the pointer may wander between press and release of a click
REACH = 1 / 45  # how far from a target a piece still lands on it, as a share of the table's width


class Host(Protocol):
    """What the controller needs from the window."""
    session: Optional[GameSession]
    scene: Optional[ArtScene]
    drawn_state: Optional[GameState]
    panels: Panels

    def refresh(self) -> None: ...

    def after_drop(self, played: int, token: Token, src: ZoneId, dst: ZoneId) -> None: ...

    def message(self, text: str) -> None: ...

    def click(self, x: float, y: float, piece: Optional[int], state: int = 0) -> None: ...

    def drop_group(self, dst: ZoneId) -> Verdict: ...

    def why_not(self, zone: ZoneId, sprite: Optional[Sprite] = None) -> str: ...

    def band(self, x0: float, y0: float, x1: float, y1: float, state: int) -> None: ...


@dataclass
class _Drag:
    token: Token
    src: ZoneId
    sprite: Sprite
    items: list[int]           # the canvas items being carried
    hidden: list[int]          # the original's items, hidden while carried
    targets: list[ZoneId]
    grab: tuple[float, float]  # pointer offset from the piece's centre, table units
    at: tuple[float, float]    # where the piece's centre is now, table units
    moved: bool = False        # the pointer left the click slop: this is a drag
    index: int = -1            # the piece's sprite index
    group: bool = False        # it carries the window's selected containers
    over: Optional[ZoneId] = None  # the target it would land on now


@dataclass(frozen=True)
class Selected:
    """A piece picked by a click, waiting for a click on where it goes."""
    token: Token
    src: ZoneId
    targets: tuple[ZoneId, ...]


class DragController:
    def __init__(self, renderer: Renderer, host: Host):
        self.renderer = renderer
        self.host = host
        self.animator = Animator(renderer)
        self.drag: Optional[_Drag] = None
        self.selected: Optional[Selected] = None
        self.pressed_at: Optional[tuple[float, float]] = None  # screen point of the press
        self.state = 0                                         # Shift/Ctrl at the press
        self.band_from: Optional[tuple[float, float]] = None   # table point where a box selection began
        canvas = renderer.canvas
        canvas.bind("<ButtonPress-1>", self.press)
        canvas.bind("<B1-Motion>", self.motion)
        canvas.bind("<ButtonRelease-1>", self.release)

    def _point(self, event) -> tuple[float, float]:
        return self.renderer.to_table(event.x, event.y)

    def press(self, event) -> None:
        self.pressed_at = None
        self.renderer.tooltip(0, 0, "")     # a hint has done its work, and what the click says may stand there
        self.host.keys.mouse = True
        if self.host.panels.dismiss(*self._point(event)):
            return                      # a menu closes, or a question waits for its answer
        self.animator.finish()
        self.renderer.canvas.focus_set()  # keys go to the table again after a click on the panel
        self.pressed_at = (event.x, event.y)
        self.state = getattr(event, "state", 0)
        x, y = self._point(event)
        index = self.renderer.sprite_at(x, y)
        session = self.host.session
        self.band_from = None
        if self.host.unanswered:
            return  # nothing moves before somebody has an answer: the click says so
        if index is None and session is not None and session.human_to_move and self.host.selection.groups:
            self.band_from = (x, y)
        if index is None or session is None or not session.human_to_move:
            return  # a click on a place, or out of turn: handled on release
        sprite = self.renderer.sprites[index]
        ship = next((k for k, other in enumerate(self.renderer.sprites) if other.token is not None and other.token == sprite.carrier
                     and other.token.owner == session.human), None)
        if ship is not None and not session.drag_targets(sprite.token, sprite.zone):
            index, sprite = ship, self.renderer.sprites[ship]      # cargo that cannot move stands for its ship
        selection = self.host.selection
        item = selection.item_at(index)
        group = item is not None and item in selection.chosen and len(selection.chosen) > 1
        targets = selection.all_targets() if group else session.drag_targets(sprite.token, sprite.zone)
        self.renderer.highlight(self._shapes(targets))
        carried = [selection.sprite_of[other] for other in selection.chosen] if group else [index]
        riders = [k for k, other in enumerate(self.renderer.sprites) if other.carrier == sprite.token]
        original = [item for k in (*carried, *riders) for item in self.renderer.items[k]]
        carried = [item for k in (*carried, *riders) for item in self.renderer.draw_sprite(self.renderer.sprites[k])]
        if not self.host.scene.stacked(sprite.zone, self.host.drawn_state):  # one piece comes off a stack
            for item in original:
                self.renderer.canvas.itemconfigure(item, state="hidden")
        self.drag = _Drag(sprite.token, sprite.zone, sprite, carried, original, targets,
                          (x - sprite.x, y - sprite.y), (sprite.x, sprite.y), index=index, group=group)

    def motion(self, event) -> None:
        if self.band_from is not None and self._wandered(event):
            self._draw_band(self._point(event))
        if self.drag is not None:
            if not self.drag.moved and self._wandered(event):
                self.drag.moved = True
                self.select(None)
            over = self._landing(*self._point(event), self.drag.targets)
            if over != self.drag.over:
                self.drag.over = over
                self.renderer.highlight(self._shapes([over] if over is not None else []), "landing", "landing")
            self._carry(self.drag, event)

    def _shapes(self, zones) -> list:
        return self.renderer.shapes.places(zones, self.host.drawn_state)

    def _landing(self, x: float, y: float, targets) -> Optional[ZoneId]:
        """The target under a point, or the nearest one within reach."""
        scene, state = self.host.scene, self.host.drawn_state
        under = next((zone for zone in scene.zones_at(x, y, state, targets) if zone in targets), None)
        if under is not None:
            return under
        near = []
        for zone, rect, _ in scene.zone_rects(state, targets):
            if zone in targets:
                near.append((max(rect.x0 - x, x - rect.x1, 0) + max(rect.y0 - y, y - rect.y1, 0), len(near), zone))
        return min(near)[2] if near and min(near)[0] <= scene.size[0] * REACH else None

    def _wandered(self, event) -> bool:
        if self.pressed_at is None:
            return True
        return max(abs(event.x - self.pressed_at[0]), abs(event.y - self.pressed_at[1])) > CLICK_SLOP

    def _carry(self, drag: _Drag, event) -> None:
        """Moves the carried piece so that it stays under the pointer where it was grabbed."""
        x, y = self._point(event)
        to = (x - drag.grab[0], y - drag.grab[1])
        s = self.renderer.scale
        for item in drag.items:
            self.renderer.canvas.move(item, (to[0] - drag.at[0]) * s, (to[1] - drag.at[1]) * s)
            self.renderer.canvas.tag_raise(item)
        drag.at = to

    def release(self, event) -> Verdict:
        drag, self.drag = self.drag, None
        pressed, self.pressed_at = self.pressed_at, None
        band, self.band_from = self.band_from, None
        self.renderer.clear_highlight("band")
        self.renderer.clear_highlight("landing")
        if pressed is None:  # a release without its press (the click that closed a popup menu)
            return Verdict(False, "")
        x, y = self._point(event)
        if drag is not None and self.host.answer_first():      # an offer came while the piece was in the hand
            self._put_back(drag)
            self.renderer.clear_highlight()
            return Verdict(False, self.host.unanswered)
        wandered = max(abs(event.x - pressed[0]), abs(event.y - pressed[1])) > CLICK_SLOP
        if drag is None or not (drag.moved or wandered):
            if drag is not None:
                self._put_back(drag)
            self.renderer.clear_highlight()
            if not wandered:
                self.host.click(x, y, drag.index if drag is not None else self.renderer.sprite_at(x, y), self.state)
            elif band is not None:  # a box drawn across empty table selects what lies inside
                self.host.band(*band, x, y, self.state)
            return Verdict(False, "")
        self.select(None)
        self._carry(drag, event)
        self.renderer.clear_highlight()
        dst = self._landing(x, y, drag.targets)
        if dst is None:                 # refused, with the reason for the place under the pointer
            trays = [tray(self.host.session.human, side) for side in Side]
            dst = next(iter(self.host.scene.zones_at(x, y, self.host.drawn_state, trays)), None)
        if dst is None or dst == drag.src:
            verdict = Verdict(False, "" if dst == drag.src else "Drop it on one of the places that light up." if drag.targets
                              else self.host.why_not(drag.src, drag.sprite))
        elif drag.group:
            return self.host.drop_group(dst)  # the window redraws, or shows why not
        else:
            played = self.host.session.moves_played
            verdict = self.host.session.drop(drag.token, drag.src, dst)
        if verdict:
            self.host.message("")
            self.host.after_drop(played, drag.token, drag.src, dst)
        else:
            self._return(drag)
            if verdict.reason:
                self.host.message(sentence(verdict.reason))
        return verdict

    def _draw_band(self, to: tuple[float, float]) -> None:
        (x0, y0), (x1, y1) = self.band_from, to
        self.renderer.highlight([rect_points(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))], "band", "band")

    def select(self, selected: Optional[Selected]) -> None:
        """Click-to-place: holds a clicked piece and lights up where it may go (None lets go)."""
        self.selected = selected
        held = selected is not None and self.host.scene is not None
        self.renderer.highlight(self._shapes(selected.targets) if held else [], "selected")

    def _put_back(self, drag: _Drag) -> None:
        for item in drag.items:
            self.renderer.canvas.delete(item)
        for item in drag.hidden:
            self.renderer.canvas.itemconfigure(item, state="normal")

    def _return(self, drag: _Drag) -> None:
        """Slides the carried piece back, then shows the original again."""
        self.animator.glide(drag.items, drag.at, (drag.sprite.x, drag.sprite.y), RETURN_MS,
                            lambda: self._put_back(drag))
