"""Paints the control strip, 640 x 28 logical pixels (approved by the user 2026-12-21, sheets 06h-06j).

Pixel art like the table; long, changing words (the flow's prompt, option names, what the bots are
doing) are native text drawn after scaling. Blocks, left to right:

  turn      whose turn (their badge), TURN n, the three turn steps, the actions left; while a rival
            plays, their colour's name and the turn's number
  toolbar   the seven actions; dimmed when not possible now (the reason shows on hover); while an
            action runs, the flow bar takes the toolbar and context: its badge, the prompt, the
            step's options, Done, Back, Cancel; while a rival plays, the turn's recap, step by step
  context   LOAN / REPAY / LOAD, when possible
  supply    containers and factories left per colour, warehouses and loan cards left
  score     your scoring card
  end       UNDO and END TURN; while a rival plays, NEXT (Space)
  menu      LOG and the menu

`StripPainter` paints what it is told and records its hotspots (data: what each button starts).
What to show is decided in strip_view.py."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Optional

import numpy as np

from .. import components as C
from ..interact.flow_run import CardAction
from ..interact.pieces import WAREHOUSE, Token, container, factory
from ..interact.recap import Goods, Money, Who
from . import lettering
from .geometry import Rect
from .pixels import pixels
from .tools.pixel.art import container_island as ci
from .tools.pixel.art.emblems import badge
from .tools.pixel.art.master import MASTER as M
from .tools.pixel.art.offshore_bank import raised, rect, text

A = CardAction
SW, SH = 640, 28
TOP = 332                                    # the strip's row on the table
BLOCKS = dict(turn=(2, 58), toolbar=(62, 293), context=(297, 329), supply=(333, 484), score=(488, 552),
              end=(556, 613), menu=(617, 638))
FLOW_X = (BLOCKS["toolbar"][0], BLOCKS["context"][1])
TOOLBAR = ((A.BUILD, "BUILD", "build"), (A.PRODUCE, "MAKE", "make"), (A.FACTORY_PURCHASE, "BUY-F", "buyf"),
           (A.HARBOR_PURCHASE, "BUY-H", "buyh"), (A.SAIL, "SAIL", "sail"), (A.REPRICE, "PRICE", "price"),
           (A.CALL_BANK, "BANK", "bank"))
CONTEXT = ((A.TAKE_LOAN, "LOAN", "yellow"), (A.REPAY_LOAN, "REPAY", "green"), (A.LOAD, "LOAD", "yellow"))
FLOW_TITLE = {A.BUILD: ("BUILD", "build"), A.PRODUCE: ("MAKE", "make"), A.FACTORY_PURCHASE: ("BUY-F", "buyf"),
              A.HARBOR_PURCHASE: ("BUY-H", "buyh"), A.SAIL: ("SAIL", "sail"), A.REPRICE: ("PRICE", "price"),
              A.CALL_BANK: ("BANK", "bank"), A.LOAD: ("LOAD", "sail"), A.BID: ("BID", "price"),
              A.OUTCOME: ("BID", "price"), A.RESHELVE: ("PRICE", "price"), A.PLACE_IN_BANK: ("BANK", "bank"),
              A.SEIZE: ("BANK", "bank"), A.TAKE_LOAN: ("LOAN", "price"), A.REPAY_LOAN: ("LOAN", "price")}
ICONS = {   # 12 x 11; k main stroke, y accent, w light, r rim, c a container's colour
    "build": ["............", "..kkkkkkkk..", "..k......k..", "..k..kk..k..", ".....kk.....", "...kkkkkk...",
              "...kkkkkk...", ".....kk.....", "k....kk....k", "kk...kk...kk", "kkkkkkkkkkkk"],
    "make": ["k...........", "kk..k.......", "kkk.kk......", "kkkkkkk.....", "kkkkkkk.....", "........yy..",
             ".rrrrrrrrrr.", ".rwwwwwwwwr.", ".rccccccccr.", ".rccccccccr.", ".rrrrrrrrrr."],
    "buyf": ["k...........", "kk..k.......", "kkk.kk......", "kkkkkkk..yy.", "kkkkkkk.yyyy", "........yky.",
             "........yyyy", ".........yy.", "............", "............", "............"],
    "buyh": ["...k........", "..kkk.......", "...k.....yy.", ".kkkkk..yyyy", "...k....yky.", "k..k..k.yyyy",
             ".kkkkk...yy.", "............", "............", "............", "............"],
    "sail": ["............", "............", "............", ".kk.........", ".kwk........", ".kwkcccccc..",
             "kkkkkkkkkkk.", "kwwwwwwwwwwk", ".kwwwwwwwwk.", "..kkkkkkkk..", "............"],
    "price": ["....kkkkkkk.", "...k......k.", "..k..yy...k.", ".k..y.....k.", "k....yy...k.", ".k.....y..k.",
              "..k..yy...k.", "...k......k.", "....kkkkkkk.", "............", "............"],
    "bank": [".....kk.....", "...kkkkkk...", ".kkkkkkkkkk.", "............", ".k.k.kk.k.k.", ".k.k.kk.k.k.",
             ".k.k.kk.k.k.", ".k.k.kk.k.k.", "kkkkkkkkkkkk", "kkkkkkkkkkkk", "............"],
}
UNDO = ["...k.....", "..kk.....", ".kkkkkkk.", "..kk....k", "...k....k", "........k", ".....kkk."]
MENU = ["kkkkkkk", ".......", "kkkkkkk", ".......", "kkkkkkk"]
FACTORY = ["k......", "kk..k..", "kkk.kk.", "kkkkkkk", "kkkkkkk", "kkkkkkk"]
WAREHOUSE_ICON = ["...k...", "..kkk..", ".kkkkk.", "kkkkkkk", "k.k.k.k", "kkkkkkk"]
LOANCARD = ["kkkkk", "kwwwk", "kwkwk", "kwwwk", "kwkwk", "kwwwk", "kkkkk"]
ROW_VALUES = ("10", "10/5", "6", "4", "2")
TEXT_SIZE = 6.5                              # native text, logical pixels
SMALL_SIZE = 5.5
PLAYER_PLATE = {"black": "steel_dk"}         # the company colour behind white words (Blackreef's own is the strip's)


@dataclass(frozen=True)
class Hot:
    """A strip button: what a click does. `action` starts a card action (through the catalog, as the
    card's panels did); `command` is a window command; `value` goes with it."""
    name: str
    rect: Rect                                    # table (logical) pixels
    action: Optional[CardAction] = None
    command: str = ""
    value: Any = None
    tip: str = ""
    enabled: bool = True


class StripPainter:
    """One strip, painted at 1x: `a` (28 x 640 RGB), `native` text (x, y, text, size, colour name, anchor),
    `hot` buttons, and `pieces`: (token, zone, rect) for the supply pieces drawn as their own sprites."""

    def __init__(self, measure: Callable[[str, float], float]):
        self.measure = measure
        self.a = np.zeros((SH, SW, 3), np.uint8)
        self.cv = ci.Canvas(self.a)
        self.native: list[tuple] = []
        self.hot: list[Hot] = []
        self.pieces: list[tuple[str, Token, np.ndarray, int, int]] = []
        self.a[:] = M["asphalt_dk"]
        self.cv.paint(rect(self.cv, 0, 0, SW, 1), "ink")
        self.cv.paint(rect(self.cv, 0, 1, SW, 2), "asphalt")

    def _hot(self, x0, y0, x1, y1, name, **kw) -> None:
        self.hot.append(Hot(name, Rect(x0, TOP + y0, x1, TOP + y1), **kw))

    # --- pieces ----------------------------------------------------------------------------------
    def button(self, x0, x1, label=None, icon=None, state="on", y0=2, y1=26):
        top = {"on": "asphalt", "off": "asphalt_dk", "hot": "asphalt", "go": "yellow"}[state]
        face = {"go": "yellow_dk"}.get(state, "ink")
        raised(self.cv, x0, y0, x1, y1 - 2, y1, top, face)
        if state in ("on", "hot"):
            self.cv.paint(rect(self.cv, x0, y0, x1, y0 + 1), "steel" if state == "on" else "yellow")
        ink = {"on": "white", "off": "steel", "hot": "yellow", "go": "ink"}[state]
        cx = (x0 + x1) // 2
        if icon:
            rows = ICONS[icon] if isinstance(icon, str) else icon
            cmap = {"k": ink, "y": "yellow" if state != "off" else "steel", "w": "grey1" if state != "off" else "steel",
                    "r": "ink", "c": "red" if state != "off" else "steel_dk"}
            self.cv.blit(cx - len(rows[0]) // 2, y0 + 2, rows, cmap, shadow=())
        if label:
            text(self.cv, label, cx + 1, y1 - 10 if icon else (y0 + y1) // 2 - 4, ink, anchor="mt")
        return ink

    def native_button(self, x0, x1, label, state="on", y0=13, y1=25):
        """A button whose label is native text (an option's own words)."""
        ink = self.button(x0, x1, state=state, y0=y0, y1=y1)
        self.native.append(((x0 + x1) / 2, (y0 + y1 - 2) / 2, label, SMALL_SIZE, ink, "center"))

    def chip(self, x0, x1, y0, label, colour="yellow", on=True):
        if not on:
            colour = "asphalt"
        raised(self.cv, x0, y0, x1, y0 + 9, y0 + 11, colour, colour + "_dk" if colour + "_dk" in M else "ink")
        text(self.cv, label, (x0 + x1) // 2 + 1, y0 + 1, "ink" if on else "steel", anchor="mt")

    # --- blocks ----------------------------------------------------------------------------------
    def turn(self, player: str, number: int, step: int, actions_left: int):
        x0, x1 = BLOCKS["turn"]
        badge(self.cv, x0 + 2, 4, player)
        text(self.cv, f"TURN {number}", x0 + 15, 5, "white")
        for i in range(3):                                    # turn steps: interest, auction, actions
            bx = x0 + 2 + i * 10
            now = "now" if i + 1 == step else ("done" if i + 1 < step else "next")
            box = rect(self.cv, bx, 16, bx + 9, 25)
            self.cv.paint(box, {"now": "yellow", "done": "steel_dk", "next": "asphalt"}[now])
            self.cv.paint(box & ~ci.erode(box, 1), "ink")
            text(self.cv, str(i + 1), bx + 5, 17, {"now": "ink", "done": "grey3", "next": "steel"}[now], anchor="mt")
        self._hot(x0, 14, x0 + 32, 26, "Turn steps",
                  tip="Each turn: 1 pay loan interest, 2 win a Bank auction you started, 3 take two actions.")
        for i in range(2):                                    # actions left: a lit token is still to use
            tx = x0 + 38 + i * 9
            tok = rect(self.cv, tx, 17, tx + 7, 24)
            self.cv.paint(tok & ~ci.erode(tok, 1), "ink")
            self.cv.paint(ci.erode(tok, 1), "orange" if i < actions_left else "asphalt")
        self._hot(x0 + 36, 15, x0 + 56, 26, "Actions left", tip=f"{actions_left} of 2 actions left this turn.")

    def rival(self, player: str, number: int):
        """The turn block while a rival plays: whose turn is shown."""
        x0, x1 = BLOCKS["turn"]
        self.cv.paint(rect(self.cv, x0, 2, x1, 26), PLAYER_PLATE.get(player, player))
        self.cv.paint(rect(self.cv, x0, 2, x1, 3), "white")
        badge(self.cv, x0 + 3, 9, player)
        text(self.cv, player.upper(), x0 + 17, 5, "white")
        lettering.stamp(self.a, f"turn {number}", x0 + 17, 15, M["white"])

    def recap(self, steps, players, note: str = "", fresh: int = 0):
        """The turn told step by step, numbered as on the board; `note` when there is nothing to tell yet.
        The first `fresh` steps were seen before and stand back."""
        x0, x1 = FLOW_X
        self.cv.paint(rect(self.cv, x0, 2, x1, 26), "asphalt_dk")
        if not steps:
            lettering.stamp(self.a, note, x0 + 5, 9, M["grey1"])
            return
        for space in (6, 3, 1):                  # a long turn stands closer; what still finds no room is the start
            rows, x = [[]], x0 + 3
            for number, step in enumerate(steps, start=1):
                w = self._step_width(step.parts)
                if x + w > x1 and rows[-1]:
                    rows.append([])
                    x = x0 + 3
                rows[-1].append((x, number, step))
                x += w + space
            if len(rows) <= 2:
                break
        rows = rows[-2:]
        for k, row in enumerate(rows):
            y = 3 + 12 * k if len(rows) > 1 else 9
            for x, number, step in row:
                self._step(x, y, number, step, players, seen=number <= fresh)

    def _step_width(self, parts) -> int:
        return 10 + sum(self._part_width(part) + 3 for part in parts)

    @staticmethod
    def _part_width(part) -> int:
        if isinstance(part, Goods):
            return 11 * len(part.colours) - 1 if len(part.colours) <= 6 else 11 + lettering.width(f"x{len(part.colours)}")
        if isinstance(part, Who):
            return 10
        return lettering.width(_money(part) if isinstance(part, Money) else part)

    def _step(self, x: int, y: int, number: int, step, players, seen: bool = False) -> None:
        actor = players[step.seat].color.value
        ink, coin = ("grey3", "grey3") if seen else ("white", "yellow")
        self.cv.paint(rect(self.cv, x, y, x + 7, y + 10), "steel_dk" if seen else PLAYER_PLATE.get(actor, actor))
        lettering.stamp(self.a, str(number), x + (7 - lettering.width(str(number))) // 2, y + 1, M["white"])
        x += 10
        for part in step.parts:
            if isinstance(part, Goods):
                for i, colour in enumerate(part.colours if len(part.colours) <= 6 else part.colours[:1]):
                    self.cv.blit(x + 11 * i, y + 2, ci.CONTAINER, ci.container(colour), shadow=())
                if len(part.colours) > 6:
                    lettering.stamp(self.a, f"x{len(part.colours)}", x + 11, y + 1, M[ink])
            elif isinstance(part, Who):
                badge(self.cv, x, y, players[part.seat].color.value)
            elif isinstance(part, Money):
                lettering.stamp(self.a, _money(part), x, y + 1, M[coin])
            else:
                lettering.stamp(self.a, part, x, y + 1, M[ink])
            x += self._part_width(part) + 3

    def next(self, ready: bool):
        """The end block while a rival plays: NEXT, lit when the turn is over and waiting for you."""
        x0, x1 = BLOCKS["end"]
        raised(self.cv, x0, 2, x1, 24, 26, "yellow" if ready else "asphalt", "yellow_dk" if ready else "ink")
        ink = "ink" if ready else "grey2"
        text(self.cv, "NEXT", x0 + 16, 5, ink, anchor="mt")
        for k in range(4):                       # an arrow head
            self.cv.paint(rect(self.cv, x0 + 38 + k, 5 + k, x0 + 40 + k, 12 - k), ink)
        lettering.stamp(self.a, "Space", x0 + 5, 14, M[ink])
        self._hot(x0, 2, x1, 26, "Next", command="next",
                  tip="On to the next move (Space); Shift+Space: to the end of this turn" if ready else "Skip ahead (Space)")

    def toolbar(self, states: dict, reasons: dict):
        x0, _ = BLOCKS["toolbar"]
        for i, (action, label, icon) in enumerate(TOOLBAR):
            bx = x0 + i * 33
            state = states.get(action, "on")
            self.button(bx, bx + 32, label, icon, state)
            tip = action.value if state != "off" else f"{action.value}: {reasons.get(action, 'not possible now')}."
            self._hot(bx, 2, bx + 32, 26, action.value, action=action, tip=tip, enabled=state != "off")

    def context(self, chips):
        x0, x1 = BLOCKS["context"]
        for i, (action, label, colour, extra) in enumerate(chips):
            self.chip(x0, x1, 3 + i * 12, label, colour)
            self._hot(x0, 3 + i * 12, x1, 14 + i * 12, action.value, action=action, value=extra, tip=action.value)

    def supply(self, containers: dict, factories: dict, warehouses: int, loans: int):
        """Containers and factories left per colour; the pieces are their own sprites, so they drag."""
        x0, _ = BLOCKS["supply"]
        for i, c in enumerate(C.COLORS):
            cx = x0 + 2 + i * 26
            self._piece(f"container-{c.value}", container(c), ci.CONTAINER, ci.container(c.value), cx, 5,
                        containers[c] > 0)
            text(self.cv, str(containers[c]), cx + 11, 4, "white" if containers[c] else "steel")   # none left: dim
            o, _ = ci.CONTAINER_RGB[c.value]
            self._piece(f"factory-{c.value}", factory(c), FACTORY, {"k": o}, cx + 1, 17, factories[c] > 0)
            text(self.cv, str(factories[c]), cx + 11, 16, "white" if factories[c] else "steel")
        wx = x0 + 2 + 5 * 26
        self._piece("warehouse", WAREHOUSE, WAREHOUSE_ICON, {"k": "grey1"}, wx, 5, warehouses > 0)
        text(self.cv, str(warehouses), wx + 8, 4, "white")
        self.cv.blit(wx + 1, 16, LOANCARD, {"k": "red_dk", "w": "red"}, shadow=())
        text(self.cv, str(loans), wx + 8, 16, "white")
        self._hot(x0, 2, BLOCKS["supply"][1], 26, "Supply",
                  tip="The supply: containers and factories left per colour, warehouses, loan cards.")

    def _piece(self, name, token, rows, cmap, x, y, present):
        if not present:                          # none left: drawn dim on the strip, nothing to drag
            self.cv.blit(x, y, rows, {k: "steel_dk" for k in cmap} | {"k": "steel_dk"}, shadow=())
            return
        self.pieces.append((name, token, pixels(rows, cmap), x, TOP + y))

    def score(self, card):
        """The human's scoring card: five colours in the card's row order, worth 10, 10/5, 6, 4, 2."""
        x0, x1 = BLOCKS["score"]
        raised(self.cv, x0, 2, x1, 24, 26, "sand_lt", "sand_dk")
        x = x0 + 2
        for i, (c, v) in enumerate(zip(card, ROW_VALUES)):
            if i == 2:
                x = x0 + 2
            y = 5 if i < 2 else 15
            self.cv.blit(x, y + 1, ci.CONTAINER, ci.container(c), shadow=())
            text(self.cv, v, x + 11, y, "ink")
            x += 11 + len(v) * 6 + 3
        self._hot(x0, 2, x1, 26, "Scoring card", tip="Your scoring card: what each colour on Container Island is "
                  "worth at the end (the 10/5 colour is worth 5 if you hold the most of it).")

    def end(self, can_undo=True, can_end=True):
        x0, x1 = BLOCKS["end"]
        self.button(x0, x0 + 25, "UNDO", [r.ljust(9) for r in UNDO], "on" if can_undo else "off")
        self._hot(x0, 2, x0 + 25, 26, "Undo", command="undo", tip="Take back the last move (Backspace)",
                  enabled=can_undo)
        ex = x0 + 28
        raised(self.cv, ex, 2, x1, 24, 26, "yellow" if can_end else "asphalt_dk", "yellow_dk" if can_end else "ink")
        ink = "ink" if can_end else "steel"
        text(self.cv, "END", (ex + x1) // 2 + 1, 5, ink, anchor="mt")
        text(self.cv, "TURN", (ex + x1) // 2 + 1, 14, ink, anchor="mt")
        self._hot(ex, 2, x1, 26, "End turn", action=A.END_TURN, tip="End your turn (E)", enabled=can_end)

    def menu(self, log_open=False):
        x0, x1 = BLOCKS["menu"]
        self.button(x0, x1, "LOG", state="hot" if log_open else "on", y0=2, y1=14)
        self._hot(x0, 2, x1, 14, "Log", command="log", tip="The game log")
        self.button(x0, x1, icon=[r.ljust(7) for r in MENU], state="on", y0=15, y1=26)
        self._hot(x0, 15, x1, 26, "Menu", command="menu", tip="Turn by turn or not, bot delay, new game, rules, shortcuts")

    def flow(self, icon, title, prompt, buttons):
        """The flow bar over the toolbar and context: the action's badge, the prompt, then buttons
        (label, state, command, value, native) right-aligned under the prompt."""
        x0, x1 = FLOW_X
        self.cv.paint(rect(self.cv, x0, 2, x1, 26), "ink")
        self.cv.paint(rect(self.cv, x0 + 1, 3, x1 - 1, 25), "asphalt")
        self.cv.paint(rect(self.cv, x0 + 1, 3, x1 - 1, 4), "yellow")
        self.button(x0 + 2, x0 + 32, title, icon, "hot", y0=4, y1=25)
        self.native.append((x0 + 36, 4.5, prompt, TEXT_SIZE, "white", "nw"))
        bx = x1 - 2
        for label, state, command, value, native, tip in reversed(buttons):
            w = (round(self.measure(label, SMALL_SIZE)) + 8) if native else len(label) * 6 + 7
            if native:
                self.native_button(bx - w, bx, label, state)
            else:
                self.button(bx - w, bx, label, state=state, y0=13, y1=25)
            self._hot(bx - w, 13, bx, 25, label, command=command, value=value, tip=tip)
            bx -= w + 3
        return bx

    def status(self, player: Optional[str], line: str, detail: str = "", colour: str = "grey1"):
        """The toolbar's place while others play: who, and what they are doing."""
        x0, x1 = FLOW_X
        self.cv.paint(rect(self.cv, x0, 2, x1, 26), "asphalt_dk")
        tx = x0 + 4
        if player:
            badge(self.cv, x0 + 3, 9, player)
            tx = x0 + 17
        self.native.append((tx, 4.5 if detail else 9, line, TEXT_SIZE, colour, "nw"))
        if detail:
            self.native.append((tx, 15, detail, SMALL_SIZE, "steel", "nw"))


def _money(part: Money) -> str:
    return f"{'+' if part.change >= 0 else '-'}${abs(part.change)}"


def fits_width(measure, labels, room) -> bool:
    return sum(measure(label, SMALL_SIZE) + 11 for label in labels) <= room
