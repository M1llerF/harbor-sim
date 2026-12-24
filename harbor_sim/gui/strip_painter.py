"""Paints the control strip, 640 x 28 logical pixels.

Pixel art like the table, words and all. Blocks, left to right:

  turn      whose turn (their badge), TURN n, the three turn steps, the actions left. While a rival
            plays, their colour's name and the turn's number
  toolbar   the seven actions, dimmed when not possible now (the reason shows on hover). While an
            action runs, the flow bar takes the toolbar and context: its badge, the prompt, the
            step's options, Done, Back, Cancel. While a rival plays, the turn's recap, step by step
  context   LOAN / REPAY / LOAD, when possible
  supply    containers and factories left per colour, warehouses and loan cards left
  score     your scoring card
  end       UNDO and END TURN, or NEXT (Space) while a rival plays
  menu      LOG and the menu

`StripPainter` paints what it is told and records its hotspots (data: what each button starts).
What to show is decided in strip_view.py."""

from __future__ import annotations

from typing import Optional

import numpy as np

from .. import components as C
from ..interact.flow_run import CardAction
from ..interact.pieces import WAREHOUSE, Token, container, factory
from . import lettering
from .keys import KEY_OF
from .pixels import pixels
from .sheet import PLAYER_PLATE, Sheet
from .tools.pixel.art import container_island as ci
from .tools.pixel.art.emblems import badge
from .tools.pixel.art.master import MASTER as M
from .tools.pixel.art.offshore_bank import raised, rect, text

A = CardAction
SW, SH = 640, 28
TOP = 332                                    # the strip's row on the table
BLOCKS = dict(turn=(2, 58), toolbar=(62, 293), context=(297, 329), supply=(333, 484), score=(488, 552),
              end=(556, 613), menu=(617, 638))
BUTTON_GAP = 2
FLOW_X = (BLOCKS["toolbar"][0], BLOCKS["context"][1])
TOOLBAR = ((A.BUILD, "BUILD", "build"), (A.PRODUCE, "MAKE", "make"), (A.FACTORY_PURCHASE, "BUY-F", "buyf"),
           (A.HARBOR_PURCHASE, "BUY-H", "buyh"), (A.SAIL, "SAIL", "sail"), (A.REPRICE, "PRICE", "price"),
           (A.CALL_BANK, "BANK", "bank"))
SAYS = {A.BUILD: "Build: a factory of a new colour, or a warehouse. Both give you more room",
        A.PRODUCE: "Make goods: each of your factories makes one container",
        A.FACTORY_PURCHASE: "Buy from a factory: a rival's goods, to sell them in your harbor",
        A.HARBOR_PURCHASE: "Buy from a harbor: onto your ship, from the harbor where it lies",
        A.SAIL: "Sail: to a rival's harbor to buy, to the Bank, or to Container Island to sell your cargo",
        A.REPRICE: "Change prices in one of your stores",
        A.CALL_BANK: "Call the Bank: bid money for its containers, or containers for its money",
        A.TAKE_LOAN: f"Take a loan: ${C.LOAN_AMOUNT} now, ${C.LOAN_INTEREST} interest every turn", A.REPAY_LOAN: "Pay back a loan",
        A.LOAD: "Load what you won at the Bank onto your ship"}
CONTEXT = ((A.TAKE_LOAN, "LOAN", "yellow"), (A.REPAY_LOAN, "REPAY", "green"), (A.LOAD, "LOAD", "yellow"))
FLOW_TITLE = {A.BUILD: ("BUILD", "build"), A.PRODUCE: ("MAKE", "make"), A.FACTORY_PURCHASE: ("BUY-F", "buyf"),
              A.HARBOR_PURCHASE: ("BUY-H", "buyh"), A.SAIL: ("SAIL", "sail"), A.REPRICE: ("PRICE", "price"),
              A.CALL_BANK: ("BANK", "bank"), A.LOAD: ("LOAD", "sail"), A.BID: ("BID", "price"),
              A.OUTCOME: ("BID", "price"), A.RESHELVE: ("PRICE", "price"), A.PLACE_IN_BANK: ("BANK", "bank"),
              A.SEIZE: ("BANK", "bank"), A.TAKE_LOAN: ("LOAN", "price"), A.REPAY_LOAN: ("LOAN", "price")}
