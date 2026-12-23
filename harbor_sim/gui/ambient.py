"""The harbor's own life, kept quiet: mostly still, with a puff of smoke, a glint on the water, a truck or a
gull now and then. A company that has just made goods is the exception: its chimneys and machines (a conveyor,
a roof fan, pipes) run for as long as that turn is on show, so movement says who is at work.

A new movement is a row in `LOOPS` (frames of pixels and how long each shows) and its place in
workings.py; only smoke, which drifts, has code of its own.

Everything moves in whole logical pixels, in the master palette, a few steps a second, like the rest of the
pixel table. It only decorates: it reads the drawn state, moves canvas items by a pixel or draws its own, and
the pieces' places (for clicks and drags) never change. `Ambience.place` runs after every redraw, as the
renderer clears the table; the clock goes on, so nothing jumps."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import Optional

from .pixels import hex_colour, photo, pixels
from .tools.pixel.art.frames import FRAMES

TICK_MS = 110
PUFFS, PUFF_LIFE = 3, 33           # puffs in the air over a chimney, and how many ticks each lasts
RISE, DRIFT = 11, 6                # how far a puff climbs and is carried east
SMOKE_EVERY = 170                  # ticks between an idle chimney's little clouds; at work it smokes all the time
GLINTS, GLINT_LIFE, GLINT_REST = 6, 14, 60
GULL_EVERY, GULL_SPEED = 1400, 2     # about how many ticks between gulls (9 ticks are a second)

PUFF_ROWS = (                      # a light top left, b body, c shaded underside
    (".a.", "abb", ".c."),
    (".aa.", "aabb", "abbc", ".cc."),
    ("..aa..", ".aabb.", "aabbbc", ".bbbcc", "..cc.."),
    ("..aaa..", ".aaabb.", "aabbbbc", "abbbbcc", ".bbccc.", "..cc..."),
    (".aa....", "aabb...", ".bb.aa.", "....bbc", ".....c."),
    ("aa.....", ".b.....", ".....a.", "....bb.", "......."),
)
SMOKE = {"grey1": {"a": "white", "b": "grey1", "c": "grey2"}, "white": {"a": "white", "b": "grey1", "c": "grey3"},
         "asphalt": {"a": "steel", "b": "steel_dk", "c": "asphalt"}}
GULL = (("ww...ww", "..wkw..", "...w..."), ("..wkw..", ".wwwww.", "w..w..w"))
TRUCK = ("kkkkkkkk.", "kccccckwk", "kccccckwk", "kkkkkkkk.")           # seen from above, driving east
TRUCK_EVERY, TRUCK_SPEED = 900, 1      # about how many ticks between a board's trucks, and pixels a tick


def _belt(length: int, every: int, item: tuple[str, ...]) -> tuple:
    """Frames of things moving along a line: `item` repeated, a pixel further in each frame."""
    wide = [(row + "." * (every - len(row))) * (length // every + 2) for row in item]
    return tuple(tuple(row[every - k:every - k + length] for row in wide) for k in range(every))


@dataclass(frozen=True)
class Loop:
    frames: tuple                      # pictures as rows of characters; () shows nothing
    colours: dict
    ticks: int = 1                     # how long each frame shows


LOOPS = {
    "belt": Loop(_belt(12, 6, ("ww.", "dd.")), {"w": "wood_lt", "d": "wood_dk"}, 2),           # crates between the silos
    "pipe": Loop(_belt(28, 7, ("ss",)), {"s": "shallow_lt"}, 1),
    "lamp": Loop((("rr", "rr"),) * 3 + (("dd", "dd"),) * 5, {"r": "red", "d": "red_dk"}, 2),
    "fan": Loop((("b...b", "..k..", "b...b"), ("..b..", "b.k.b", "..b..")), {"b": "asphalt", "k": "ink"}, 1),
    "weld": Loop((("w.w", ".y.", "w.w"), (), (".y.", "ywy", ".y."), (), ("w.w", ".y.", "w.w")) + ((),) * 26,
                 {"w": "white", "y": "yellow"}, 1),
    "beacon": Loop((("y.y.y", ".www.", "y.y.y"), (".....", ".www.", ".....")) + ((),) * 34, {"y": "yellow", "w": "white"}, 3),
}

LOOPS |= {name: Loop(*FRAMES[name], 2) for name in ("furnace_red", "flow_blue", "loom_yellow", "grain_green", "weld_white")}


class Ambience:
    def __init__(self, app):
        self.app = app
        self.rng = random.Random(7)
        self.clock = 0
        self.after_id: Optional[str] = None
        self.pictures: dict = {}
        self.scale = 0
        self.puffs: list[list] = []            # [canvas item, seat, x, y, colour, phase, picture shown]
        self.loops: list[list] = []            # [canvas item, seat, what, phase, frame shown]
        self.trucks: dict[int, list] = {}      # seat -> [canvas item, leaves at this tick, eastward]
        self.glints: list[list] = []           # [canvas item, born, x, y]
        self.gull: Optional[tuple[int, int]] = None    # (born, y)
        self.gull_item: Optional[int] = None

    # --- the clock -------------------------------------------------------------------------------
    def start(self) -> None:
        self.stop()
        if self.app.lively.get():
            self.after_id = self.app.root.after(TICK_MS, self._tick)

    def stop(self) -> None:
        if self.after_id is not None:
            self.app.root.after_cancel(self.after_id)
            self.after_id = None

    def switched(self) -> None:
        """The menu's switch: still water, or life again."""
        self.start()
        self.app.redraw()

    def _tick(self) -> None:
        self.after_id = self.app.root.after(TICK_MS, self._tick)
        self.clock += 1
        self._show()

    # --- drawing ---------------------------------------------------------------------------------
    def place(self) -> None:
        """After a redraw: finds what can move in the new drawing and makes its items."""
        app = self.app
        self.puffs, self.loops, self.glints, self.gull_item = [], [], [], None
        app.canvas.delete("ambient")
        if not app.lively.get() or not hasattr(app.scene, "workings") or app.drawn_state is None:
            return
        if self.scale != app.renderer.scale:
            self.scale, self.pictures = int(app.renderer.scale), {}
        for seat, what, x, y, look in app.scene.workings(app.drawn_state):
            phase = x * 7 + y                                 # so that no two boards move in step
            if what == "smoke":
                for n in range(PUFFS):
                    self.puffs.append([self._item(), seat, x, y, look, n * PUFF_LIFE // PUFFS + phase, None])
            else:
                item = self._item()
                app.canvas.coords(item, *app.renderer.to_canvas(x, y))
                self.loops.append([item, seat, what, phase, None])
        items = app.renderer.items
        backdrop = items[0][0] if items and items[0] else None
        for n in range(GLINTS):
            item = app.canvas.create_rectangle(0, 0, 0, 0, outline="", state="hidden", tags=("ambient",))
            if backdrop is not None:
                app.canvas.tag_raise(item, backdrop)
            self.glints.append([item, *self._glint()])
        for seat in app.scene.cell_of:                        # on the road, under anything that stands there
            item = self._item()
            if backdrop is not None:
                app.canvas.tag_raise(item, backdrop)
            _, leaves, east = self.trucks.get(seat, (0, self.clock + self.rng.randrange(TRUCK_EVERY), True))
            self.trucks[seat] = [item, leaves, east]
        self.gull_item = self._item()
        self._show()

    def _item(self) -> int:
        return self.app.canvas.create_image(0, 0, anchor="nw", state="hidden", tags=("ambient",))

    def _show(self) -> None:
        self._smoke()
        self._work()
        self._drive()
        self._water()
        self._fly()

    def _smoke(self) -> None:
        canvas, renderer = self.app.canvas, self.app.renderer
        working = self._working()
        for puff in self.puffs:
            item, seat, x, y, colour, phase, shown = puff
            t = (self.clock + phase) % (PUFF_LIFE if seat == working else SMOKE_EVERY) / PUFF_LIFE
            if t >= 1:
                if shown is not None:
                    canvas.itemconfigure(item, state="hidden")
                    puff[-1] = None
                continue
            size = int(t * len(PUFF_ROWS))
            if shown != size:
                canvas.itemconfigure(item, image=self._picture(("puff", colour, size), PUFF_ROWS[size], SMOKE[colour]), state="normal")
                puff[-1] = size
            w, h = len(PUFF_ROWS[size][0]), len(PUFF_ROWS[size])
            canvas.coords(item, *renderer.to_canvas(x - w // 2 + round(DRIFT * t * t), y - h - round(RISE * t)))

    def _work(self) -> None:
        """The factories' looping parts and the lighthouses."""
        working = self._working()
        for part in self.loops:
            item, seat, what, phase, shown = part
            loop = LOOPS[what]
            if seat in (-1, working):
                frame = (self.clock // loop.ticks + phase) % len(loop.frames)
            elif shown is None:
                continue                                      # at rest there is nothing to see
            else:
                self.app.canvas.itemconfigure(item, state="hidden")
                part[-1] = None
                continue
            if frame != shown:
                rows = loop.frames[frame]
                if rows:
                    self.app.canvas.itemconfigure(item, image=self._picture((what, frame), rows, loop.colours), state="normal")
                else:
                    self.app.canvas.itemconfigure(item, state="hidden")
                part[-1] = frame

    def _drive(self) -> None:
        """A truck now and then along each board's road, on the right-hand lane."""
        canvas, renderer, players = self.app.canvas, self.app.renderer, self.app.session.committed.players
        for seat, truck in self.trucks.items():
            item, leaves, east = truck
            if self.clock < leaves:
                continue
            road, gone = self.app.scene.road(seat), (self.clock - leaves) * TRUCK_SPEED
            length = len(TRUCK[0])
            if gone > road.w - length:
                truck[1:] = self.clock + self.rng.randrange(TRUCK_EVERY // 2, TRUCK_EVERY * 2), not east
                canvas.itemconfigure(item, state="hidden")
                continue
            colour = players[seat].color.value
            rows = TRUCK if east else tuple(row[::-1] for row in TRUCK)
            canvas.itemconfigure(item, image=self._picture(("truck", colour, east), rows, {
                "k": "ink", "w": "white", "c": "steel" if colour == "black" else colour}), state="normal")
            canvas.coords(item, *renderer.to_canvas(road.x0 + gone if east else road.x1 - length - gone,
                                                    road.y0 + 5 if east else road.y0))

    def _working(self) -> Optional[int]:
        """The seat whose factories have just made goods."""
        recap = self.app.recap
        return recap.seat if recap is not None and any(step.parts[0] == "makes" for step in recap.steps) else None

    def _water(self) -> None:
        canvas, renderer = self.app.canvas, self.app.renderer
        for glint in self.glints:
            item, born, x, y = glint
            age = self.clock - born
            if age < 0:
                continue
            if age >= GLINT_LIFE:
                canvas.itemconfigure(item, state="hidden")
                glint[1:] = self._glint()
                continue
            long = (1, 3, 4, 3, 1)[min(4, age * 5 // GLINT_LIFE)]
            x0, y0 = renderer.to_canvas(x - long // 2 + age // 5, y)
            canvas.coords(item, x0, y0, x0 + long * self.scale, y0 + self.scale)
            canvas.itemconfigure(item, fill=hex_colour("foam" if long == 4 else "crest"), state="normal")

    def _glint(self) -> tuple[int, int, int]:
        """When and where the next glint shows."""
        return self.clock + self.rng.randrange(GLINT_REST), self.rng.randrange(4, 630), self.rng.randrange(*self.app.scene.water)

    def _fly(self) -> None:
        if self.gull is None:
            if self.rng.random() * GULL_EVERY < 1:
                self.gull = (self.clock, self.rng.randrange(self.app.scene.water[0], self.app.scene.water[1] - 8))
            return
        born, y = self.gull
        x = (self.clock - born) * GULL_SPEED - 8
        if x > 640:
            self.gull = None
            self.app.canvas.itemconfigure(self.gull_item, state="hidden")
            return
        beat = (self.clock // 3) % 2
        lift = (0, 1, 2, 1)[(self.clock // 6) % 4]
        self.app.canvas.itemconfigure(self.gull_item, image=self._picture(("gull", beat), GULL[beat], {"w": "white", "k": "ink"}),
                                      state="normal")
        self.app.canvas.coords(self.gull_item, *self.app.renderer.to_canvas(x, y - lift))

    def _picture(self, key, rows, colours):
        if key not in self.pictures:
            self.pictures[key] = photo(self.app.root, pixels(rows, colours), self.scale)
        return self.pictures[key]
