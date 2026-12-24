"""Off-Shore Bank as one location: a 214x148 cell on the 640x360 grid, top row of the table, its quay along
the south shore facing the strait.

Zones:
  north-west HEADQUARTERS - an Art Deco limestone bank with a real footprint: a deep roof, a facade in
                         proportion, a stepped tower set back on the roof, a frieze with the name, a gold-doored portal.
  south-west CARGO DEPOT - a concrete container yard on the quay: five holding bays, each owned by a company
                         (a small colour strip at the bay head). Stored containers are the content.
  east   AUCTION EXCHANGE - limestone plaza in two groups split by a hedge: container lots I-III with their
                         money-bid tags hanging from them, then cash lots I-III with the one cargo-bid counter
                         right below them. Above it, the lighthouse garden.
  south  QUAY            - four berths in a row along the strait, as on every board.
Bids carry no words: a money tag is the leader's colour with the amount, and the cargo counter turns the
leader's colour and a line of that colour marks the cash lot bid on.
Perspective: top-down oblique, south faces visible, light from the top-left. All text is pixel text."""
import numpy as np
from PIL import Image

from ..font import draw_text, text_size
from . import container_island as ci
from .emblems import badge
from .ship import draw as draw_ship
from . import layers, looks
from .layers import Step
from .ground import DEEP, RNG, fbm, water
from .master import MASTER as M
from .master import snap

Canvas, dilate, erode, shift, ring_distance = ci.Canvas, ci.dilate, ci.erode, ci.shift, ci.ring_distance
W, H = 214, 148

# --- layout --------------------------------------------------------------------------------------
QUAY = (4, 122, 210, 129)                     # apron x0, y0, x1, y1 (edge row 128), harbour wall 129..131
SHIP_X, SHIP_Y = (24, 70, 116, 162), 131      # the berths, in line with every board's
BOLLARDS = [sx - 3 for sx in SHIP_X] + [SHIP_X[-1] + 43]
HQ_X = (6, 106)
DEPOT = (8, 54, 104, 122)                     # concrete yard x0, y0, x1, y1
BAY_W, BAY_H = 37, 17
BAY_POS = [(14 + c * 46, 58 + r * 21) for r in range(3) for c in range(2)]   # 5 bays and the crane's place
BAY_ORDER = ("orange", "purple", "teal", "pink", "black")
BAY_SLOTS = [(3 + c * 11, 2 + r * 7) for r in range(2) for c in range(3)]
COLS = (112, 144, 176)                       # exchange columns, each 28 wide
COL_W = 28
LOT_TOP, LOT_FACE = (33, 47), (47, 55)       # container-lot platform: top face, front face (numeral)
LOT_TAG = (55, 65)                           # the money-bid tag hangs right under it
HEDGE_Y = (66, 70)
VAULT_TOP, VAULT_FACE = (72, 81), (81, 91)
COUNTER_TOP, COUNTER_FACE = (94, 109), (109, 118)
EXCHANGE = (108, 29, 208, 122)

def text(cv, s, x, y, color, anchor="lt", scale=1):
    tw, th = text_size(s, scale, False)
    img = Image.new("RGBA", (tw + 2, th + 2))
    draw_text(img, s, (0, 0), M[color] + (255,), scale=scale)
    if anchor[0] == "m":
        x -= tw // 2
    if anchor[1] == "m":
        y -= th // 2
    for j, i in np.argwhere(np.array(img)[..., 3] > 0):
        if 0 <= int(y) + j < cv.h and 0 <= int(x) + i < cv.w:
            cv.a[int(y) + j, int(x) + i] = M[color]
            cv.tag[int(y) + j, int(x) + i] = cv.brush


def rect(cv, x0, y0, x1, y1):
    return (cv.xx >= x0) & (cv.xx < x1) & (cv.yy >= y0) & (cv.yy < y1)


