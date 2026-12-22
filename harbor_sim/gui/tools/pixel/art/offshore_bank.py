"""Off-Shore Bank as one location (214x160 cell on the 640x360 grid; approved by the user 2026-12-21).

Zones:
  west   CARGO DEPOT   - the dock and a concrete container yard: five holding bays, each owned by a company
                         (a small colour strip at the bay head); stored containers are the content.
  north  HEADQUARTERS  - an Art Deco limestone bank with a real footprint: a deep roof, a facade in proportion,
                         a stepped tower set back on the roof; frieze with the name, gold-doored portal.
  s-east AUCTION EXCHANGE - limestone plaza on its own embankment, in two groups split by a hedge:
                         container lots I-III with their money-bid tags hanging from them, then
                         cash lots I-III with the one cargo-bid counter right below them.
Bids carry no words: a money tag is the leader's colour with the amount; the cargo counter turns the
leader's colour and a line of that colour marks the cash lot bid on.
Perspective: top-down oblique, south faces visible, light from the top-left. All text is pixel text."""
import numpy as np
from PIL import Image

from ..font import draw_text, text_size
from . import container_island as ci
from .emblems import badge
from .ship import ship_pixels as ship2
from .ground import DEEP, RNG, fbm, water
from .master import MASTER as M
from .master import snap

Canvas, dilate, erode, shift, ring_distance = ci.Canvas, ci.dilate, ci.erode, ci.shift, ci.ring_distance
W, H = 214, 160

