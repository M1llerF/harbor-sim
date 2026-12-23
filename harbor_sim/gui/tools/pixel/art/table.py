"""The full table at 640x360 for a seating, with table-level water depth and an overlap check.

The strait layout (user, 2026-12-21): two rows of 148-row cells with a 36-row strait between them, every quay
facing it -- top-row boards and the Bank have their quay at the bottom, bottom-row boards and the Island on
top. The strait's upper row is the anchorage (13 places; ships at sea), its lower row the passage (the one
ship under way). The 28-row control strip is below.
Water: one calm base with sparse crests; it darkens only with distance from land (deep channels between
cells, lighter near every coast and quay), so the dark areas have a reason to be where they are."""
import numpy as np
from PIL import Image

from . import board as b3
from . import container_island as ci
from . import offshore_bank as ob
from .ground import DEEP, RNG, fbm, water
from .master import MASTER as M
from .master import snap
from . import layers
from .ship import draw as draw_ship

ROW_H, STRAIT = 148, 36
BOTTOM = ROW_H + STRAIT                                   # 184
STRIP = BOTTOM + ROW_H                                    # 332: the control strip
CELLS = {"P1": (0, 0), "bank": (213, 0), "P3": (427, 0), "P2": (0, BOTTOM), "island": (213, BOTTOM), "P4": (427, BOTTOM)}
QUAY = {"P1": "bottom", "P3": "bottom", "P2": "top", "P4": "top"}
ANCHOR_Y, PASSAGE_Y = ROW_H + 1, ROW_H + 19              # ship rows in the strait
ANCHORAGE = [8 + 48 * k for k in range(13)]              # x of the 13 places at anchor
NATURAL = {M[c] for c in ("sand", "sand_lt", "sand_dk", "sand_wet", "shallow", "shallow_lt", "foam", "grass", "grass_lt",
                          "grass_dk", "deep", "crest", "deep_dk")}


def calm_water(seed=1):
    pal = dict(DEEP, dark=DEEP["base"], deeper=DEEP["base"])
    a = water(640, 360, seed=seed, pal=pal, density=22)[..., :3].copy()
    return np.array(snap(Image.fromarray(a, "RGB")).convert("RGB"))


def coast_variety(cv, land, seed, keep_clear):
    """Natural variation along a shore: rocky stretches and wet sand where low-frequency noise says so;
    a rock goes only where every pixel under it is natural shore or water, never on built ground."""
    h, w = land.shape
    ring = land & ~ci.erode(land, 3)
    n = fbm(w, h, 34, seed)
    natural = np.zeros((h, w), bool)
    for c in NATURAL:
        natural |= np.all(cv.a == c, axis=-1)
    natural &= ~ci.dilate(keep_clear, 3)
    beach = ring & natural
    cv.paint(beach & (n < 0.36) & ~ci.erode(land, 1), "sand_wet")             # wet sand on low stretches
    rng = RNG(seed)
    pts = np.argwhere(beach & (n > 0.6))
    rng.shuffle(pts)
    placed = np.zeros((h, w), bool)
    for py, px in pts[:60]:
        spr = ci.ROCK_BIG if rng.random() < 0.55 else ci.ROCK_SMALL
        sh, sw = len(spr), len(spr[0])
        y0, x0 = py - sh // 2, px - sw // 2
        if y0 < 1 or x0 < 1 or y0 + sh + 2 >= h or x0 + sw + 2 >= w:
            continue
        box = (slice(y0, y0 + sh + 2), slice(x0, x0 + sw + 2))
        if natural[box].all() and not placed[box].any():
            cv.blit(x0, y0, spr, ci.ROCK_C)
            placed[box] = True


def box_blur(m, r):
    """Mean of a float mask over a (2r+1)^2 box, by integral image."""
    h, w = m.shape
    pad = np.pad(m, r + 1, mode="edge").cumsum(0).cumsum(1)
    k = 2 * r + 1
    return (pad[k:k + h, k:k + w] - pad[0:h, k:k + w] - pad[k:k + h, 0:w] + pad[0:h, 0:w]) / (k * k)


