"""The harbor's own life: glints on the water, the lighthouses, factories at work, and one small scene at a time
(gui/happenings.py). Every factory works in shifts with short breaks of its own. One that has just made goods is
busier for a while: its machine runs faster and its chimneys smoke more, so it still stands out.

Everything moves in whole logical pixels, in the master palette, a few steps a second. It only decorates: it reads
the drawn state and the events shown, and draws items of its own. `Ambience.place` runs after every redraw, as the
renderer clears the table, and the clock goes on, so nothing jumps. Pictures are in art/frames.py."""

from __future__ import annotations

import itertools
import random
from typing import Iterable, Iterator, NamedTuple, Optional, Sequence

import numpy as np
from PIL import Image, ImageTk

from ..events import Built, ContainersMoved
from ..zones import SUPPLY, Piece, purse
from .animate import made_in_flow
from .geometry import Point, Rect
from .happenings import Program
from .places import Places, tinted
from .pixels import photo, pixels
from .scenes import SCENES
from .sprites import Sprite
from .stage import PICTURES, STILL, Board, Seen
from .tools.pixel.art import board_layout as bl
from .tools.pixel.art import container_island as ci
from .tools.pixel.art import looks
from .tools.pixel.art import table as at
from .tools.pixel.art.buildings import price_board
from .tools.pixel.art.companies import THEMES
from .tools.pixel.art.master import MASTER
from .workings import LIGHTHOUSES, WORKINGS

TICK_MS = 110
SHIFT, BREAK = (250, 500), (60, 130)     # how long a factory works and then rests (9 ticks are a second)
OPENING = 10                       # how long a new factory waits before its first shift: its site is on show
BUSY_TICKS = 75                    # how long it is busier after its goods came out
PACE, BUSY_PACE = 4, 2             # ticks a frame of a machine shows
HALF = 180                         # the table's middle row
PUFF_LIFE = 33                     # how many ticks a puff of smoke lasts
PUFF_EVERY, BUSY_PUFF_EVERY = 33, 11     # ticks between a chimney's puffs
RISE, DRIFT = 11, 6                # how far a puff climbs and is carried east
GLINTS, GLINT_LIFE, GLINT_REST = 6, 14, 60
SHINES = {name: looks.LAMP for name in (                                    # not dark at night
    "flare_red", "embers_red", "loom_yellow", "weld_white", "lamp_black", "bank_door", "beam_n", "beam_s", "bolt", "gull_zap")}
SLOW = {"flare_red": 2, "embers_red": 4}     # how many times slower than other machines these flicker
CLEAR = (                          # who is easy to see at night, by how their pictures' names begin
    "person", "guard", "robot", "fisher", "angler", "crab", "suit", "porter", "mouse", "gull", "duck_walk", "drone", "feathers",
    "tentacle", "parcel_walk", "parcel_shut", "fin")
FOAM = {"dusk": "shallow_lt", "dawn": "shallow_lt"}     # the light on the waves then, as foam itself turns pink
OPEN_WATER = ("deep", "crest", "deep_dk")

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
BEACON = ((("y.y.y", ".www.", "y.y.y"), (".....", ".www.", ".....")) + ((),) * 34, {"y": "yellow", "w": "white"})
BEACON_PACE = 3

Factory = tuple[int, str]          # seat and colour
BELOW = "below"                    # the first word of the key of what lies below every piece


class Puff(NamedTuple):
    slot: int                      # which of the puffs in the air it is
    born: int
    x: float
    y: float
    look: str


class Shown(NamedTuple):
    """What a canvas item shows and where, so that only changes reach the canvas."""
    item: int
    image: object
    x: float
    y: float


