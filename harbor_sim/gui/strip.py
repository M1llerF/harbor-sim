"""The control strip along the bottom of the pixel table (approved by the user 2026-12-21, sheets 06h-06j).

640 x 28 logical pixels under the table, pixel art like the table; long, changing words (the flow's
prompt, option names, what the bots are doing) are native text drawn after scaling, which the
graphics standards allow in the strip. Blocks, left to right:

  turn      whose turn (their badge), TURN n, the three turn steps, the actions left; while a rival
            plays, their colour's name and the turn's number
  toolbar   the seven actions; dimmed when not possible now (the reason shows on hover); while an
            action runs, the flow bar takes the toolbar and context: its badge, the prompt, the
            step's options, Done, Back, Cancel; while a rival plays, the turn's recap, step by step
  context   LOAN / REPAY / LOAD, when possible
  supply    containers and factories left per colour, warehouses and loan cards left
  score     your scoring card
  end       UNDO and END TURN; while a rival plays, NEXT (Space)
  menu      LOG (the game log, over the table's right column) and the menu (bot delay, pause,
            new game, rules, keyboard shortcuts)

`StripPainter` paints a strip for a given view and records its hotspots (data: what each button
starts, as the player-aid card's hotspots did). `StripChrome` is the window's glue: it draws the
strip as a sprite, its native text, the log panel and passing messages, and routes clicks through
the same catalog entries as the board and the keys."""

from __future__ import annotations

import os
import tkinter as tk
import webbrowser
from dataclasses import dataclass
from pathlib import Path
from tkinter import font as tkfont
from tkinter.scrolledtext import ScrolledText
from typing import Any, Callable, Optional

import numpy as np

from .. import components as C
from ..decisions import ChooseAction
from ..interact.flows import CardAction, Choose
from ..interact.pieces import WAREHOUSE, Token, container, factory
from ..interact.recap import Goods, Money, Who
from ..state import GameState, Stage
from ..zones import SUPPLY, Piece
from . import lettering
from .aid import availability, hotspot_entries, menu_label
from .scene import Layer, Rect, Sprite
from .tools.pixel.art import container_island as ci
from .tools.pixel.art.emblems import badge
from .tools.pixel.art.master import MASTER as M
from .tools.pixel.art.offshore_bank import raised, rect, text

A = CardAction
SW, SH = 640, 28
TOP = 332                                    # the strip's row on the table
STRIP_ASSET = "strip"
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
PAUSE = ["kk.kk", "kk.kk", "kk.kk", "kk.kk", "kk.kk"]
PLAY = ["k....", "kkk..", "kkkkk", "kkk..", "k...."]
FACTORY = ["k......", "kk..k..", "kkk.kk.", "kkkkkkk", "kkkkkkk", "kkkkkkk"]
WAREHOUSE_ICON = ["...k...", "..kkk..", ".kkkkk.", "kkkkkkk", "k.k.k.k", "kkkkkkk"]
LOANCARD = ["kkkkk", "kwwwk", "kwkwk", "kwwwk", "kwkwk", "kwwwk", "kkkkk"]
STAGE_STEP = {Stage.INTEREST: 1, Stage.AUCTION: 2, Stage.ACTIONS: 3}
ROW_VALUES = ("10", "10/5", "6", "4", "2")
STEPPING = (("move", "After each move"), ("turn", "After each turn"), ("off", "Never: rivals play on by themselves"))
PACES = ((0.6, "Short"), (1.0, "Normal"), (1.6, "Long"))
TEXT_SIZE = 6.5                              # native text, logical pixels
SMALL_SIZE = 5.5
FAMILY = "Segoe UI"
SHORTCUTS = (
    ("Space", "Next: on to the rivals' next move"),
    ("Shift+Space", "On to the end of this rival's turn"),
    ("B  P  F  H  S  R  C  L", "Build, Produce, Factory buy, Harbor buy, Sail, Reprice, Call the Bank, Load"),
    ("+  /  -", "Take a loan  /  repay one"),
    ("E", "End the turn"),
    ("Backspace", "Undo (inside an action: back a step)"),
    ("Esc", "Cancel the action; close the log"),
    ("1-9,  Up/Down,  Enter", "Choose an option"),
    ("Digits,  Up/Down,  Enter", "Type an amount"),
    ("1-9 (picking)", "Select the container with that number; Enter takes the selected ones"),
    ("Left/Right,  Tab,  Space", "Move between containers, to the next place; select one"),
    ("Shift+Left/Right,  Ctrl+A", "Select more; all of them here"),
    ("F11", "Full screen on or off"),
    ("?", "This list"),
)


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
        h, w = len(rows), len(rows[0])
        rgba = np.zeros((h, w, 4), np.uint8)
        for j, row in enumerate(rows):
            for i, ch in enumerate(row):
                if ch != ".":
                    rgba[j, i, :3] = M[cmap[ch]]
                    rgba[j, i, 3] = 255
        self.pieces.append((name, token, rgba, x, TOP + y))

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