def depth(table, seed=1):
    """Open water darkens away from anything that is not open water: the land mask blurred twice gives a
    smooth 'nearness', and water with little land near it turns deep."""
    deep = np.array(M["deep"])
    open_water = np.zeros(table.shape[:2], bool)
    for c in ("deep", "crest", "deep_dk"):
        open_water |= np.all(table == np.array(M[c]), axis=-1)
    near = box_blur(box_blur((~open_water).astype(float), 9), 9)
    wob = fbm(640, 360, 40, seed + 5)
    dark = np.all(table == deep, axis=-1) & (near + 0.05 * (wob - 0.5) < 0.12)
    table[dark] = M["deep_dk"]
    return table


def wake(cv, x, y, heading):
    """Foam trailing a ship under way: heading +1 east (bow east), -1 west."""
    tail = x - 1 if heading > 0 else x + 43
    for k, (dx, dy) in enumerate(((0, 5), (-2, 4), (-3, 9), (-5, 3), (-6, 10), (-9, 6), (-12, 8))):
        px = tail + dx * heading
        if 0 <= px < cv.w:
            cv.a[y + dy, px] = M["foam" if k < 4 else "crest"]


EMPTY = dict(factories=(), warehouses=0, factory={}, harbor={}, cash=0, loans=0)
EMPTY_BANK = dict(lots_cargo=((), (), ()), holding={})
STRIP_RGB = (28, 30, 38)
SEA_SHIP = (3, 3)                                         # where a ship at sea sits on its own patch of water