def slabs(w, h, base, joint, alt, sw, sh, seed, p_alt=0.1):
    a = np.zeros((h, w, 3), np.uint8)
    a[:] = M[base]
    rng = RNG(seed)
    for r, y0 in enumerate(range(0, h, sh)):
        off = (r % 2) * (sw // 2)
        for x0 in range(-off, w, sw):
            if rng.random() < p_alt:
                a[y0 + 1:y0 + sh, max(x0 + 1, 0):max(x0 + sw, 0)] = M[alt]
            a[y0, max(x0, 0):max(x0 + sw, 0)] = M[joint]
            if 0 <= x0 < w:
                a[y0:y0 + sh, x0] = M[joint]
    return a


def owner(player):
    """(colour, shade) marking a player: ownership and bids. Black is ink with Blackreef's red."""
    return ("ink", "red") if player == "black" else ci.PLAYER[player]


def raised(cv, x0, y0, x1, yt, yb, top, face, edge="ink"):
    """A block seen top-down oblique: top face y0..yt, south face yt..yb. Shadow and 1px outline."""
    body = rect(cv, x0, y0, x1, yb)
    cv.shade((shift(body, 2, 2) | shift(body, 1, 1)) & ~body)
    cv.paint(dilate(body, 1) & ~body, edge)
    cv.paint(rect(cv, x0, y0, x1, yt), top)
    cv.paint(rect(cv, x0, yt, x1, yb), face)


def block(cv, x0, x1, front, depth, height, elevation=0, top="sand_lt", face="sand"):
    """A building block by its footprint: front edge `front` (ground y), `depth` deep, `height` tall,
    standing `elevation` above the ground. Returns the screen rows (top, face top, face bottom)."""
    base = front - elevation
    raised(cv, x0, base - height - depth, x1, base - height, base, top, face)
    cv.paint(rect(cv, x0, base - height - depth, x1, base - height - depth + 1), "white")
    return base - height - depth, base - height, base


# --- ground --------------------------------------------------------------------------------------
def ground(cv):
    xx, yy = cv.xx, cv.yy
    n = fbm(W, H, 20, 71)
    e = (np.abs(xx - 107) / 104) ** 5 + (np.abs(yy - 66) / 62) ** 5
    land = e + 0.35 * (n - 0.5) < 1
    yard_r = rect(cv, *DEPOT)
    quay = rect(cv, *QUAY)
    hq_r = rect(cv, HQ_X[0] - 2, 9, HQ_X[1] + 2, 52)
    ex_r = rect(cv, *EXCHANGE)
    built = yard_r | hq_r | ex_r
    land |= dilate(built, 2) | quay
    land &= (yy > 5 + 3 * fbm(W, H, 10, 77)) & (yy < QUAY[3])
    dist = ring_distance(land, 12)
    wob = fbm(W, H, 14, 73)
    open_sea = ~land & (yy < QUAY[3] - 2)                     # no shallows along the quay: the berths are dredged
    cv.paint(open_sea & (dist <= 3 + 6 * wob), "shallow")
    cv.paint(open_sea & (dist <= 1 + 3 * wob), "shallow_lt")
    cv.paint(open_sea & (dist == 1) & (fbm(W, H, 4, 74) > 0.45), "foam")
    cv.paint(land, "grass")
    cv.paint(land & (fbm(W, H, 26, 75) > 0.64), "grass_lt")
    beach = land & ~erode(land, 3)
    cv.paint(beach, "sand")
    cv.paint(land & ~erode(land, 1), "sand_dk")
    edge = (dilate(built, 2) | quay) & ~erode(land, 2) & ~quay   # stone embankment where the built ground meets the sea
    cv.paint(edge, "grey3")
    cv.paint(edge & (fbm(W, H, 3, 76) > 0.55), "steel")
    con = slabs(W, H, "grey2", "grey3", "grey1", 24, 16, 5, 0.15)
    yard = yard_r & erode(land, 1)
    cv.a[yard] = con[yard]
    lime = slabs(W, H, "sand_lt", "sand", "white", 12, 8, 9, 0.0)
    walk = rect(cv, HQ_X[0] - 2, 44, EXCHANGE[0] + 1, DEPOT[1])     # along the whole front of the bank
    walk |= rect(cv, DEPOT[2], EXCHANGE[1], EXCHANGE[0] + 1, EXCHANGE[3])     # and down between the yard and the exchange
    cv.paint(land & (yy >= 44) & ~built & ~quay & ~edge, "sand")
    plaza = (ex_r | walk) & erode(land, 2)
    cv.a[plaza] = lime[plaza]
    cv.paint(plaza & ~erode(plaza, 1), "sand")
    return land


def quay(cv):
    """The south quay: a concrete apron, a white coping, the harbour wall below it with fenders on it,
    and a bollard between every two berths."""
    x0, y0, x1, y1 = QUAY
    con = slabs(W, H, "grey1", "grey2", "grey1", 16, 8, 6, 0.0)
    ap = rect(cv, x0, y0, x1, y1)
    cv.a[ap] = con[ap]
    cv.paint(rect(cv, x0, y0, x1, y0 + 1), "grey3")
    cv.paint(rect(cv, x0, y1 - 1, x1, y1), "white")
    wall = rect(cv, x0, y1, x1, y1 + 2)
    cv.shade(shift(wall, 2, 2) & ~wall & (cv.yy >= y1))
    cv.paint(wall, "grey3")
    cv.paint(rect(cv, x0, y1 + 1, x1, y1 + 2), "steel_dk")
    cv.paint(rect(cv, x0, y0, x0 + 1, y1 + 2) | rect(cv, x1 - 1, y0, x1, y1 + 2), "ink")
    for sx in SHIP_X:
        for fx in (sx + 8, sx + 20, sx + 32):
            cv.blit(fx, y1, ["kkkk", "kssk"], {"k": "ink", "s": "asphalt"}, shadow=())
    for bx in BOLLARDS:
        cv.blit(bx, y1 - 5, [".k.", "ksk", ".k."], {"k": "ink", "s": "yellow"}, shadow=((1, 1),))


def crane(cv, x0, y0):
    """A yellow gantry on rails between the quay and the spare bay, where it sets cargo down. Its hook is
    empty: every container drawn on the table is one somebody owns or can buy."""
    y0 += 3
    for lx in (x0, x0 + BAY_W - 2):                        # rails from the yard across the apron
        cv.paint(rect(cv, lx, y0 + 4, lx + 2, QUAY[3] - 2), "grey3")
        cv.paint(rect(cv, lx, y0 + 4, lx + 1, QUAY[3] - 2), "steel_dk")
        cv.paint(rect(cv, lx - 1, QUAY[3] - 2, lx + 3, QUAY[3] - 1), "ink")
    for x in range(x0 + 6, x0 + 32, 4):                    # where it sets the cargo down
        for y in (y0 + 7, y0 + BAY_H - 2):
            cv.paint(rect(cv, x, y, x + 2, y + 1), "yellow")
    for lx in (x0, x0 + BAY_W - 2):
        raised(cv, lx, y0 - 4, lx + 2, y0 - 3, y0 + BAY_H - 1, "yellow", "yellow_dk")
    raised(cv, x0 - 1, y0 - 6, x0 + BAY_W + 1, y0 - 4, y0 - 2, "yellow", "yellow_dk")


def trolley(cv, x0, y0):
    """The crane's trolley on its beam, with the empty spreader under it."""
    y0 += 3
    raised(cv, x0 + 13, y0 - 6, x0 + 23, y0 - 3, y0 - 1, "steel", "steel_dk")
    cv.paint(rect(cv, x0 + 14, y0, x0 + 15, y0 + 3) | rect(cv, x0 + 21, y0, x0 + 22, y0 + 3), "ink")
    cv.paint(rect(cv, x0 + 13, y0 + 3, x0 + 23, y0 + 4), "ink")


def hedge(cv, x0, x1, y0, y1):
    h = rect(cv, x0, y0, x1, y1)
    cv.shade(shift(h, 1, 1) & ~h)
    cv.paint(h, "green_dk")
    cv.paint(rect(cv, x0, y0, x1, y0 + 1), "green")
    cv.paint(rect(cv, x0, y1 - 1, x1, y1), "grass_dk")


# --- depot ---------------------------------------------------------------------------------------
def bay(cv, x0, y0, player, cargo):
    bay_base(cv, x0, y0, player)
    for slot, c in zip(BAY_SLOTS, cargo):
        bay_container(cv, x0, y0, slot, c)


def bay_container(cv, x0, y0, slot, colour):
    cv.blit(x0 + slot[0], y0 + slot[1], ci.CONTAINER, ci.container(colour), shadow=((1, 1),))


def bay_base(cv, x0, y0, player):
    mark, accent = owner(player)
    box = rect(cv, x0, y0, x0 + BAY_W, y0 + BAY_H)
    cv.paint(box & ~erode(box, 1), "white")
    with cv.tagged(looks.SIGN):
        cv.paint(rect(cv, x0 - 3, y0, x0, y0 + BAY_H), mark)
    if player == "black":
        cv.paint(rect(cv, x0 - 2, y0 + 1, x0 - 1, y0 + BAY_H - 1), accent)


# --- exchange ------------------------------------------------------------------------------------
def lot_slots(n):
    """Where the crates of a lot stand: up to four in two columns, more in three and ever closer together."""
    if n <= 4:
        return [(3 + k % 2 * 11, 1 + k // 2 * 7) for k in range(n)]
    rows = (n + 2) // 3
    return [(k % 3 * 9, 1 + k // 3 * 7 // (rows - 1)) for k in range(n)]


def lot_base(cv, x0, numeral):
    raised(cv, x0, LOT_TOP[0], x0 + COL_W, LOT_TOP[1], LOT_FACE[1], "grey1", "grey3")
    cv.paint(rect(cv, x0, LOT_TOP[0], x0 + COL_W, LOT_TOP[0] + 1), "white")
    text(cv, numeral, x0 + COL_W // 2, LOT_FACE[0] + 1, "ink", anchor="mt")


def lot_container(cv, x0, slot, colour):
    cv.blit(x0 + slot[0], LOT_TOP[0] + slot[1], ci.CONTAINER, ci.container(colour), shadow=((1, 1),))


def lot_tag(cv, x0, player, amount):
    """The money-bid tag hanging under a container lot: the leader's colour, badge and amount."""
    mark, accent = owner(player)
    t = rect(cv, x0 + 2, LOT_TAG[0], x0 + COL_W - 2, LOT_TAG[1])
    cv.shade(shift(t, 1, 1) & ~t)
    cv.paint(dilate(t, 1) & ~t & (cv.yy >= LOT_TAG[0]), "ink")
    cv.paint(t, mark)
    if player == "black":
        cv.paint(rect(cv, x0 + 2, LOT_TAG[1] - 1, x0 + COL_W - 2, LOT_TAG[1]), accent)
    badge(cv, x0 + 2, LOT_TAG[0], player)                       # who is bidding
    text(cv, f"${amount}", x0 + 13, LOT_TAG[0] + 2, "white" if player != "black" else "red")


def cash_base(cv, x0, numeral):
    """A cash vault without its amount and bid lines: block, numeral, dial."""
    raised(cv, x0, VAULT_TOP[0], x0 + COL_W, VAULT_TOP[1], VAULT_FACE[1], "sand_lt", "sand")
    cv.paint(rect(cv, x0, VAULT_TOP[0], x0 + COL_W, VAULT_TOP[0] + 1), "white")
    text(cv, numeral, x0 + COL_W // 2, VAULT_TOP[0] + 1, "wood", anchor="mt")
    xx, yy = cv.xx, cv.yy
    dcx, dcy = x0 + 6.5, (VAULT_FACE[0] + VAULT_FACE[1]) / 2
    r2 = (xx - dcx) ** 2 + (yy - dcy) ** 2
    cv.paint(r2 <= 4.2 ** 2, "steel_dk")
    cv.paint(r2 <= 3.0 ** 2, "steel")
    cv.paint(r2 <= 1.0, "grey1")


def cash_values(cv, x0, cash, bidder=None):
    """The vault's bid lines (yellow when idle, the bidder's colour top and bottom) and its amount plaque."""
    line = "yellow_dk" if bidder is None else owner(bidder)[0 if bidder != "black" else 1]
    cv.paint(rect(cv, x0, VAULT_FACE[0], x0 + COL_W, VAULT_FACE[0] + 1), line)
    if bidder is not None:
        cv.paint(rect(cv, x0, VAULT_FACE[1] - 1, x0 + COL_W, VAULT_FACE[1]), line)
    plq = rect(cv, x0 + 12, VAULT_FACE[0] + 1, x0 + COL_W - 1, VAULT_FACE[1])
    cv.paint(plq, "wood_dk")
    text(cv, f"${cash}", x0 + 12 + (COL_W - 13) // 2 + 1, VAULT_FACE[0] + 2, "yellow", anchor="mt")


ICONS = {"factory": ["k........",
                     "k........",
                     "kk...k...",
                     "kkk..kk..",
                     "kkkk.kkk.",
                     "kkkkkkkkk",
                     "kkkkkkkkk"],
         "harbor": ["....k....",
                    "...k.k...",
                    "....k....",
                    "..kkkkk..",
                    "....k....",
                    "k...k...k",
                    ".kkkkkkk."]}


def cargo_counter(cv, bid=None):
    """The one counter for containers bid on a cash lot, factory | harbor apart. Idle it is grey. During
    an auction the counter itself takes the leader's colour."""
    x0, x1 = COLS[0], COLS[-1] + COL_W
    if bid:
        mark, accent = owner(bid[0])
        top, face = (mark, accent) if bid[0] != "black" else ("ink", "red")
    else:
        top, face = "grey2", "grey3"
    raised(cv, x0, COUNTER_TOP[0], x1, COUNTER_TOP[1], COUNTER_FACE[1], top, face)
    mid = (x0 + x1) // 2
    for hx0, hx1 in ((x0 + 2, mid - 1), (mid + 1, x1 - 2)):
        cv.paint(rect(cv, hx0, COUNTER_TOP[0] + 1, hx1, COUNTER_TOP[1] - 1), "white")
    for kind, cx in (("factory", (x0 + mid) // 2), ("harbor", (mid + x1) // 2)):
        cv.blit(cx - 4, COUNTER_FACE[0] + 1, ICONS[kind], {"k": "white"}, shadow=())
    if bid:
        _, factory, harbor = bid
        for side, load in (("factory", factory), ("harbor", harbor)):
            for i, c in enumerate(load[:8]):
                counter_container(cv, side, i, c)


def counter_slot(side, i):
    """Top-left of container i (0..7, four a row) in the counter's factory or harbor half."""
    x0, x1 = COLS[0], COLS[-1] + COL_W
    hx0 = x0 + 3 if side == "factory" else (x0 + x1) // 2 + 2
    return hx0 + (i % 4) * 11, COUNTER_TOP[0] + 1 + (i // 4) * 7


def counter_container(cv, side, i, colour):
    cv.blit(*counter_slot(side, i), ci.CONTAINER, ci.container(colour), shadow=((1, 1),))


# --- headquarters --------------------------------------------------------------------------------
def headquarters(cv):
    """Art Deco with real depth: a long limestone block, corner piers rising above it and a stepped crown set
    back on the roof. In front, a deep portico of columns whose recess and cast shadow give the facade its
    relief. The name runs along the frieze. Nothing comes nearer than 5 px to the top of the cell."""
    x0, x1 = HQ_X
    cx = (x0 + x1) // 2
    # main block: roof 14..23, facade 23..44
    _, face_t, face_b = block(cv, x0 + 7, x1 - 7, 44, 9, 21)
    cv.paint(rect(cv, x0 + 7, face_t, x1 - 7, face_t + 9), "asphalt_dk")             # the frieze
    cv.paint(rect(cv, x0 + 7, face_t + 9, x1 - 7, face_t + 10), "yellow_dk")
    with cv.tagged(looks.LAMP):
        text(cv, "OFF-SHORE", x0 + 10, face_t + 1, "yellow")                  # a narrow gap, so the name fits
        text(cv, "BANK", x0 + 67, face_t + 1, "yellow")
    for x in range(x0 + 9, x1 - 8, 4):                                         # piers and deep windows
        if cx - 23 < x < cx + 21:                                              # none cut by the portico
            continue
        with cv.tagged(looks.WINDOW if (x // 4) % 3 else looks.SCENE):
            cv.paint(rect(cv, x, face_t + 11, x + 2, face_b - 1), "asphalt")
        cv.paint(rect(cv, x + 2, face_t + 11, x + 3, face_b - 1), "sand_dk")
    # corner piers, taller than the block, each with a lit west face and a shaded east edge
    for px0, px1 in ((x0, x0 + 7), (x1 - 7, x1)):
        t, f, bt = block(cv, px0, px1, 45, 9, 26)
        cv.paint(rect(cv, px1 - 2, f, px1, bt), "sand_dk")
        for y in range(f + 3, bt - 2, 4):
            with cv.tagged(looks.WINDOW if y % 3 else looks.SCENE):
                cv.paint(rect(cv, px0 + 2, y, px1 - 3, y + 2), "asphalt")
        with cv.tagged(looks.LAMP):
            cv.paint(rect(cv, px0 + 2, t + 2, px1 - 2, t + 4), "yellow_dk")             # lamp on top
    # stepped crown set back on the roof
    t1 = block(cv, cx - 16, cx + 17, 28, 4, 5, 9)
    t2 = block(cv, cx - 8, cx + 9, 26, 3, 4, 14)
    for tx0, tx1, (tt, tf, tb) in ((cx - 16, cx + 17, t1), (cx - 8, cx + 9, t2)):
        for x in range(tx0 + 2, tx1 - 1, 4):
            cv.paint(rect(cv, x, tf + 1, x + 1, tb), "sand_dk")
    cv.paint(rect(cv, cx, t2[0] - 3, cx + 1, t2[0]), "yellow")                          # gold finial
    # portico: entablature on columns, a dark recess behind them, the door in its depth
    px0, px1 = cx - 19, cx + 20
    pt, pf, pb = block(cv, px0, px1, 50, 3, 11)
    cv.shade(rect(cv, px1 + 1, pf, px1 + 4, pb) & ~rect(cv, px0, pt, px1, pb))       # shadow on the facade
    cv.paint(rect(cv, px0, pf, px1, pf + 2), "sand")
    cv.paint(rect(cv, px0 + 1, pf + 2, px1 - 1, pb), "asphalt_dk")
    for x in (px0 + 1, px0 + 6, px0 + 11, px1 - 14, px1 - 9, px1 - 4):              # three columns on either side
        cv.paint(rect(cv, x, pf + 2, x + 3, pb), "white")
        cv.paint(rect(cv, x + 2, pf + 2, x + 3, pb), "sand_dk")
    cv.paint(rect(cv, cx - 4, pf + 4, cx + 5, pb), "ink")
    with cv.tagged(looks.LAMP):
        cv.paint(rect(cv, cx - 3, pf + 5, cx + 4, pb), "yellow")
        cv.paint(rect(cv, cx, pf + 5, cx + 1, pb), "yellow_dk")
    cv.paint(rect(cv, cx - 5, pf + 2, cx + 6, pf + 4), "yellow_dk")                  # a gold canopy over the door
    cv.paint(rect(cv, cx - 5, pf + 2, cx + 6, pf + 3), "yellow")
    cv.paint(rect(cv, px0 - 1, pb, px1 + 1, pb + 1), "white")                          # the top step
    cv.pool(cx + .5, pb + 2, 24, 6)
    return cx


def tree(cv, tx, ty):
    cv.blit(tx - 4, ty - 6, ci.TREE, ci.TREE_C, shadow=((1, 1), (2, 1)))


# --- build ---------------------------------------------------------------------------------------
def steps(lots_cargo, holding, cash=(1, 2, 3), money=None, cargo=None, bidding=False, seated=BAY_ORDER):
    """The Bank in drawing order. money: (player, amount, lot index) for a container-lot auction. Cargo:
    (player, lot index, factory colours, harbor colours) for a cash-lot auction. Live steps: the stored,
    lot and bid containers, the money tag, the vaults' amounts and lines, the cargo counter. The counter is
    lit while somebody is bidding or choosing a bid."""
    ctx = {}
    out = [Step("ground", lambda cv: ctx.update(land=ground(cv))),
           Step("quay", quay),
           # landscaping with a job: a hedge splits the two kinds of lot, the lighthouse garden crowns the exchange
           Step("hedge", lambda cv: hedge(cv, COLS[0], COLS[-1] + COL_W, *HEDGE_Y))]
    for (x0, y0), player in zip(BAY_POS, BAY_ORDER):
        if player in seated:                                     # unseated companies: an empty bay
            out.append(Step(f"bay {player}", lambda cv, x0=x0, y0=y0, p=player: bay_base(cv, x0, y0, p)))
            for k, c in enumerate(holding.get(player, ())[:len(BAY_SLOTS)]):
                out.append(Step(f"bay {player} {k}", lambda cv, x0=x0, y0=y0, k=k, c=c: bay_container(cv, x0, y0, BAY_SLOTS[k], c),
                                live=("bay", player, k, c), sign=True))
    out += [Step("crane", lambda cv: crane(cv, *BAY_POS[5])),
            Step("trolley", lambda cv: trolley(cv, *BAY_POS[5]), live=("prop", "trolley")),
            Step("headquarters", headquarters),
            Step("trees", lambda cv: trees(cv, ctx["land"])),
            Step("lighthouse", lighthouse)]
    for i, (x0, num) in enumerate(zip(COLS, ("I", "II", "III"))):
        out.append(Step(f"lot {num}", lambda cv, x0=x0, num=num: lot_base(cv, x0, num)))
        for k, (c, slot) in enumerate(zip(lots_cargo[i], lot_slots(len(lots_cargo[i])))):
            out.append(Step(f"lot {num} {k}", lambda cv, x0=x0, slot=slot, c=c: lot_container(cv, x0, slot, c),
                            live=("lot", i, slot, c), sign=True))
        if money and money[2] == i:
            out.append(Step(f"tag {num}", lambda cv, x0=x0: lot_tag(cv, x0, money[0], money[1]),
                            live=("tag", i, money[0], money[1]), sign=True))
        out.append(Step(f"vault {num}", lambda cv, x0=x0, num=num: cash_base(cv, x0, num)))
        bidder = cargo[0] if cargo and cargo[1] == i else None
        out.append(Step(f"vault {num} values", lambda cv, x0=x0, i=i, b=bidder: cash_values(cv, x0, cash[i], b),
                        live=("cash", i, cash[i], bidder), sign=True))
    leader = cargo[0] if cargo else None
    out.append(Step("counter", lambda cv: cargo_counter(cv, (leader, (), ()) if leader else None), live=("counter", leader, bidding),
                    sign=bool(leader) or bidding, group="counter"))
    if cargo:
        for side, load in (("factory", cargo[2]), ("harbor", cargo[3])):
            for k, c in enumerate(load[:8]):
                out.append(Step(f"counter {side} {k}", lambda cv, side=side, k=k, c=c: counter_container(cv, side, k, c),
                                live=("bid", side, k, c), sign=True, group="counter"))
    return out


def lighthouse(cv):
    cv.pool(200, 20, 13, 8)
    cv.blit(196, 8, ci.LIGHTHOUSE, ci.LIGHTHOUSE_C, shadow=((1, 1), (2, 1), (3, 1)))
    cv.tag[9, 199:201] = looks.LAMP


def trees(cv, land):
    for tx, ty in ((120, 20), (134, 24), (150, 20), (166, 24), (182, 21)):
        if land[ty, tx] and land[ty - 6, tx]:
            tree(cv, tx, ty)


def dock_steps(ships):
    """Ships moored at the berths, west to east: (player, cargo) each. The ship and each hold are pieces."""
    from .board import berths, hold_steps
    out = []
    for b, (player, load) in berths(ships):
        sx = SHIP_X[b]
        out.append(Step(f"ship {b}", lambda cv, sx=sx, p=player: draw_ship(cv, sx, SHIP_Y, p),
                        live=("ship", b, player), group=f"berth {b}"))
        out += hold_steps(sx, SHIP_Y, load, ("hold", b), f"berth {b}")
    return out


def build(bg, lots_cargo, holding, cash=(1, 2, 3), money=None, cargo=None, seated=BAY_ORDER):
    return layers.run(Canvas(bg), steps(lots_cargo, holding, cash, money, cargo, seated=seated))


SAMPLE = dict(lots_cargo=(("red", "blue"), ("yellow",), ()),
              holding={"orange": ("red", "red"), "teal": ("blue",), "black": ("yellow", "white", "green", "red", "blue")},
              money=("teal", 5, 1), cargo=("pink", 2, ("green",), ("white", "blue")))


def dock_ships(cv, ships):
    """Ships moored at the berths, west to east: (player, cargo) each."""
    layers.run(cv, dock_steps(ships))


def render(state=SAMPLE, ships=(("purple", ((0, "white"),)), ("pink", ()))):
    bg = water(640, 360, seed=1, pal=DEEP, density=22)[..., :3].copy()
    bg = np.array(snap(Image.fromarray(bg, "RGB")).convert("RGB"))[0:H, 213:213 + W].copy()
    cv = build(bg, **state)
    dock_ships(cv, ships)
    return snap(Image.fromarray(cv.a, "RGB"))


CELL = (W, H)
