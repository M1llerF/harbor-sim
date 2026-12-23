"""An exam on what the window shows: can a reader of the screen tell who did what?

A fixed game is played in the real window (fully transparent and behind the others, so it disturbs nobody) and photographed.
A judge that sees only the pictures answers the same questions about each rival's turn, and `mark` compares the
answers with what the engine says happened. Run it before and after a change to the window: the same seed gives
the same turns, so the marks compare like with like.

    python -m harbor_sim.gui.tools.turn_exam take OUT [--film]    pictures, questions.md and key.json
    python -m harbor_sim.gui.tools.turn_exam mark OUT ANSWERS     the score per question and the misses

`--film` keeps a picture of every stop when Next goes move by move; without it turns are shown whole, one
picture each. Never show a judge key.json."""

from __future__ import annotations

import argparse
import ctypes
import json
import tkinter as tk
from collections import Counter
from pathlib import Path

from PIL import Image

from ... import moves as mv
from ...agents import HeuristicAgent, HeuristicParams
from ...events import CashPaid, ContainersMoved, TurnStarted
from ...interact.bots import load_evolved_params
from ...interact.session import GameConfig
from ...movegen import legal_moves
from ...state import Location
from ...view import observe
from ...zones import ZoneKind as Z
from ..app import HarborApp
from ..launch import use_screen_pixels

SIZE = (1920, 1080)
ACTIONS = {mv.BuildFactory: "build factory", mv.BuildWarehouse: "build warehouse", mv.Produce: "produce",
           mv.FactoryPurchase: "buy from factory", mv.HarborPurchase: "buy from harbor", mv.LoadFromBank: "load from bank",
           mv.Sail: "sail", mv.Reprice: "reprice", mv.StartBankAuction: "bank bid", mv.RaiseBankBid: "bank bid",
           mv.TakeLoan: "take loan", mv.RepayLoan: "repay loan"}
QUESTIONS = f"""# What happened in each turn?

The pictures show a harbor trading game for 4 companies: Orange (the person at this screen), Purple, Teal and Pink.
Each has a board: factories with a priced factory store, warehouses with a priced harbor store, and money. Ships sail
between the open sea, players' harbors, the Offshore Bank and Container Island. A player's turn is up to two actions.
Pictures are named turn-NN-K.png: turn NN, picture K of that turn, in order. Nothing else tells you what happened.

For every turn answer, from its pictures alone (you may compare with the turns before it):
- "player": whose turn it was: "orange", "purple", "teal" or "pink".
- "actions": what that player did, in order, a list from: {', '.join(sorted(set(ACTIONS.values())))}.
  Sailing to a harbor and buying there is two entries: "sail", "buy from harbor" (the same with "load from bank").
- "gained": containers that player made, bought or loaded this turn, by colour, e.g. {{"red": 2, "blue": 1}}; {{}} if none.
- "seller": the company whose factory store or harbor store they bought from, or "none".
- "money": the change in that player's money over the turn in dollars, e.g. -7 or 12 (leave out loan interest).
- "ship": where their ship was at the end: "sea", "island", "bank", or a company's harbor as "purple harbor".
- "delivery": who got the cargo if it was a delivery to Container Island, or "none".
- "bid": the winning price of that delivery, or 0.
If you cannot tell, answer null. Do not guess wildly: null and a wrong answer both score 0, but say what you see.

Write JSON: {{"NN": {{"player": ..., "actions": [...], "gained": {{...}}, "seller": ..., "money": ..., "ship": ...,
"delivery": ..., "bid": ...}}, ...}}
"""
FIELDS = ("player", "actions", "gained", "seller", "money", "ship", "delivery", "bid")


def photograph(root: tk.Tk) -> Image.Image:
    """The window's own picture, even while it is hidden (Windows' PrintWindow)."""
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    for name in ("GetWindowDC", "CreateCompatibleDC", "CreateCompatibleBitmap", "SelectObject"):
        getattr(user if name == "GetWindowDC" else gdi, name).restype = ctypes.c_void_p
    window = ctypes.c_void_p(int(root.frame(), 16))
    width, height = root.winfo_width(), root.winfo_height()
    screen = ctypes.c_void_p(user.GetWindowDC(window))
    memory = ctypes.c_void_p(gdi.CreateCompatibleDC(screen))
    bitmap = ctypes.c_void_p(gdi.CreateCompatibleBitmap(screen, width, height))
    gdi.SelectObject(memory, bitmap)
    user.PrintWindow(window, memory, 2)
    header = (ctypes.c_uint32 * 10)(40, width, 2 ** 32 - height, 1 | 32 << 16, 0, 0, 0, 0, 0, 0)
    pixels = ctypes.create_string_buffer(width * height * 4)
    gdi.GetDIBits(memory, bitmap, 0, height, pixels, header, 0)
    gdi.DeleteObject(bitmap), gdi.DeleteDC(memory), user.ReleaseDC(window, screen)
    return Image.frombuffer("RGB", (width, height), pixels, "raw", "BGRX", 0, 1).copy()