class Table:
    """The table for one seating: its backdrop, drawn once (water, every cell's static steps, depth, the
    strip's ground), and the pieces any game state puts on it, lifted from the same steps and cached.
    seats: {'P1': player colour or None (open sea), ...}; every piece is at table coordinates."""

    def __init__(self, seats, seed=1, a=None, backs=None, tag=None):
        self.seats = {k: seats.get(k) for k in QUAY}
        self.seated = tuple(p for p in self.seats.values() if p)
        self.seed = seed
        self.cache = {}
        if a is None:
            a, backs, tag = self._draw()
        self.a, self.backs, self.tag = a, backs, tag

    def _static(self, key):
        if key == "bank":
            return bank_steps(EMPTY_BANK, (), self.seated)
        if key == "island":
            return island_steps({}, (), self.seated)
        return b3.steps(self.seats[key], EMPTY, (), QUAY[key])

    def _draw(self):
        table = calm_water(self.seed)
        backs, tag = {}, np.zeros((360, 640), np.uint8)
        for key in self.cells():
            x, y = CELLS[key]
            w = 213 if key.startswith("P") else 214
            back = layers.Backdrop.draw(table[y:y + ROW_H, x:x + w].copy(), self._static(key))
            table[y:y + ROW_H, x:x + w] = _snapped(back.a)
            tag[y:y + ROW_H, x:x + w] = back.tag
            backs[key] = back
        table = depth(table, self.seed)
        table[STRIP:360] = STRIP_RGB
        for key, back in backs.items():                  # pieces cast their shadows on the finished water
            x, y = CELLS[key]
            back.a = table[y:y + ROW_H, x:x + back.a.shape[1]].copy()
        return table, backs, tag

    def save(self, path):
        """The backdrop and what each static step painted, so a later game of this seating starts at once."""
        arrays = {"table": self.a, "tag": self.tag}
        for key, back in self.backs.items():
            for i, (m, d) in enumerate(zip(back.painted, back.shaded)):
                arrays[f"{key}/{i}"] = np.packbits(m)
                arrays[f"{key}/{i}/shaded"] = d
        np.savez_compressed(path, **arrays)

    @classmethod
    def load(cls, path, seats, seed=1):
        with np.load(path) as f:
            a, tag = f["table"], f["tag"]
            backs = {}
            for key in cls(seats, seed, a=a, backs={}).cells():
                x, y = CELLS[key]
                w = 213 if key.startswith("P") else 214
                n = sum(1 for k in f.files if k.startswith(key + "/") and k.count("/") == 1)

                def mask(name):
                    return np.unpackbits(f[name], count=ROW_H * w).reshape(ROW_H, w).astype(bool)
                backs[key] = layers.Backdrop(a[y:y + ROW_H, x:x + w].copy(), [mask(f"{key}/{i}") for i in range(n)],
                                             [f[f"{key}/{i}/shaded"] for i in range(n)],
                                             tag[y:y + ROW_H, x:x + w].copy())
        return cls(seats, seed, a=a, backs=backs, tag=tag)

    def cells(self):
        return [k for k in ("P1", "bank", "P3", "P2", "island", "P4") if k in ("bank", "island") or self.seats[k]]

    def lift(self, cell, steps):
        """(identity, piece) for every live step of a cell, in drawing order; identity names what the
        piece's pixels depend on, so equal identities are the same piece."""
        back = self.backs[cell]
        x, y = CELLS[cell]
        out = []
        for i, s in enumerate(steps):
            if s.live is None:
                continue
            ident = (cell, layers.under(steps, i), s.live)
            if ident not in self.cache:
                p = layers.lift(back, steps, i)
                self.cache[ident] = None if p is None else _snapped_piece(p.moved(x, y))
            if self.cache[ident] is not None:
                out.append((ident, self.cache[ident]))
        return out

    def board(self, seat, state, ships=()):
        return self.lift(seat, b3.steps(self.seats[seat], state, ships, QUAY[seat]))

    def bank(self, bank_state, ships=()):
        return self.lift("bank", bank_steps(bank_state, ships, self.seated))

    def island(self, cargo, ships=()):
        return self.lift("island", island_steps(cargo, ships, self.seated))

    def on_top(self, cell, key, draw):
        """A piece drawn over a cell's finished backdrop, nothing covering it (a tray's container, a chip)."""
        ident = (cell, "on top", key)
        if ident not in self.cache:
            back = self.backs[cell]
            x, y = CELLS[cell]
            p = layers.lift(back, [layers.Step("on top", draw, live=key, sign=True)], 0, after=len(back.painted))
            self.cache[ident] = None if p is None else _snapped_piece(p.moved(x, y))
        return ident, self.cache[ident]

    def at_sea(self, x, y, player, cargo=()):
        """A ship on open water at (x, y) and its holds: lifted on the patch of water under it."""
        ident = ("sea", x, y, player)
        x0, y0 = x - SEA_SHIP[0], y - SEA_SHIP[1]
        patch = self.a[y0:y0 + 22, x0:x0 + 49].copy()
        steps = [layers.Step("ship", lambda cv: draw_ship(cv, *SEA_SHIP, player),
                             live=("ship", player), group="ship")]
        steps += b3.hold_steps(*SEA_SHIP, cargo, ("hold",), "ship")
        back = layers.Backdrop(patch, [], [])
        out = []
        for i, s in enumerate(steps):
            key = (ident, s.live)
            if key not in self.cache:
                self.cache[key] = _snapped_piece(layers.lift(back, steps, i).moved(x0, y0))
            out.append((key, self.cache[key]))
        return out

    def picture(self, seats, bank_state, island_cargo, island_ships, bank_ships, at_anchor=(), under_way=None):
        """The backdrop with every piece of one state on it."""
        a = self.a.copy()
        found = []
        for key, (player, state, ships) in seats.items():
            found += self.board(key, state, ships)
        found += self.bank(bank_state, bank_ships)
        found += self.island(island_cargo, island_ships)
        for place, player, cargo in at_anchor:
            found += self.at_sea(ANCHORAGE[place], ANCHOR_Y, player, cargo)
        if under_way:
            ux, player, cargo = under_way
            cv = ci.Canvas(a)
            wake(cv, ux, PASSAGE_Y, +1)
            found += self.at_sea(ux, PASSAGE_Y, player, cargo)
        for _, p in found:
            layers.overlay(a, p)
        return a