PLAYER_PLATE = {"black": "steel_dk"}         # the company colour behind white words (Blackreef's own is the strip's)


def _money(part: Money) -> str:
    return f"{'+' if part.change >= 0 else '-'}${abs(part.change)}"


def game_over_lines(session) -> tuple[str, str]:
    """The strip's lines once the game is over: who won, then everyone's total, best first."""
    names = session.names
    if session.stalled:
        return "Game stopped: it stalled, so nobody wins.", "Final scores are in the menu."
    winners = session.winners()
    line = "Game over. Winner: " + " and ".join(names[w] for w in winners) + "."
    totals = sorted(session.scores(), key=lambda s: -s.total)
    return line, "Totals: " + ",  ".join(f"{names[s.player]} ${s.total}" for s in totals) + "  (Final scores in the menu)"


def revealed_bids(state: GameState, sealed: set) -> str:
    """A delivery's bids as far as they are shown: "bids: Pink $15, Teal $12, Purple sealed"."""
    delivery = state.delivery
    if delivery is None:
        return ""
    shown = []
    for bidder in sorted(delivery.bids, key=lambda b: -delivery.bids[b]):
        name = state.players[bidder].color.value.title()
        if bidder not in delivery.waiting:
            shown.append(f"{name} ${delivery.bids[bidder]}")
        elif bidder in sealed:
            shown.append(f"{name} sealed")
    return "bids: " + ", ".join(shown) if shown else ""


def fits_width(measure, labels, room) -> bool:
    return sum(measure(label, SMALL_SIZE) + 11 for label in labels) <= room


