"""A player board on the 640x360 grid: one 213x148 cell (art approved by the user 2026-12-21; cell trimmed
from 160 to 148 for the strait layout, 2026-12-21: container rows 10 -> 9 apart, apron 9 -> 7, panel 23 -> 19).

Two orientations of one layout (Geo): quay='top' for the bottom row of the table, quay='bottom' for the
top row, both facing the strait between the rows. Only the arrangement mirrors; sprites, light and text
stay upright. A bottom quay shows its harbour wall (fenders hang on it), and the left-corner landmark
stands on a short pier, since factories, not open water, are above it there.

The functional geometry is the same for every company; THEMES gives each its own place.
  water    four berths (ships 43 x 16) with fenders, bollards, mooring lines and gangways
  apron    the quay apron, joined to the yard by a service lane down each side
  harbor   five painted container compounds ($6..$2) with price boards
  road     the trunk road between the districts: factory lane -> compounds -> warehouse lane -> quay
  factory  four painted container compounds ($4..$1)
  tracks   factories down the left (one building type per product, its roof or tanks in the colour
           it makes), warehouses down the right in the company's architecture; unbuilt cells are
           staked dirt plots with a white site board (ink price)
  panel    the company panel: logo, name, loans, storage used/room (red when full), cash
Money is yellow on dark; all text is pixel text. `build` records what every element paints and
`check` reports overlaps (scenery against game pieces, roads, berths, quay fittings; pieces outside
their cells), so a layout change cannot hide one.

The parts are drawn by board_ground.py, buildings.py, landmarks.py, moorings.py and board_panel.py;
board_layout.py holds the positions and companies.py the themes. This file puts them in drawing order."""
import numpy as np
from PIL import Image
from . import layers
from .board_ground import coast, compound_floor, fences, ground, lot_container
from .board_layout import (F_COSTS, F_LOTS, F_PRICES, F_SLOTS, F_TRACK, GEO, H_LOTS, H_PRICES, H_SLOTS, LANE_L, LANE_R,
                           SHIP_X, W_COSTS, W_TRACK, H, W)
from .board_panel import panel_base, panel_values
from .buildings import factory, forecourt, plot, warehouse
from .companies import THEMES
from .container_island import Canvas
from .ground import DEEP, water
from .landmarks import PROPS, landmarks, prop
from .layers import Step
from .master import snap
from .moorings import gangway, gangway_top, moor, quay_fittings
from .offshore_bank import rect
from .ship import L as SHIP_L
from .ship import draw as draw_ship, hold_pixels

START = dict(factories=("red",), warehouses=1, factory={2: ("red",)}, harbor={}, cash=20, loans=0)
MIDGAME = dict(factories=("red", "blue", "yellow", "green"), warehouses=3,
               factory={4: ("red",), 3: ("blue", "blue", "green"), 2: ("yellow",), 1: ("red", "yellow", "green")},
               harbor={6: ("green",), 4: ("white", "red")}, cash=14, loans=1)
SHIPS = (("teal", ()), ("black", ((0, "red"), (1, "white"))))


def reserved(cv, state, ships, g):
    """Footprints that belong to the game, whether drawn yet or not."""
    zones = [("panel", rect(cv, *g.PANEL))]
    zones += [(f"factory cell {i}", rect(cv, F_TRACK[0], y0, F_TRACK[1], y1)) for i, (y0, y1) in enumerate(g.F_CELLS)]
    zones += [(f"warehouse cell {i}", rect(cv, W_TRACK[0], y0, W_TRACK[1], y1)) for i, (y0, y1) in enumerate(g.W_CELLS)]
    zones += [(f"harbor ${p}", rect(cv, x0, g.H_HEAD[0] - 1, x0 + 24, g.H_YARD[1])) for x0, p in zip(H_LOTS, H_PRICES)]
    zones += [(f"factory ${p}", rect(cv, x0, g.F_HEAD[0] - 1, x0 + 30, g.F_YARD[1])) for x0, p in zip(F_LOTS, F_PRICES)]
    b0, b1 = g.berth()
    zones += [(f"berth {i + 1}", rect(cv, sx - 1, b0, sx + SHIP_L + 2, b1)) for i, sx in enumerate(SHIP_X)]
    ly0, ly1 = g.LANES
    zones += [("roads", rect(cv, LANE_L[0], ly0, LANE_L[1], ly1) | rect(cv, LANE_R[0], ly0, LANE_R[1], ly1)
               | rect(cv, LANE_L[0], g.ROAD[0], LANE_R[1], g.ROAD[1]))]
    return zones


