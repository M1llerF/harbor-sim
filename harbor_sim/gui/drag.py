"""The one drag-and-drop controller: every piece, every move.

Press picks up the piece under the pointer and lights up the zones it may go to: the current
flow step's targets, or those of the flows the drag could start (`session.drag_targets`); the
piece follows the pointer; release drops it on the zone under the pointer through
`session.drop`. An accepted drop redraws the table from the flow's preview, so the piece snaps
into its slot; a refused one slides back and the reason is shown."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional, Protocol

from ..interact.draft import Verdict
from ..interact.pieces import Token
from ..interact.session import GameSession
from ..state import GameState
from ..zones import ZoneId
from .animate import Animator
from .renderer import Renderer
from .scene import Sprite, TableScene, region_of

RETURN_MS = 180


class Host(Protocol):
    """What the controller needs from the window."""
    session: Optional[GameSession]
    scene: Optional[TableScene]
    drawn_state: Optional[GameState]

    def refresh(self) -> None: ...

    def after_drop(self, played: int) -> None: ...

    def message(self, text: str) -> None: ...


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


class DragController:
    def __init__(self, renderer: Renderer, host: Host):
        self.renderer = renderer
        self.host = host
        self.animator = Animator(renderer)
        self.drag: Optional[_Drag] = None
        canvas = renderer.canvas
        canvas.bind("<ButtonPress-1>", self.press)
        canvas.bind("<B1-Motion>", self.motion)
        canvas.bind("<ButtonRelease-1>", self.release)

    def _point(self, event) -> tuple[float, float]:
        canvas = self.renderer.canvas
        return self.renderer.to_table(canvas.canvasx(event.x), canvas.canvasy(event.y))

    def press(self, event) -> None:
        self.animator.finish()
        x, y = self._point(event)
        index = self.renderer.sprite_at(x, y)
        session = self.host.session
        if index is None or session is None:
            return
        if not session.human_to_move:
            self.host.message("Watching the bots." if session.spectating else "Wait for your turn.")
            return
        sprite = self.renderer.sprites[index]
        targets = session.drag_targets(sprite.token, sprite.zone)
        rects = [rect for zone, rect, _ in self.host.scene.zone_rects(self.host.drawn_state, targets)
                 if zone in targets]
        self.renderer.highlight(rects)
        riders = [k for k, other in enumerate(self.renderer.sprites) if other.carrier == sprite.token]
        original = [item for k in (index, *riders) for item in self.renderer.items[k]]
        carried = [item for k in (index, *riders) for item in self.renderer.draw_sprite(self.renderer.sprites[k])]
        if not region_of(sprite.zone, self.host.drawn_state).stacked:  # one piece comes off a stack
            for item in original:
                self.renderer.canvas.itemconfigure(item, state="hidden")
        self.drag = _Drag(sprite.token, sprite.zone, sprite, carried, original, targets,
                          (x - sprite.x, y - sprite.y), (sprite.x, sprite.y))
        if not targets:
            self.host.message("That piece cannot move now.")

    def motion(self, event) -> None:
        if self.drag is not None:
            self._carry(self.drag, event)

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
        if drag is None:
            return Verdict(False, "")
        self._carry(drag, event)
        self.renderer.clear_highlight()
        x, y = self._point(event)
        zones = self.host.scene.zones_at(x, y, self.host.drawn_state, drag.targets)
        dst = next((z for z in zones if z in drag.targets), zones[0] if zones else None)
        if dst is None or dst == drag.src:
            verdict = Verdict(False, "" if dst == drag.src else "drop it on a place on the table")
        else:
            played = self.host.session.moves_played
            verdict = self.host.session.drop(drag.token, drag.src, dst)
        if verdict:
            self.host.message("")
            self.host.after_drop(played)
        else:
            self._return(drag)
            if verdict.reason:
                self.host.message(verdict.reason[0].upper() + verdict.reason[1:] + ".")
        return verdict

    def _return(self, drag: _Drag) -> None:
        """Slides the carried piece back, then shows the original again."""
        def restore() -> None:
            for item in drag.items:
                self.renderer.canvas.delete(item)
            for item in drag.hidden:
                self.renderer.canvas.itemconfigure(item, state="normal")
        self.animator.glide(drag.items, drag.at, (drag.sprite.x, drag.sprite.y), RETURN_MS, restore)