class Turn:
    """One player's turn as the engine saw it, for the key."""

    def __init__(self, state):
        self.number, self.seat = state.turn, state.current
        self.actions, self.gained, self.seller = [], Counter(), "none"
        self.money, self.delivery, self.bid = 0, "none", 0

    def add(self, before, actor, move, events, colour) -> None:
        if actor == self.seat and type(move) in ACTIONS:
            self.actions.append(ACTIONS[type(move)])
            anchor = getattr(move, "anchor", None)
            if anchor is not None:
                self.actions.append(ACTIONS[type(anchor)])
        if isinstance(move, mv.AcceptBid):
            self.delivery, self.bid = colour[move.winner], before.delivery.bids[move.winner]
        elif isinstance(move, mv.BuyOut):
            self.delivery, self.bid = colour[actor], max(before.delivery.bids.values())
        for event in events:
            if isinstance(event, TurnStarted):
                break
            if isinstance(event, CashPaid):
                self.money += event.amount * ((event.payee == (Z.PURSE, self.seat, None)) - (event.payer == (Z.PURSE, self.seat, None)))
            elif isinstance(event, ContainersMoved) and actor == self.seat:
                bought = event.src.kind in (Z.FACTORY_LOT, Z.HARBOR_LOT) and event.src.owner != self.seat
                if bought:
                    self.seller = colour[event.src.owner]
                if bought or event.src.kind in (Z.SUPPLY, Z.BANK_HOLDING):
                    self.gained.update({c.value: n for c, n in event.bag.counter().items() if n})

    def key(self, state, colour) -> dict:
        ship = state.players[self.seat].ship
        where = {Location.OCEAN: "sea", Location.CONTAINER_ISLAND: "island", Location.BANK: "bank"}.get(ship.location)
        return {"player": colour[self.seat], "actions": self.actions, "gained": dict(self.gained), "seller": self.seller,
                "money": self.money, "ship": where or f"{colour[ship.harbor_owner]} harbor", "delivery": self.delivery,
                "bid": self.bid}


def take(out: Path, film: bool, seed: int, first: int, count: int) -> None:
    out.mkdir(parents=True, exist_ok=True)
    use_screen_pixels()
    root = tk.Tk()
    root.overrideredirect(True)
    app = HarborApp(root, delay_ms=0, auto_close=True, stepping="move" if film else "turn")
    root.minsize(1, 1)
    root.geometry(f"{SIZE[0]}x{SIZE[1]}+0+0")
    root.attributes("-alpha", 0.0)      # Windows paints it, but nobody sees it
    root.lower()
    root.update()
    evolved = "evolved" if load_evolved_params()[0] is not None else "heuristic"
    app.start(GameConfig(players=4, human_seat=0, bots=["heuristic", "heuristic", evolved, "heuristic"], seed=seed))
    app._cancel_tick()
    session, person = app.session, HeuristicAgent(HeuristicParams(), seed)
    colour = [p.color.value for p in session.committed.players]
    key: dict[str, dict] = {}
    turn, pictures, asked = Turn(session.committed), [], 0
    while asked < count and not session.over:
        if app.holding:                          # the last turn has been read
            app.next()
            app._cancel_tick()
        before, actor = session.state, session.actor
        if actor == session.human:
            move = person.choose(observe(before, actor), legal_moves(before, session.human_pricing))
            session.play(move)
        else:
            move = session.bot_step()
        events = session.last_events
        app._after_bot()
        app._cancel_tick()
        app.animator.finish()
        root.update()
        turn.add(before, actor, move, events, colour)
        watched = turn.number >= first and turn.seat != session.human
        if watched and film and app.holding:
            pictures.append(photograph(root))
        if any(isinstance(event, TurnStarted) for event in events):
            if watched and turn.actions:
                for k, picture in enumerate(pictures if film else [photograph(root)], start=1):
                    picture.save(out / f"turn-{turn.number:02d}-{k}.png")
                key[str(turn.number)] = turn.key(session.state, colour)
                asked += 1
            turn, pictures = Turn(session.state), []
    (out / "key.json").write_text(json.dumps(key, indent=1), encoding="utf-8")
    (out / "questions.md").write_text(QUESTIONS, encoding="utf-8")
    root.destroy()
    print(f"{len(key)} turns, {len(list(out.glob('turn-*.png')))} pictures in {out}")


def mark(out: Path, answers: Path) -> None:
    key = json.loads((out / "key.json").read_text(encoding="utf-8"))
    given = {str(int(k)): v for k, v in json.loads(answers.read_text(encoding="utf-8")).items()}
    right: Counter = Counter()
    for number, truth in key.items():
        said = given.get(number, {})
        for name in FIELDS:
            answer = said.get(name)
            if name == "gained" and isinstance(answer, dict):
                answer = {c: n for c, n in answer.items() if n}
            if answer == truth[name]:
                right[name] += 1
            else:
                print(f"turn {number} {name}: said {answer!r}, was {truth[name]!r}")
    for name in FIELDS:
        print(f"{name:9} {right[name]:3} of {len(key)}")
    print(f"total     {sum(right.values())} of {len(key) * len(FIELDS)} ({sum(right.values()) / len(key) / len(FIELDS):.0%})")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("take", "mark"))
    parser.add_argument("out", type=Path)
    parser.add_argument("answers", type=Path, nargs="?")
    parser.add_argument("--film", action="store_true")
    parser.add_argument("--seed", type=int, default=2)
    parser.add_argument("--first", type=int, default=37, help="the first turn asked about")
    parser.add_argument("--count", type=int, default=12)
    args = parser.parse_args()
    if args.what == "take":
        take(args.out, args.film, args.seed, args.first, args.count)
    else:
        mark(args.out, args.answers)


if __name__ == "__main__":
    main()