def check(cv, zones):
    """Overlaps: scenery may not touch the game, the roads, the quay fittings or other scenery (its shadow
    may fall on ground and roads, not on game pieces); quay fittings may not touch the game."""
    problems = []
    decor = [(n, own, sh) for n, k, own, sh in cv.log if k == "decor"]
    infra = [(n, own, sh) for n, k, own, sh in cv.log if k == "infra"]
    for n, own, sh in decor:
        for zn, z in zones:
            if (own & z).any():
                problems.append(f"{n} overlaps {zn} ({int((own & z).sum())} px)")
            elif (sh & z).any() and zn not in ("roads",) and not zn.startswith("berth"):
                problems.append(f"{n} casts shadow on {zn}")
        for m, own2, _ in infra:
            if (own & own2).any():
                problems.append(f"{n} overlaps {m}")
        for m, own2, _ in decor:
            if m != n and (own & own2).any() and n < m:
                problems.append(f"{n} overlaps {m}")
    zd = dict(zones)
    for n, k, own, _ in cv.log:                               # every game piece stays inside its own cell
        if k == "game" and (own & ~zd[n]).any():
            problems.append(f"{n} spills out of its cell ({int((own & ~zd[n]).sum())} px)")
    for n, own, _ in infra:
        for zn, z in zones:
            if zn.startswith("berth") or zn == "roads":
                continue
            if (own & z).any():
                problems.append(f"{n} overlaps {zn}")
    return problems


def steps(player, state, ships=(), quay="top"):
    """The board in drawing order. Live steps are the game's: track cells (a building or a staked plot),
    containers on the lots, the panel's numbers, and each docked ship with its gangway, holds and lines."""
    th, g = THEMES[player], GEO[quay]
    out = [Step("ground", lambda cv: ground(cv, th, g)),
           Step("coast", lambda cv: coast(cv, th, None, g), log="decor"),
           Step("quay fittings", lambda cv: quay_fittings(cv, th, g), log="infra")]
    built = state["factories"]
    for i in range(4):
        colour = built[i] if i < len(built) else None
        out.append(Step(f"factory cell {i}", lambda cv, i=i, c=colour: factory_cell(cv, th, g, i, c),
                        live=("factory", i, colour), group="factory", log="game"))
    for i in range(5):
        up = i < state["warehouses"]
        out.append(Step(f"warehouse cell {i}", lambda cv, i=i, up=up: warehouse_cell(cv, th, g, i, up),
                        live=("warehouse", i, up), group="warehouse", log="game"))
    for side, xs, prices, w, head, yard, slots in (("harbor", H_LOTS, H_PRICES, 24, g.H_HEAD, g.H_YARD, H_SLOTS),
                                                    ("factory", F_LOTS, F_PRICES, 30, g.F_HEAD, g.F_YARD, F_SLOTS)):
        for x0, price in zip(xs, prices):
            name = f"{side} ${price}"
            out.append(Step(name, lambda cv, x0=x0, w=w, head=head, yard=yard, price=price:
                            compound_floor(cv, th, x0, w, head, yard, price), log="game"))
            for k, c in enumerate(state[side].get(price, ())):
                out.append(Step(name, lambda cv, x0=x0, yard=yard, slot=slots[k], c=c: lot_container(cv, x0, yard, slot, c),
                                live=("lot", side, price, k, c), sign=True, log="game"))
    out += [Step("fence", lambda cv: fences(cv, th, g), log="decor"),
            Step("landmarks", lambda cv: landmarks(cv, th, g), log="decor"),
            Step("lamps", lambda cv: lamps(cv, th, g)),
            *(Step(f"prop {n}", lambda cv, n=n: prop(cv, th, g, n), live=("prop", n), group="props") for n in PROPS[th["name"]]),
            Step("panel", lambda cv: panel_base(cv, player, th, g), sign=True)]
    f_use = (sum(len(v) for v in state["factory"].values()), 2 * len(built))
    h_use = (sum(len(v) for v in state["harbor"].values()), state["warehouses"])
    out.append(Step("panel values", lambda cv: panel_values(cv, state["cash"], state["loans"], f_use, h_use, g),
                    live=("panel", state["cash"], state["loans"], f_use, h_use), sign=True))
    for b, (p, load) in berths(ships):
        out += berth_steps(b, SHIP_X[b], p, load, g)
    return out