ICONS = {   # 12 x 11: k main stroke, y accent, w light, r rim, c a container's colour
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


class StripPainter(Sheet):
    """One strip, painted at 1x: `rgba`, its `hot` buttons in table pixels, and `pieces`: (name, token,
    picture, x, y) for the supply pieces drawn as their own sprites."""

    def __init__(self):
        super().__init__(SW, SH)
        self.pieces: list[tuple[str, Token, np.ndarray, int, int]] = []
        self.box(0, 0, SW, 1, "ink")
        self.box(0, 1, SW, 2, "asphalt")

    def spot(self, x0, y0, x1, y1, name, **kw) -> None:
        super().spot(x0, TOP + y0, x1, TOP + y1, name, **kw)

    # --- pieces ----------------------------------------------------------------------------------
    def tool(self, x0, x1, label=None, icon=None, state="on", y0=2, y1=26):
        """A button with a picture, capitals or both."""
        ink = self.plate(x0, y0, x1, y1, state)
        cx = (x0 + x1) // 2
        if icon:
            rows = ICONS[icon] if isinstance(icon, str) else icon
            cmap = {"k": ink, "y": "yellow" if state != "off" else "steel", "w": "grey1" if state != "off" else "steel",
                    "r": "ink", "c": "red" if state != "off" else "steel_dk"}
            self.cv.blit(cx - len(rows[0]) // 2, y0 + 2, rows, cmap, shadow=())
        if label:
            self.caps(label, cx + 1, y1 - 10 if icon else (y0 + y1) // 2 - 4, ink)

    def chip(self, x0, x1, y0, label, colour="yellow", on=True):
        if not on:
            colour = "asphalt"
        raised(self.cv, x0, y0, x1, y0 + 9, y0 + 11, colour, colour + "_dk" if colour + "_dk" in M else "ink")
        text(self.cv, label, (x0 + x1) // 2 + 1, y0 + 1, "ink" if on else "steel", anchor="mt")

    # --- blocks ----------------------------------------------------------------------------------
    def turn(self, player: str, number: int, step: int, actions_left: int, named: bool = False):
        """`named`: the company at the controls instead of the turn's number, where several people play."""
        x0, x1 = BLOCKS["turn"]
        if named:
            self.box(x0, 2, x1, 14, PLAYER_PLATE.get(player, player))
        badge(self.cv, x0 + 2, 4, player)
        text(self.cv, player.upper() if named else f"TURN {number}", x0 + 15, 5, "white")
        for i in range(3):                                    # turn steps: interest, auction, actions
            bx = x0 + 2 + i * 10
            now = "now" if i + 1 == step else ("done" if i + 1 < step else "next")
            box = rect(self.cv, bx, 16, bx + 9, 25)
            self.cv.paint(box, {"now": "yellow", "done": "steel_dk", "next": "asphalt"}[now])
            self.cv.paint(box & ~ci.erode(box, 1), "ink")
            text(self.cv, str(i + 1), bx + 5, 17, {"now": "ink", "done": "grey3", "next": "steel"}[now], anchor="mt")
        self.spot(x0, 14, x0 + 32, 26, "Turn steps",
                  tip="Each turn: 1 pay loan interest, 2 win a Bank auction you started, 3 take two actions.")
        for i in range(2):                                    # actions left: a lit token is still to use
            tx = x0 + 38 + i * 9
            tok = rect(self.cv, tx, 17, tx + 7, 24)
            self.cv.paint(tok & ~ci.erode(tok, 1), "ink")
            self.cv.paint(ci.erode(tok, 1), "orange" if i < actions_left else "asphalt")
        self.spot(x0 + 36, 15, x0 + 56, 26, "Actions left", tip=f"{actions_left} of 2 actions left this turn.")

    def rival(self, player: str, words: str):
        """The turn block while a rival plays, or while a person answers in a rival's turn."""
        x0, x1 = BLOCKS["turn"]
        self.cv.paint(rect(self.cv, x0, 2, x1, 26), PLAYER_PLATE.get(player, player))
        self.cv.paint(rect(self.cv, x0, 2, x1, 3), "white")
        badge(self.cv, x0 + 3, 9, player)
        text(self.cv, player.upper(), x0 + 17, 5, "white")
        lettering.stamp(self.a, words, x0 + 17, 15, M["white"])

    def recap(self, steps, players, note: str = "", fresh: int = 0):
        """The turn told step by step, numbered as on the board, or `note` when there is nothing to tell yet.
        The first `fresh` steps were seen before and stand back. Where a long turn has no room, a button
        counts the earlier steps and opens the log at that turn."""
        x0, x1 = FLOW_X
        self.cv.paint(rect(self.cv, x0, 2, x1, 26), "asphalt_dk")
        if not steps:
            lettering.stamp(self.a, note, x0 + 5, 9, M["grey1"])
            return
        told = list(enumerate(steps, start=1))
        for hidden, space in ((0, 6), (0, 3), *((k, 1) for k in range(len(told)))):     # a long turn stands closer
            label = f"{hidden} earlier" if hidden else ""
            rows, x = [[]], x0 + 3 + (self.button_width(label) + 5 if hidden else 0)
            for number, step in told[hidden:]:
                w = 10 + sum(self.part_width(part) + 3 for part in step.parts)
                if x + w > x1 and rows[-1]:
                    rows.append([])
                    x = x0 + 3
                rows[-1].append((x, number, step))
                x += w + space
            if len(rows) <= 2:
                break
        if hidden:
            self.button(x0 + 2, 2 if len(rows) > 1 else 7, label, "hot", command="log", value="turn",
                        tip="The whole turn, in the log (G)")
        for k, row in enumerate(rows):
            y = 3 + 12 * k if len(rows) > 1 else 9
            for x, number, step in row:
                self._step(x, y, number, step, players, seen=number <= fresh)

    def _step(self, x: int, y: int, number: int, step, players, seen: bool = False) -> None:
        actor = players[step.seat].color.value
        self.number(number, x, y, "steel_dk" if seen else actor)
        x += 10
        for part in step.parts:
            x = 3 + self.part(part, x, y + 1, lambda seat: players[seat].color.value,
                              *(("grey3", "grey3") if seen else ("white", "yellow")))

    def next(self, ready: bool):
        """The end block while a rival plays: NEXT, lit when the turn is over and waiting for you."""
        x0, x1 = BLOCKS["end"]
        raised(self.cv, x0, 2, x1, 24, 26, "yellow" if ready else "asphalt", "yellow_dk" if ready else "ink")
        ink = "ink" if ready else "grey2"
        text(self.cv, "NEXT", x0 + 16, 5, ink, anchor="mt")
        for k in range(4):                       # an arrow head
            self.cv.paint(rect(self.cv, x0 + 38 + k, 5 + k, x0 + 40 + k, 12 - k), ink)
        lettering.stamp(self.a, "Space", x0 + 5, 14, M[ink])
        self.spot(x0, 2, x1, 26, "Next", command="next",
                  tip="The rivals play by themselves. NEXT goes on to what they do next (Space). Shift+Space: to the end of this turn"
                  if ready else "A rival is thinking. NEXT skips the wait (Space)")

    def toolbar(self, states: dict, reasons: dict, going_on: Optional[CardAction] = None):
        """The actions. `going_on`: the purchase under way, lit, with everything else ready to follow it."""
        x0, _ = BLOCKS["toolbar"]
        for i, (action, label, icon) in enumerate(TOOLBAR):
            bx = x0 + i * 33
            if action is going_on:
                self.tool(bx, bx + 32, label, icon, "hot")
                self.spot(bx, 2, bx + 32, 26, action.value, command="done", tip="Stop buying (Enter)")
                continue
            state = states.get(action, "on")
            self.tool(bx, bx + 32, label, icon, state)
            tip = reasons.get(action) or f"{SAYS[action]} ({KEY_OF[action]})."
            self.words(KEY_OF[action], bx + 3, 4, "grey2" if state != "off" else "steel")
            self.spot(bx, 2, bx + 32, 26, action.value, action=action, tip=tip, enabled=state != "off")

    def context(self, chips):
        x0, x1 = BLOCKS["context"]
        for i, (action, label, colour, extra) in enumerate(chips):
            self.chip(x0, x1, 3 + i * 12, label, colour)
            self.spot(x0, 3 + i * 12, x1, 14 + i * 12, action.value, action=action, value=extra, tip=SAYS[action] + ".")

    def supply(self, containers: dict, factories: dict, warehouses: int, loans: int):
        """Containers and factories left per colour. The pieces are their own sprites, so they drag."""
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
        self.spot(x0, 2, BLOCKS["supply"][1], 26, "Supply",
                  tip="The supply: containers and factories left per colour, warehouses, loan cards.")

    def _piece(self, name, token, rows, cmap, x, y, present):
        if not present:                          # none left: drawn dim on the strip, nothing to drag
            self.cv.blit(x, y, rows, {k: "steel_dk" for k in cmap} | {"k": "steel_dk"}, shadow=())
            return
        self.pieces.append((name, token, pixels(rows, cmap), x, TOP + y))

    def covered_card(self, colour):
        """The scoring card face down, in its owner's colour, where several people share the screen."""
        x0, x1 = BLOCKS["score"]
        raised(self.cv, x0, 2, x1, 24, 26, PLAYER_PLATE.get(colour, colour), "ink")
        for line, y in ((colour.upper(), 5), ("CARD", 14)):
            text(self.cv, line, (x0 + x1) // 2 + 1, y, "white", anchor="mt")
        self.spot(x0, 2, x1, 26, "Scoring card", command="card",
                  tip=f"{colour.title()}'s scoring card, face down. Click to look at it (V).")

    def score(self, card, turns=False):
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
        self.spot(x0, 2, x1, 26, "Scoring card", tip="Your scoring card: what each colour on Container Island is "
                  "worth at the end (the 10/5 colour is worth 10 only if you have all five colours there)."
                  + (" Click to cover it (V)." if turns else ""), command="card" if turns else "")

    def focus(self, name: str) -> None:
        """A frame round the button that has the keyboard."""
        hot = next((hot for hot in self.hot if hot.name == name), None)
        if hot is None:
            return
        x0, y0, x1, y1 = (round(v) for v in (hot.rect.x0, hot.rect.y0 - TOP, hot.rect.x1, hot.rect.y1 - TOP))
        for box in ((x0, y0, x1, y0 + 2), (x0, y1 - 2, x1, y1), (x0, y0, x0 + 2, y1), (x1 - 2, y0, x1, y1)):
            self.box(*box, "white")

    def end(self, can_undo=True, can_end=True, why=""):
        x0, x1 = BLOCKS["end"]
        self.tool(x0, x0 + 25, "UNDO", [r.ljust(9) for r in UNDO], "on" if can_undo else "off")
        self.spot(x0, 2, x0 + 25, 26, "Undo", command="undo", tip="Take back the last move (Backspace)" if can_undo else "There is nothing to undo.",
                  enabled=can_undo)
        ex = x0 + 28
        raised(self.cv, ex, 2, x1, 24, 26, "yellow" if can_end else "asphalt_dk", "yellow_dk" if can_end else "ink")
        ink = "ink" if can_end else "steel"
        text(self.cv, "END", (ex + x1) // 2 + 1, 5, ink, anchor="mt")
        text(self.cv, "TURN", (ex + x1) // 2 + 1, 14, ink, anchor="mt")
        self.spot(ex, 2, x1, 26, "End turn", action=A.END_TURN, tip="End your turn (E)" if can_end else why, enabled=can_end)

    def menu(self, log_open=False):
        x0, x1 = BLOCKS["menu"]
        self.tool(x0, x1, "LOG", state="hot" if log_open else "on", y0=2, y1=14)
        self.spot(x0, 2, x1, 14, "Log", command="log", tip="The game log (G)")
        self.tool(x0, x1, icon=[r.ljust(7) for r in MENU], state="on", y0=15, y1=26)
        self.spot(x0, 15, x1, 26, "Menu", command="menu", tip="Menu (Esc or F10): new game, rules, shortcuts, and how fast the bots play")

    def flow(self, icon, title, prompt, extra, players, buttons, keys=""):
        """The flow bar over the toolbar and context: the action's badge, the prompt with its figures (`extra`,
        a recap's parts), then buttons (label, state, command, value, tip) right-aligned under it, and left of them what
        the digit `keys` do, if there is room."""
        x0, x1 = FLOW_X
        self.box(x0, 2, x1, 26, "ink")
        self.box(x0 + 1, 3, x1 - 1, 25, "asphalt")
        self.box(x0 + 1, 3, x1 - 1, 4, "yellow")
        self.tool(x0 + 2, x0 + 32, title, icon, "hot", y0=4, y1=25)
        figures = sum(self.part_width(part) + 3 for part in extra)
        self.words(lettering.clip(prompt, x1 - x0 - 42 - figures), x0 + 37, 4, "white")
        x = x1 - 2 - figures
        for part in extra:
            x = 3 + self.part(part, x, 4, lambda seat: players[seat].color.value, ink="yellow")
        bx = x1 - 2
        for label, state, command, value, tip in reversed(buttons):
            bx -= self.button_width(label)
            self.button(bx, 13, label, state, command=command, value=value, tip=tip)
            bx -= BUTTON_GAP
        if lettering.width(keys) <= bx - x0 - 40:
            self.words(keys, x0 + 37, 15, "grey1")

    def status(self, line: str, detail: str = "", colour: str = "grey1"):
        """The toolbar's place while there is nothing to do: what is going on."""
        x0, x1 = FLOW_X
        self.box(x0, 2, x1, 26, "asphalt_dk")
        self.words(lettering.clip(line, x1 - x0 - 6), x0 + 4, 4 if detail else 9, colour)
        if detail:
            self.words(lettering.clip(detail, x1 - x0 - 6), x0 + 4, 15, "grey2")


def fits(labels, room: int) -> bool:
    """Whether buttons with these labels stand side by side in `room` pixels."""
    return sum(Sheet.button_width(label) + BUTTON_GAP for label in labels) <= room