class StripChrome:
    """The strip in the window: paints it for the session's current view, draws it as a sprite with its
    native text, the passing message and the log panel, and turns clicks into the app's entry points."""

    MESSAGE_MS = 4500

    def __init__(self, app):
        self.app = app
        self.assets: dict[str, np.ndarray] = {}
        self.painter: Optional[StripPainter] = None
        self.log_open = False
        self.message_text = ""
        self.message_kind = ""
        self._message_after: Optional[str] = None
        self._fonts: dict[tuple, tkfont.Font] = {}
        self.log_frame = tk.Frame(app.canvas, background=_hex("ink"), bd=0)
        self.log = ScrolledText(self.log_frame, wrap="word", state="disabled", takefocus=0, relief="flat",
                                background=_hex("asphalt_dk"), foreground=_hex("grey1"), font=(FAMILY, 9),
                                padx=6, pady=4, insertbackground=_hex("white"))
        self.log.pack(fill="both", expand=True, padx=1, pady=1)
        self.log.tag_configure("turn", foreground=_hex("yellow"), font=(FAMILY, 9, "bold"))
        self.log.tag_configure("you", foreground=_hex("orange"))
        self.log.tag_configure("talk", foreground=_hex("white"), lmargin1=12, lmargin2=12)
        self.hovered: Optional[Hot] = None

    # --- the window's face (as legacy.LegacyChrome) ---------------------------------------------
    def start(self, scene) -> None:
        self.message("")

    def draw(self, catalog, stage) -> None:
        """Nothing after drawing: the strip's buttons were painted with what is possible."""

    def paused_changed(self) -> None:
        self.refresh()

    # --- painting --------------------------------------------------------------------------------
    def measure(self, label: str, size: float) -> float:
        """A native label's width in logical pixels."""
        return self._font(size, 1).measure(label)

    def _font(self, size: float, scale: int) -> tkfont.Font:
        key = (size, scale)
        if key not in self._fonts:
            self._fonts[key] = tkfont.Font(root=self.app.root, family=FAMILY, size=-max(6, round(size * scale)),
                                           weight="bold")
        return self._fonts[key]

    def paint(self, state: GameState) -> StripPainter:
        app, session = self.app, self.app.session
        p = StripPainter(lambda s, size: self._font(size, 4).measure(s) / 4)
        human = session.human
        current = state.players[state.current] if state.players else None
        stage = state.turn_state.stage
        actions_left = C.ACTIONS_PER_TURN - state.turn_state.actions_used if stage is Stage.ACTIONS else C.ACTIONS_PER_TURN
        recap = app.recap
        if recap is not None:
            p.rival(state.players[recap.seat].color.value, recap.turn)
        else:
            p.turn(current.color.value if current else "orange", state.turn, STAGE_STEP.get(stage, 3), actions_left)
        self._middle(p, state)
        supply = state.supply
        p.supply(supply.containers, supply.factories, supply.warehouses, supply.loan_cards)
        if human is not None and state.players[human].scoring_card:
            p.score([c.value for c in state.players[human].scoring_card])
        else:
            x0, x1 = BLOCKS["score"]
            raised(p.cv, x0, 2, x1, 24, 26, "asphalt", "ink")
        open_turn = session.turn is not None or session.flow is not None
        can_end = (session.human_to_move and not session.pending_commit and session.flow is None
                   and isinstance(session.state.pending, ChooseAction))
        if app.watching:
            p.next(ready=app.holding)
        else:
            p.end(can_undo=open_turn and not session.pending_commit, can_end=can_end)
        p.menu(self.log_open)
        return p

    def _middle(self, p: StripPainter, state: GameState) -> None:
        """The toolbar (and context), the flow bar, or what others are doing."""
        session = self.app.session
        if state.game_over or session.over:
            p.status(None, *game_over_lines(session))
            return
        if session.pending_commit:
            p.status(None, "Confirm your turn in the dialog.", "Enter confirms; Esc undoes the last action.",
                     colour="yellow")
            return
        if self.app.watching:
            recap = self.app.recap
            steps, name = list(recap.steps), state.players[recap.seat].color.value.title()
            sealed = set(session.sealed_bidders())
            if state.delivery is not None and sealed and not self.app.holding:
                steps.append(_Note(state.current, ("sealed bids:", *(Who(seat) for seat in sorted(sealed)))))
            p.recap(steps, state.players, f"{name} does nothing this turn." if self.app.holding else f"{name} is thinking...",
                    fresh=self.app.fresh if self.app.holding else max(0, len(recap.steps) - 1))
            return
        flow = session.flow
        catalog = session.catalog()
        if flow is not None:
            self._flow_bar(p, flow)
            return
        if not isinstance(session.state.pending, ChooseAction):
            entries = catalog.entries()
            buttons = [(menu_label(e), "on", "entry", e, True, menu_label(e)) for e in entries]
            prompt = session.status()
            if not fits_width(p.measure, [b[0] for b in buttons], FLOW_X[1] - FLOW_X[0] - 40):
                buttons = [("CHOOSE", "go", "entries", entries, False, "Choose an answer")]
            p.flow("price", "YOU", prompt, buttons)
            return
        by_action = catalog.by_action()
        states, reasons = {}, {}
        for action, _, _ in TOOLBAR:
            found = by_action.get(action)
            states[action] = "on" if found is not None and found.available else "off"
            reasons[action] = found.reason if found is not None else "not possible now"
        p.toolbar(states, reasons)
        chips = [(action, label, colour, None) for action, label, colour in CONTEXT
                 if by_action.get(action) is not None and by_action[action].available]
        if len(chips) > 2:                       # LOAN and REPAY share a chip, its menu offers both
            chips = [(A.TAKE_LOAN, "LOAN", "yellow", (A.TAKE_LOAN, A.REPAY_LOAN)), chips[-1]]
        p.context(chips)

    def _flow_bar(self, p: StripPainter, flow) -> None:
        keys = self.app.keys
        title, icon = FLOW_TITLE.get(flow.flow.action, (flow.flow.action.value.upper()[:5], "price"))
        cost = f"  (cost ${flow.draft.cost})" if flow.draft.cost else ""
        picked = self.app.picked_text()
        prompt = f"{flow.describe_step()}{cost}" + (f"  ·  {picked}" if picked else "")
        bids = revealed_bids(flow.view.state, set(self.app.session.sealed_bidders()))
        if bids:
            prompt += "  ·  " + bids
        step = flow.step
        buttons = []
        fixed = ["BACK", "CANCEL"] + (["DONE"] if not isinstance(step, Choose) or step.default else [])
        room = FLOW_X[1] - FLOW_X[0] - 36 - sum(len(label) * 6 + 10 for label in fixed)
        if isinstance(step, Choose):
            options = flow.options()
            if isinstance(options, range):
                value = int(keys.amount) if keys.amount else options[0]
                buttons += [("-", "on", "amount", -1, False, "Less (Down)"),
                            (f"${value}", "go", "choose", value, False, f"Set ${value} (Enter)"),
                            ("+", "on", "amount", 1, False, "More (Up)")]
            else:
                options = list(options)
                cursor = min(keys.option, len(options) - 1) if options else 0
                labels = [step.text(flow, v) for v in options]
                if fits_width(p.measure, labels, room):
                    buttons += [(label, "hot" if k == cursor else "on", "choose", value, True, f"{k + 1}: {label}")
                                for k, (label, value) in enumerate(zip(labels, options))]
                else:
                    buttons.append(("CHOOSE", "go", "options", None, False, "All the options (or 1-9, arrows, Enter)"))
        if not isinstance(step, Choose) or step.default:
            buttons.append(("DONE", "go" if not isinstance(step, Choose) else "on", "done", None, False,
                            "Done (Enter)"))
        buttons += [("BACK", "on", "back", None, False, "Back a step (Backspace)"),
                    ("CANCEL", "on", "cancel", None, False, "Cancel the action (Esc)")]
        p.flow(icon, title, prompt, buttons)

    # --- the window ------------------------------------------------------------------------------
    def sprites(self, state: GameState) -> list[Sprite]:
        """The strip image and the supply's pieces, as sprites for the renderer."""
        self.painter = p = self.paint(state)
        name = STRIP_ASSET
        self.assets[name] = np.dstack([p.a, np.full((SH, SW), 255, np.uint8)])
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
                rows = ICONS["bank"]
                rgba = np.zeros((len(rows), len(rows[0]), 4), np.uint8)
                for j, row in enumerate(rows):
                    for i, ch in enumerate(row):
                        if ch != ".":
                            rgba[j, i] = (*M["yellow"], 255)
                self.assets["strip-token"] = rgba
                cx = (hot.rect.x0 + hot.rect.x1) // 2
                x, y = cx - 6, hot.rect.y0 + 2
                sprites.append(Sprite(x + 6, y + 5.5, 12, 11, Layer.PIECE, "strip-token",
                                      token=Token(Piece.AUCTION_TOKEN), zone=SUPPLY))
        return sprites

    def place(self) -> None:
        """After the table is drawn: the strip's native text, the message and the log panel."""
        canvas = self.app.canvas
        renderer = self.app.renderer
        canvas.delete("strip-text")
        if self.painter is None:
            return
        scale = renderer.scale
        for x, y, label, size, colour, anchor in self.painter.native:
            cx, cy = renderer.to_canvas(x, TOP + y)
            font = self._font(size, scale)
            if anchor == "nw" and x < FLOW_X[1]:
                label = _clip(label, font, (FLOW_X[1] - 3 - x) * scale)
            canvas.create_text(cx, cy, text=label, anchor=anchor, fill=_hex(colour), font=font, tags=("strip-text",))
        self._place_message()
        self._place_log()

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
        self.assets[name] = np.dstack([p.a, np.full((SH, SW), 255, np.uint8)])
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
            self.toggle_log()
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
            step = flow.step
            app.offer([(f"{k + 1}. {step.text(flow, v)}", lambda v=v: app.flow_op("choose", v))
                       for k, v in enumerate(flow.options())], at, force_menu=True)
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
        catalog = app.session.catalog()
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

    # --- message, log, menu ----------------------------------------------------------------------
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
        canvas, renderer = self.app.canvas, self.app.renderer
        canvas.delete("toast")
        if not self.message_text:
            return
        scale = renderer.scale
        x, y = renderer.to_canvas((FLOW_X[0] + FLOW_X[1]) / 2, TOP - 4)
        item = canvas.create_text(x, y, text=self.message_text, anchor="s", fill=_hex("ink"),
                                  font=self._font(TEXT_SIZE, scale), tags=("toast",),
                                  width=(FLOW_X[1] - FLOW_X[0] + 120) * scale)
        x0, y0, x1, y1 = canvas.bbox(item)
        pad = scale * 2
        plate = canvas.create_rectangle(x0 - pad * 2, y0 - pad, x1 + pad * 2, y1 + pad, fill=_hex("yellow"),
                                        outline=_hex("ink"), width=max(1, scale // 2), tags=("toast",))
        canvas.tag_lower(plate, item)

    def toggle_log(self) -> None:
        self.log_open = not self.log_open
        self.refresh()
        self._place_log()

    def _place_log(self) -> None:
        canvas, renderer = self.app.canvas, self.app.renderer
        canvas.delete("log")
        if not self.log_open:
            return
        x0, y0 = renderer.to_canvas(427, 150)
        x1, y1 = renderer.to_canvas(638, TOP - 2)
        canvas.create_window(x0, y0, window=self.log_frame, anchor="nw", width=int(x1 - x0), height=int(y1 - y0),
                             tags=("log",))
        size = max(11, round(renderer.scale * 4.4))
        self.log.configure(font=(FAMILY, -size))
        self.log.tag_configure("turn", font=(FAMILY, -size, "bold"))
        self.log.see("end")

    def log_clear(self) -> None:
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.configure(state="disabled")

    def log_append(self, lines: list[tuple[str, str]]) -> None:
        self.log.configure(state="normal")
        for line, tag in lines:
            self.log.insert("end", line + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def open_menu(self, at) -> None:
        app = self.app
        menu = tk.Menu(app.root, tearoff=0)
        delay = tk.Menu(menu, tearoff=0)
        for ms in (0, 150, 300, 450, 600, 1000, 2000):
            delay.add_radiobutton(label=f"{ms / 1000:.2f} s" if ms else "No delay", variable=app.delay, value=ms)
        menu.add_cascade(label="Bot delay", menu=delay)
        wait = tk.Menu(menu, tearoff=0)
        for value, label in STEPPING:
            wait.add_radiobutton(label=label, variable=app.stepping, value=value, command=app.stepping_changed)
        menu.add_cascade(label="Wait for Next", menu=wait)
        pace = tk.Menu(menu, tearoff=0)
        for value, label in PACES:
            pace.add_radiobutton(label=label, variable=app.pace, value=value)
        menu.add_cascade(label="Reading time without Next", menu=pace)
        menu.add_command(label="Resume the bots" if app.paused.get() else "Pause the bots", command=app.toggle_pause)
        menu.add_separator()
        if app.session is not None and app.session.over:
            menu.add_command(label="Final scores", command=app.show_scores)
        menu.add_command(label="New game...", command=app.new_game)
        menu.add_command(label="Who's who", command=app.show_who)
        menu.add_command(label="Hide the speech bubbles" if app.talking.get() else "Show the speech bubbles",
                         command=app.toggle_talk)
        menu.add_checkbutton(label="Smoke, trucks and gulls", variable=app.lively, command=app.ambience.switched)
        menu.add_command(label="Rules", command=open_rules)
        menu.add_command(label="Keyboard shortcuts  (?)", command=app.show_shortcuts)
        app.menu = menu
        app.menu_entries = [("Pause", app.toggle_pause), ("New game...", app.new_game),
                            ("Who's who", app.show_who), ("Speech bubbles", app.toggle_talk), ("Rules", open_rules),
                            ("Keyboard shortcuts", app.show_shortcuts)]
        x, y = app.renderer.to_canvas(*at)
        app.post_menu(menu, app.canvas.winfo_rootx() + int(x - app.canvas.canvasx(0)),
                      app.canvas.winfo_rooty() + int(y - app.canvas.canvasy(0)))


@dataclass(frozen=True)
class _Note:
    """A line of the recap that is no step of its own (yet)."""
    seat: int
    parts: tuple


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


def _hex(name: str) -> str:
    return "#%02x%02x%02x" % M[name]


def _clip(label: str, font: tkfont.Font, width: float) -> str:
    """The label cut with an ellipsis to fit `width` screen pixels."""
    if font.measure(label) <= width:
        return label
    while label and font.measure(label + "…") > width:
        label = label[:-1]
    return label + "…"


RULES = Path(__file__).resolve().parents[1] / "HOW_TO_PLAY.md"


def open_rules() -> None:
    path = RULES if RULES.is_file() else RULES.parent / "README.md"
    try:
        os.startfile(path)                       # type: ignore[attr-defined]  (Windows)
    except (AttributeError, OSError):
        webbrowser.open(path.as_uri())