def lamps(cv, th, g):
    """Lamp light on the ground: where the lanes meet the road and on the quay's two corners."""
    mid = (g.ROAD[0] + g.ROAD[1]) / 2
    for x in (41.5, 173.5):
        cv.pool(x, mid, 15, 9)
    cv.pool(13, g.AL + 3, 15, 9)
    cv.pool(191, g.AR + 5, 17, 7)


def berths(ships):
    """(berth, (player, cargo)) for docked ships: a list fills the berths from the west, a dict names them."""
    return sorted(ships.items()) if isinstance(ships, dict) else list(enumerate(ships))


def berth_steps(b, sx, player, load, g):
    """A docked ship: the gangway under it, the ship, its holds, then the mooring lines and the ramp's top."""
    group = f"berth {b}"
    out = [Step(f"gangway {sx}", lambda cv: gangway(cv, sx, g), live=("gangway", b), group=group, log="infra"),
           Step(f"ship {b}", lambda cv: draw_ship(cv, sx, g.SHIP_Y, player),
                live=("ship", b, player), group=group)]
    out += hold_steps(sx, g.SHIP_Y, load, ("hold", b), group)
    out.append(Step(f"mooring lines {sx}", lambda cv: (moor(cv, sx, g), gangway_top(cv, sx, g)),
                    live=("moorings", b), group=group, log="infra"))
    return out


def hold_steps(x, y, load, key, group=None):
    """A ship's cargo, one container per hold section, each its own piece."""
    return [Step(f"{key} hold {h}", lambda cv, h=h, c=c: cv.blit_pixels(hold_pixels(x, y, h, c), shadow=()),
                 live=(*key, h, c), group=group, sign=True) for h, c in load]


def factory_cell(cv, th, g, i, colour):
    """Factories fill their 24-row cells to the forecourt's edge; an unbuilt cell is a staked plot."""
    y0, y1 = g.F_CELLS[i]
    if colour is None:
        plot(cv, F_TRACK[0], y0, F_TRACK[1], y1, F_COSTS[i])
    else:
        forecourt(cv, th, F_TRACK[0], y0, F_TRACK[1], y1)
        factory(cv, F_TRACK[0], y0, colour, th)


def warehouse_cell(cv, th, g, i, built):
    y0, y1 = g.W_CELLS[i]
    if built:
        forecourt(cv, th, W_TRACK[0], y0, W_TRACK[1], y1)
        warehouse(cv, W_TRACK[0], y0 - 1, th)
    else:
        plot(cv, W_TRACK[0], y0, W_TRACK[1], y1, W_COSTS[i])


def build(bg, player, state, ships=(), quay="top"):
    """Every step in order on one canvas, with the overlap check's findings in `cv.problems`."""
    cv = Canvas(bg)
    cv.log = []
    layers.run(cv, steps(player, state, ships, quay))
    cv.problems = check(cv, reserved(cv, state, ships, GEO[quay]))
    return cv


def render(player="orange", state=MIDGAME, ships=SHIPS, seed=1, quay="top"):
    """The board cell at 1x on its own water, snapped to the palette."""
    bg = water(640, 360, seed=seed, pal=dict(DEEP, dark=DEEP["base"], deeper=DEEP["base"]), density=22)[..., :3].copy()
    bg = np.array(snap(Image.fromarray(bg, "RGB")).convert("RGB"))[184:184 + H, 0:W].copy()
    return snap(Image.fromarray(build(bg, player, state, ships, quay).a, "RGB"))


CELL = (W, H)