class Ambience:
    def __init__(self, app):
        self.app = app
        self.rng = random.Random(7)
        self.clock = 0
        self.after_id: Optional[str] = None
        self.only: Optional[str] = None        # a scene to show again and again, for checking it
        self.program: Optional[Program] = None
        self.shifts: dict[Factory, tuple[int, int]] = {}   # when its shift ends, and when the next begins
        self.busy: dict[Factory, int] = {}                 # until when it is busier
        self.puffs: list[Puff] = []
        self.corners: dict[Factory, Point] = {}            # of the factories on the table as drawn
        self.signs: list[Rect] = []            # what has to stay readable: smoke passes behind it
        self.heard: set = set()
        self.pictures: dict = {}
        self.scale = 0
        self.items: dict[tuple, Shown] = {}    # by what they are. Their order is the order they lie in
        self.used: set[tuple] = set()
        self.covered: set[int] = set()         # items of still pieces that a scene is playing
        self.glints: list[list] = []           # [canvas item, born, x, y]
        self.open_water: Optional[np.ndarray] = None

    # --- the clock -------------------------------------------------------------------------------
    def start(self) -> None:
        """A new game, or life switched on again."""
        self.stop()
        session = self.app.session
        self.shifts, self.busy, self.puffs, self.heard, self.open_water = {}, {}, [], set(), None
        self.program = Program(session.config.seed, {p.index: p.color.value for p in session.committed.players}, self.only)
        self.program.next += self.clock
        if self.only and not self.program.only:
            print(f"The scene {self.only} cannot play in this game. It needs these companies: {', '.join(SCENES[self.only].needs)}.")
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
        if self._alive:
            self._smoke()
        self._show()

    def hear(self, events: Iterable, before: Sequence[Sprite]) -> tuple:
        """What to show of the table just drawn: the events, or the goods a running flow has laid out since the
        drawing before. Their factories get busy."""
        fresh = tuple(events) or made_in_flow(self.app.session.flow, before)
        self.made(fresh, self.app.drawn_state.turn)
        return fresh

    def made(self, events: Iterable, turn: int) -> None:
        """Makes the factories busy whose goods come out in these events, once a turn, so that laying out goods
        and then confirming them is one piece of work."""
        for event in events:
            if isinstance(event, Built) and event.piece is Piece.FACTORY:
                self.shifts[event.owner, event.color.value] = self.clock, self.clock + OPENING
            if isinstance(event, ContainersMoved) and event.src == SUPPLY:
                for colour, n in event.bag.items:
                    seat = event.dst.owner
                    if n and (turn, seat, colour) not in self.heard:
                        self.heard.add((turn, seat, colour))
                        self.busy[seat, colour.value] = self.clock + BUSY_TICKS

    # --- drawing ---------------------------------------------------------------------------------
    @property
    def _alive(self) -> bool:
        app = self.app
        return bool(app.lively.get() and app.drawn_state)

    def place(self) -> None:
        """After a redraw: its items are gone, so it makes new ones."""
        app = self.app
        self.items, self.glints, self.covered = {}, [], set()
        app.canvas.delete("ambient")
        if not self._alive:
            return
        if self.scale != app.renderer.scale:
            self.scale, self.pictures = int(app.renderer.scale), {}
        places = Places(app.scene, app.drawn_state)
        self.corners = {(player.index, built.value): places.factory_corner(player.index, built.value)
                        for player in app.drawn_state.players for built in player.board.factories}
        self.signs = [sign for player in app.drawn_state.players for sign in self._signs(player)]
        for _ in range(GLINTS):
            item = app.canvas.create_rectangle(0, 0, 0, 0, outline="", state="hidden", tags=("ambient",))
            self._lower(item)
            self.glints.append([item, *self._glint()])
        self._show()

    def _signs(self, player) -> Iterator[Rect]:
        """A player's company panel and the price boards on their factory plots."""
        scene, seat, built = self.app.scene, player.index, len(player.board.factories)
        yield scene.rect_of(purse(seat), self.app.drawn_state)
        ox, oy = at.CELLS[scene.cell_of[seat]]
        for (y0, y1), cost in list(zip(scene.geo(seat).F_CELLS, bl.F_COSTS))[built:]:
            yield Rect(*price_board(ox + bl.F_TRACK[0], oy + y0, ox + bl.F_TRACK[1], oy + y1, cost))

    def _lower(self, item: int) -> None:
        """Just above the backdrop, below every piece."""
        items = self.app.renderer.items
        if items and items[0]:
            self.app.canvas.tag_raise(item, items[0][0])

    def _show(self) -> None:
        if not self._alive or self.program is None:
            return
        self.used = set()
        self._water()
        self._lights()
        self._work()
        self._scene()
        for key, shown in self.items.items():
            if key not in self.used and shown.image is not None:
                self.app.canvas.itemconfigure(shown.item, state="hidden")
                self.items[key] = shown._replace(image=None)

    def _draw(self, key: tuple, image, x: float, y: float) -> None:
        """Shows a picture at a table point. The same key is the same canvas item, and lies below higher keys."""
        canvas, shown = self.app.canvas, self.items.get(key)
        self.used.add(key)
        if shown is None:
            shown = Shown(canvas.create_image(0, 0, anchor="nw", tags=("ambient",)), None, 0, 0)
            above = min((k for k in self.items if k > key), default=None)
            if key[0] == BELOW:
                self._lower(shown.item)
            elif above is not None:
                canvas.tag_lower(shown.item, self.items[above].item)
        if shown.image is not image:
            canvas.itemconfigure(shown.item, image=image, state="normal")
        if (shown.x, shown.y) != (x, y) or shown.image is None:
            canvas.coords(shown.item, *self.app.renderer.to_canvas(x, y))
        self.items[key] = Shown(shown.item, image, x, y)

    def _rests(self, key: tuple, y: float) -> bool:
        """Whether something at work stays as it is this tick: the two halves of the table take turns, as the
        canvas draws everything between two changes anew."""
        if key in self.items and self.items[key].image is not None and self.clock % 2 == (y < HALF):
            self.used.add(key)
            return True
        return False

    def relit(self) -> None:
        """The table has another look: everything shows in it from now on."""
        self.pictures = {}
        self.items = {key: shown._replace(image=None) for key, shown in self.items.items()}
        self._show()

    def _picture(self, key, rows, colours, tag=looks.SCENE, clear=False):
        """In the table's look. Who should stay `clear` to see by night is as light as at dawn, but foam always has
        the tone of the water around it."""
        if key not in self.pictures:
            look = self.app.scene.look
            day = pixels(rows, colours)
            picture = looks.apply(day, "dawn" if clear and look == "night" else look, tag)
            foam = np.all(day[..., :3] == MASTER["foam"], axis=-1)
            picture[foam, :3] = looks.tone(FOAM.get(look, "foam"), look)
            self.pictures[key] = photo(self.app.root, picture, self.scale)
        return self.pictures[key]

    # --- what moves ------------------------------------------------------------------------------
    def _lights(self) -> None:
        frames, colours = BEACON
        for x, y in LIGHTHOUSES:
            frame = (self.clock // BEACON_PACE + x * 7 + y) % len(frames)
            if frames[frame]:
                self._draw(("light", x), self._picture(("beacon", frame), frames[frame], colours, looks.LAMP), x, y)

    def _at_work(self) -> Iterator[tuple[Factory, Point, bool]]:
        """The built factories that are working now, their corners, and whether they are busy."""
        for factory, corner in self.corners.items():
            if factory not in self.shifts:                          # it starts somewhere in a shift, so no two agree
                self._new_shift(factory, self.rng.randrange(SHIFT[1]))
            stops, starts = self.shifts[factory]
            if self.clock >= starts:
                self._new_shift(factory)
            busy = self.clock < self.busy.get(factory, 0)
            if busy or not stops <= self.clock < starts:
                yield factory, corner, busy

    def _new_shift(self, factory: Factory, gone: int = 0) -> None:
        stops = self.clock + max(0, self.rng.randrange(*SHIFT) - gone)
        self.shifts[factory] = stops, stops + self.rng.randrange(*BREAK)

    def _work(self) -> None:
        """The machines of the factories at work, and the smoke in the air."""
        for (seat, colour), corner, busy in self._at_work():
            for name, dx, dy in WORKINGS[colour]:
                key = "machine", seat, name
                if name != "smoke" and not self._rests(key, corner[1]):
                    frames, colours = PICTURES[name]
                    frame = (self.clock // ((BUSY_PACE if busy else PACE) * SLOW.get(name, 1)) + seat) % len(frames)
                    self._draw(key, self._picture((name, frame), frames[frame], colours, SHINES.get(name, looks.SCENE)), corner[0] + dx, corner[1] + dy)
        for slot, born, x, y, look in self.puffs:
            key = "puff", slot
            if not self._rests(key, y):
                t = min(1.0, (self.clock - born) / PUFF_LIFE)
                size = min(int(t * len(PUFF_ROWS)), len(PUFF_ROWS) - 1)
                rows = PUFF_ROWS[size]
                left, top = x - len(rows[0]) // 2 + round(DRIFT * t * t), y - len(rows) - round(RISE * t)
                rows = self._behind(rows, left, top)
                self._draw(key, self._picture(("puff", look, rows), rows, SMOKE[look]), left, top)

    def _behind(self, rows: tuple[str, ...], left: float, top: float) -> tuple[str, ...]:
        """A puff without what a sign hides of it."""
        for sign in self.signs:
            if left < sign.x1 and top < sign.y1 and left + len(rows[0]) > sign.x0 and top + len(rows) > sign.y0:
                rows = tuple("".join("." if sign.contains(left + i + 0.5, top + j + 0.5) else ch for i, ch in enumerate(row)) for j, row in enumerate(rows))
        return rows

    def _smoke(self) -> None:
        """New puffs from the chimneys at work. The old ones drift off by themselves."""
        self.puffs = [puff for puff in self.puffs if self.clock - puff.born < PUFF_LIFE]
        for (seat, colour), (x, y), busy in self._at_work():
            for name, dx, dy in WORKINGS[colour]:
                if name == "smoke" and (self.clock + 7 * seat + dx) % (BUSY_PUFF_EVERY if busy else PUFF_EVERY) == 0:
                    slot = next(n for n in itertools.count() if all(puff.slot != n for puff in self.puffs))
                    look = THEMES[self.app.drawn_state.players[seat].color.value]["smoke"]
                    self.puffs.append(Puff(slot, self.clock, x + dx, y + dy, look))

    def _scene(self) -> None:
        state = self.app.drawn_state
        self.program.tick(self.clock, state.turn, self._board, self.app.scene.look)
        self._cover()
        for n, seen, under in self.program.cast(self.clock):
            key = BELOW if under else "scene", n
            if seen.picture == "sea_monster":
                self._deep(key, seen)
            elif seen.picture.startswith(STILL):
                self._still(key, seen)
            else:
                self._actor(key, seen)

    def _cover(self) -> None:
        """Hides the still pieces the scene plays, and shows them again when it is over."""
        scene, renderer = self.program.scene, self.app.renderer
        names = scene.plays if scene else ()
        covered = {item for sprite, items in zip(renderer.sprites, renderer.items) if sprite.style in names for item in items}
        for item in covered ^ self.covered:
            self.app.canvas.itemconfigure(item, state="hidden" if item in covered else "normal")
        self.covered = covered

    def _board(self, seat: int) -> Board:
        board = self.app.drawn_state.players[seat].board
        return Board(self.app.scene.cell_of[seat], len(board.factories), board.warehouses)

    def _actor(self, item: tuple, seen: Seen) -> None:
        frames, colours = PICTURES[seen.picture]
        rows, x, y = frames[seen.frame], seen.x, seen.y
        if seen.west:
            rows = tuple(row[::-1] for row in rows)
        if seen.cut:
            side, line = seen.cut
            if side == "below":
                rows = rows[:max(0, int(line) - y)]
            elif side == "above":
                gone = max(0, int(line) - y)
                rows, y = rows[gone:], y + gone
            elif side == "right":
                rows = tuple(row[:max(0, int(line) - x)] for row in rows)
            else:
                gone = max(0, int(line) - x)
                rows, x = tuple(row[gone:] for row in rows), x + gone
        if not rows or not rows[0]:
            return
        main, shade = self._livery(self.program.scene.seat)
        key = (seen.picture, seen.frame, seen.west, len(rows), len(rows[0]), x - seen.x, y - seen.y, main)
        self._draw(item, self._picture(key, rows, tinted(colours, main, shade), SHINES.get(seen.picture, looks.SCENE),
                                       seen.picture.startswith(CLEAR)), x, y)

    def _still(self, item: tuple, seen: Seen) -> None:
        """A still piece's own picture, moved from its place."""
        sprite = next((s for s in self.app.renderer.sprites if s.style == seen.picture), None)
        if sprite is None:
            return
        key = sprite.asset, seen.west
        if key not in self.pictures:
            own = self.app.scene.assets[sprite.asset]
            self.pictures[key] = photo(self.app.root, own[:, ::-1] if seen.west else own, self.scale)
        self._draw(item, self.pictures[key], sprite.x - sprite.w / 2 + seen.x, sprite.y - sprite.h / 2 + seen.y)

    def _livery(self, seat: Optional[int]) -> tuple[str, str]:
        if seat is None:
            return "ink", "asphalt_dk"
        colour = self.app.session.committed.players[seat].color.value
        return ("steel", "red_dk") if colour == "black" else ci.PLAYER[colour]

    def _deep(self, item: tuple, seen: Seen) -> None:
        """A dark shape under the water: it darkens open water only, so quays and shores stay above it."""
        table = self.app.scene.table.a
        if self.open_water is None:
            self.open_water = np.any([np.all(table == MASTER[c], axis=-1) for c in OPEN_WATER], axis=0)
        rows, colours = PICTURES[seen.picture]
        letters = np.array([list(row) for row in rows[seen.frame]])
        h, w = letters.shape
        x0, x1 = max(0, seen.x), min(table.shape[1], seen.x + w)
        if x0 >= x1:
            return
        part, water = letters[:, x0 - seen.x:x1 - seen.x], self.open_water[seen.y:seen.y + h, x0:x1]
        rgba = np.zeros((*part.shape, 4), np.uint8)
        for letter, name in colours.items():
            rgba[(part == letter) & water] = (*looks.tone(name, self.app.scene.look), 255)
        big = Image.fromarray(rgba, "RGBA").resize((part.shape[1] * self.scale, h * self.scale), Image.NEAREST)
        self.pictures["sea_monster"] = ImageTk.PhotoImage(big, master=self.app.root)
        self._draw(item, self.pictures["sea_monster"], x0, seen.y)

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
            canvas.itemconfigure(item, fill="#%02x%02x%02x" % looks.tone("foam" if long == 4 else "crest", self.app.scene.look), state="normal")

    def _glint(self) -> tuple[int, int, int]:
        """When and where the next glint shows."""
        return self.clock + self.rng.randrange(GLINT_REST), self.rng.randrange(4, 630), self.rng.randrange(*self.app.scene.water)