# --- layout --------------------------------------------------------------------------------------
QUAY_X = (43, 50)
BERTHS = (42, 62, 82, 102)
DEPOT = (50, 28, 98, 138)                     # concrete yard x0, y0, x1, y1
BAY_X, BAY_W, BAY_H = 56, 37, 17
BAY_Y = (32, 52, 72, 92, 112)
BAY_ORDER = ("orange", "purple", "teal", "pink", "black")
BAY_SLOTS = [(3 + c * 11, 2 + r * 7) for r in range(2) for c in range(3)]
ROAD_X = (98, 104)
HQ = dict(x0=110, x1=200, front=44, depth=14, height=17)          # main block footprint (ground coords)
COLS = (108, 140, 172)                       # exchange columns, each 28 wide
COL_W = 28
LOT_TOP, LOT_FACE = (55, 69), (69, 77)       # container-lot platform: top face, front face (numeral)
LOT_TAG = (77, 87)                           # the money-bid tag hangs right under it
HEDGE_Y = (88, 92)
VAULT_TOP, VAULT_FACE = (94, 103), (103, 113)
COUNTER_TOP, COUNTER_FACE = (116, 131), (131, 140)
EXCHANGE = (104, 50, 206, 146)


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
    """A block seen top-down oblique: top face y0..yt, south face yt..yb; shadow and 1px outline."""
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
    e1 = ((xx - 128) / 80) ** 2 + ((yy - 80) / 78) ** 2
    e2 = ((xx - 158) / 56) ** 2 + ((yy - 98) / 58) ** 2
    land = np.minimum(e1, e2) + 0.26 * (n - 0.5) < 1
    x0, y0, x1, y1 = DEPOT
    yard_r = rect(cv, x0, y0, x1, y1)
    quay = rect(cv, QUAY_X[0], BERTHS[0] - 10, QUAY_X[1] + 2, BERTHS[-1] + 10)
    hq_r = rect(cv, HQ["x0"] - 6, 9, HQ["x1"] + 6, 50)
    ex_r = rect(cv, *EXCHANGE)
    built = yard_r | quay | hq_r | ex_r
    land |= dilate(built, 3) & ~quay | quay
    land &= cv.yy > 5 + 3 * fbm(W, H, 10, 77)                     # the island ends inside the cell: water above it
    dist = ring_distance(land, 12)
    wob = fbm(W, H, 14, 73)
    cv.paint(~land & (dist <= 3 + 6 * wob), "shallow")
    cv.paint(~land & (dist <= 1 + 3 * wob), "shallow_lt")
    cv.paint(~land & (dist == 1) & (fbm(W, H, 4, 74) > 0.45), "foam")
    cv.paint(land, "grass")
    cv.paint(land & (fbm(W, H, 26, 75) > 0.64), "grass_lt")
    beach = land & ~erode(land, 3)
    cv.paint(beach, "sand")
    cv.paint(land & ~erode(land, 1), "sand_dk")
    edge = (yard_r | quay) & ~erode(land, 2)              # stone embankment only along the dock and yard
    cv.paint(edge, "grey3")
    cv.paint(edge & (fbm(W, H, 3, 76) > 0.55), "steel")
    con = slabs(W, H, "grey2", "grey3", "grey1", 24, 16, 5, 0.15)
    yard = yard_r & erode(land, 2) | (quay & ~edge)
    cv.a[yard] = con[yard]
    road = rect(cv, ROAD_X[0], y0 + 2, ROAD_X[1], y1 + 4) & erode(land, 2)
    cv.paint(road, "asphalt")
    cv.paint(road & (np.abs(xx - (ROAD_X[0] + ROAD_X[1]) / 2) < 0.6) & ((yy.astype(int) // 3) % 2 == 0), "white")
    lime = slabs(W, H, "sand_lt", "sand", "white", 12, 8, 9, 0.12)
    cx = (HQ["x0"] + HQ["x1"]) // 2
    plaza = (ex_r | rect(cv, cx - 20, 44, cx + 21, 50)) & erode(land, 2)
    cv.a[plaza] = lime[plaza]
    cv.paint(plaza & ~erode(plaza, 1), "sand")
    return land


def hedge(cv, x0, x1, y0, y1):
    h = rect(cv, x0, y0, x1, y1)
    cv.shade(shift(h, 1, 1) & ~h)
    cv.paint(h, "green_dk")
    cv.paint(rect(cv, x0, y0, x1, y0 + 1), "green")
    cv.paint(rect(cv, x0, y1 - 1, x1, y1), "grass_dk")


# --- depot ---------------------------------------------------------------------------------------
def bay(cv, x0, y0, player, cargo):
    mark, accent = owner(player)
    box = rect(cv, x0, y0, x0 + BAY_W, y0 + BAY_H)
    cv.paint(box & ~erode(box, 1), "white")
    cv.paint(rect(cv, x0 - 3, y0, x0, y0 + BAY_H), mark)
    if player == "black":
        cv.paint(rect(cv, x0 - 2, y0 + 1, x0 - 1, y0 + BAY_H - 1), accent)
    for (sx, sy), c in zip(BAY_SLOTS, cargo):
        cv.blit(x0 + sx, y0 + sy, ci.CONTAINER, ci.container(c), shadow=((1, 1),))


def dock(cv):
    qx0 = QUAY_X[0]
    cv.paint(rect(cv, qx0, BERTHS[0] - 10, qx0 + 1, BERTHS[-1] + 10), "ink")
    for by in BERTHS:
        for bb in (by - 7, by + 5):
            cv.blit(qx0 + 2, bb, ["kk", "kk"], {"k": "ink"})


# --- exchange ------------------------------------------------------------------------------------
def container_lot(cv, x0, numeral, cargo, bid=None):
    raised(cv, x0, LOT_TOP[0], x0 + COL_W, LOT_TOP[1], LOT_FACE[1], "grey1", "grey3")
    cv.paint(rect(cv, x0, LOT_TOP[0], x0 + COL_W, LOT_TOP[0] + 1), "white")
    text(cv, numeral, x0 + COL_W // 2, LOT_FACE[0] + 1, "ink", anchor="mt")
    for (sx, sy), c in zip([(3 + c * 11, 1 + r * 7) for r in range(2) for c in range(2)], cargo):
        cv.blit(x0 + sx, LOT_TOP[0] + sy, ci.CONTAINER, ci.container(c), shadow=((1, 1),))
    if bid:
        player, amount = bid
        mark, accent = owner(player)
        t = rect(cv, x0 + 2, LOT_TAG[0], x0 + COL_W - 2, LOT_TAG[1])
        cv.shade(shift(t, 1, 1) & ~t)
        cv.paint(dilate(t, 1) & ~t & (cv.yy >= LOT_TAG[0]), "ink")
        cv.paint(t, mark)
        if player == "black":
            cv.paint(rect(cv, x0 + 2, LOT_TAG[1] - 1, x0 + COL_W - 2, LOT_TAG[1]), accent)
        badge(cv, x0 + 2, LOT_TAG[0], player)                       # who is bidding
        text(cv, f"${amount}", x0 + 13, LOT_TAG[0] + 2, "white" if player != "black" else "red")


def cash_lot(cv, x0, numeral, cash, bidder=None):
    raised(cv, x0, VAULT_TOP[0], x0 + COL_W, VAULT_TOP[1], VAULT_FACE[1], "sand_lt", "sand")
    cv.paint(rect(cv, x0, VAULT_TOP[0], x0 + COL_W, VAULT_TOP[0] + 1), "white")
    line = "yellow_dk" if bidder is None else owner(bidder)[0 if bidder != "black" else 1]
    cv.paint(rect(cv, x0, VAULT_FACE[0], x0 + COL_W, VAULT_FACE[0] + 1), line)
    if bidder is not None:
        cv.paint(rect(cv, x0, VAULT_FACE[1] - 1, x0 + COL_W, VAULT_FACE[1]), line)
    text(cv, numeral, x0 + COL_W // 2, VAULT_TOP[0] + 1, "wood", anchor="mt")
    xx, yy = cv.xx, cv.yy
    dcx, dcy = x0 + 6.5, (VAULT_FACE[0] + VAULT_FACE[1]) / 2
    r2 = (xx - dcx) ** 2 + (yy - dcy) ** 2
    cv.paint(r2 <= 4.2 ** 2, "steel_dk")
    cv.paint(r2 <= 3.0 ** 2, "steel")
    cv.paint(r2 <= 1.0, "grey1")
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
    """The one counter for containers bid on a cash lot, factory | harbor apart. Idle it is grey; during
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
        for hx0, load in ((x0 + 3, factory), (mid + 2, harbor)):
            for i, c in enumerate(load[:8]):
                cv.blit(hx0 + (i % 4) * 11, COUNTER_TOP[0] + 1 + (i // 4) * 7, ci.CONTAINER, ci.container(c), shadow=((1, 1),))


# --- headquarters --------------------------------------------------------------------------------
def headquarters(cv):
    """Art Deco with real depth: a long limestone block; corner piers rising above it; a stepped crown set
    back on the roof; in front, a deep portico of columns whose recess and cast shadow give the facade its
    relief. The name runs along the frieze. Nothing comes nearer than 5 px to the top of the cell."""
    x0, x1 = 105, 205
    cx = (x0 + x1) // 2
    # main block: roof 14..23, facade 23..44
    roof_t, face_t, face_b = block(cv, x0 + 7, x1 - 7, 44, 9, 21)
    cv.paint(rect(cv, x0 + 7, face_t, x1 - 7, face_t + 9), "asphalt_dk")             # the frieze
    cv.paint(rect(cv, x0 + 7, face_t + 9, x1 - 7, face_t + 10), "yellow_dk")
    text(cv, "OFF-SHORE BANK", cx + 1, face_t + 1, "yellow", anchor="mt")
    for x in range(x0 + 9, x1 - 8, 4):                                         # piers and deep windows
        cv.paint(rect(cv, x, face_t + 11, x + 2, face_b - 1), "asphalt")
        cv.paint(rect(cv, x + 2, face_t + 11, x + 3, face_b - 1), "sand_dk")
    # corner piers, taller than the block, each with a lit west face and a shaded east edge
    for px0, px1 in ((x0, x0 + 7), (x1 - 7, x1)):
        t, f, bt = block(cv, px0, px1, 45, 9, 26)
        cv.paint(rect(cv, px1 - 2, f, px1, bt), "sand_dk")
        for y in range(f + 3, bt - 2, 4):
            cv.paint(rect(cv, px0 + 2, y, px1 - 3, y + 2), "asphalt")
        cv.paint(rect(cv, px0 + 2, t + 2, px1 - 2, t + 4), "yellow_dk")             # lamp on top
    # stepped crown set back on the roof
    t1 = block(cv, cx - 16, cx + 17, 28, 4, 5, 9)
    t2 = block(cv, cx - 8, cx + 9, 26, 3, 4, 14)
    for tx0, tx1, (tt, tf, tb) in ((cx - 16, cx + 17, t1), (cx - 8, cx + 9, t2)):
        for x in range(tx0 + 2, tx1 - 1, 3):
            cv.paint(rect(cv, x, tf + 1, x + 1, tb), "sand_dk")
    cv.paint(rect(cv, cx, t2[0] - 3, cx + 1, t2[0]), "yellow")                          # gold finial
    # portico: entablature on columns, a dark recess behind them, the door in its depth
    px0, px1 = cx - 19, cx + 20
    pt, pf, pb = block(cv, px0, px1, 50, 3, 11)
    cv.shade(rect(cv, px1 + 1, pf, px1 + 4, pb) & ~rect(cv, px0, pt, px1, pb))       # shadow on the facade
    cv.paint(rect(cv, px0, pf, px1, pf + 2), "sand")
    cv.paint(rect(cv, px0 + 1, pf + 2, px1 - 1, pb), "asphalt_dk")
    cv.paint(rect(cv, cx - 3, pf + 4, cx + 4, pb), "yellow")
    cv.paint(rect(cv, cx, pf + 4, cx + 1, pb), "yellow_dk")
    for x in range(px0 + 1, px1 - 2, 6):
        if not (cx - 4 <= x <= cx + 2):
            cv.paint(rect(cv, x, pf + 2, x + 3, pb), "white")
            cv.paint(rect(cv, x + 2, pf + 2, x + 3, pb), "sand_dk")
    cv.paint(rect(cv, px0 - 1, pb, px1 + 1, pb + 1), "white")                          # the top step
    return cx


def tree(cv, tx, ty):
    cv.blit(tx - 4, ty - 6, ci.TREE, ci.TREE_C, shadow=((1, 1), (2, 1)))


# --- build ---------------------------------------------------------------------------------------
def build(bg, lots_cargo, holding, cash=(1, 2, 3), money=None, cargo=None, seated=BAY_ORDER):
    """money: (player, amount, lot index) for a container-lot auction; cargo: (player, lot index,
    factory colours, harbor colours) for a cash-lot auction."""
    cv = Canvas(bg)
    land = ground(cv)
    dock(cv)
    # landscaping with a job: lawns flank the forecourt, a hedge splits the two kinds of lot,
    # tree lines screen the bank from its cargo yard
    hedge(cv, COLS[0], COLS[-1] + COL_W, *HEDGE_Y)
    for y0, player in zip(BAY_Y, BAY_ORDER):
        if player in seated:                                     # unseated companies: an empty bay
            bay(cv, BAY_X, y0, player, holding.get(player, ()))
    cx = headquarters(cv)
    for tx, ty in ((70, 22), (84, 20), (98, 22), (66, 148), (82, 150), (204, 150)):
        if land[min(ty, H - 1), tx] and land[ty - 6, tx]:
            tree(cv, tx, ty)
    for i, (x0, num) in enumerate(zip(COLS, ("I", "II", "III"))):
        container_lot(cv, x0, num, lots_cargo[i], (money[0], money[1]) if money and money[2] == i else None)
        cash_lot(cv, x0, num, cash[i], cargo[0] if cargo and cargo[1] == i else None)
    cargo_counter(cv, (cargo[0], cargo[2], cargo[3]) if cargo else None)
    return cv


SAMPLE = dict(lots_cargo=(("red", "blue"), ("yellow",), ()),
              holding={"orange": ("red", "red"), "teal": ("blue",), "black": ("yellow", "white", "green", "red", "blue")},
              money=("teal", 5, 1), cargo=("pink", 2, ("green",), ("white", "blue")))


def render(state=SAMPLE, ships=(("purple", ((0, "white"),)), ("pink", ()))):
    bg = water(640, 360, seed=1, pal=DEEP, density=22)[..., :3].copy()
    bg = np.array(snap(Image.fromarray(bg, "RGB")).convert("RGB"))[0:H, 213:213 + W].copy()
    cv = build(bg, **state)
    for berth, (player, load) in zip(BERTHS, ships):
        cv.blit_pixels(ship2(0, berth - 8, player, load), shadow=((1, 1), (1, 2)))
    return snap(Image.fromarray(cv.a, "RGB"))


CELL = (W, H)