def bank_steps(bank_state, ships, seated):
    """The Bank's steps, then the shore's natural variety (it reads the finished ground), then its ships."""
    return [*ob.steps(seated=seated, **bank_state),
            layers.Step("shore", lambda cv: coast_variety(cv, _land(cv.a), 61, _built(cv.a))),
            *ob.dock_steps(ships)]


def island_steps(cargo, ships, seated):
    ctx = {}

    def shore(cv):
        clear = _built(cv.a)
        for x, y, rows, _ in ci.QUIRKS[1:]:                   # live pieces: their ground stays free while they are away
            clear[y:y + len(rows), x:x + len(rows[0])] = True
        coast_variety(cv, ctx["land"], 62, clear)
    return [*ci.steps(dict(cargo), seated, ctx),
            layers.Step("shore", shore),
            *ci.dock_steps(ships)]


def _snapped(a):
    return np.array(snap(Image.fromarray(a, "RGB")).convert("RGB"))


def _snapped_piece(p):
    return layers.Piece(p.x, p.y, np.array(snap(Image.fromarray(p.rgba, "RGBA"))), p.tag)


def compose(seats, bank_state, island_cargo, island_ships, bank_ships, at_anchor=(), under_way=None, seed=1):
    """seats: {'P1': (player, state, ships), ...}; empty seats are open sea. at_anchor: (place, player, cargo)
    for ships at sea; under_way: (x, player, cargo) for the one ship moving along the passage, bow east."""
    t = Table({k: v[0] for k, v in seats.items()}, seed)
    return Image.fromarray(t.picture(seats, bank_state, island_cargo, island_ships, bank_ships, at_anchor, under_way), "RGB")


def _land(a):
    water_c = [M[c] for c in ("deep", "crest", "deep_dk", "shallow", "shallow_lt", "foam")]
    w = np.zeros(a.shape[:2], bool)
    for c in water_c:
        w |= np.all(a == c, axis=-1)
    return ~w


def _built(a):
    """Anything man-made: every colour that is not shore, grass or water."""
    nat = np.zeros(a.shape[:2], bool)
    for c in NATURAL:
        nat |= np.all(a == c, axis=-1)
    return ~nat


# a consistent 4-player game: P1 Kraken, P2 United Miscellany (you), P3 Saint Krill, P4 Blackreef.
# Four companies, so four ships in all: Blackreef's visits your quay, yours is at Kraken's,
# Kraken's is at the island, Saint Krill's is at anchor in the strait (it has just left the bank).
FOUR = dict(
    seats={"P1": ("purple", dict(factories=("blue", "white"), warehouses=2, factory={3: ("blue",), 1: ("white", "white")},
                                 harbor={5: ("red",)}, cash=11, loans=0), (("orange", ()),)),
           "P2": ("orange", b3.MIDGAME, (("black", ((0, "red"), (1, "white"))),)),
           "P3": ("pink", dict(factories=("green",), warehouses=2, factory={2: ("green", "green")},
                               harbor={6: ("yellow",)}, cash=23, loans=0), ()),
           "P4": ("black", dict(factories=("yellow", "red"), warehouses=1, factory={4: ("yellow",), 2: ("red",)},
                                harbor={}, cash=6, loans=2), ())},
    bank_state=dict(lots_cargo=(("red", "blue"), ("yellow",), ()),
                    holding={"orange": ("red", "red"), "black": ("yellow", "white", "green", "red", "blue")},
                    money=("purple", 5, 1)),
    island_cargo={"orange": ("red", "white", "yellow"), "purple": ("green", "green", "blue", "white", "red", "yellow",
                                                                    "green"), "black": ("white", "blue", "red", "yellow")},
    island_ships=(("purple", ((0, "blue"), (1, "red"), (2, "green"))),),
    bank_ships=(),
    at_anchor=((6, "pink", ((0, "white"),)),),
)
