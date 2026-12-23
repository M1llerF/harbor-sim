"""The command line of `python -m harbor_sim.gui`: reads the options, opens the window, starts the game."""

from __future__ import annotations

import argparse
import random
import sys
import tkinter as tk
from typing import Optional, Sequence

from ..interact.bots import BOT_KINDS, house_bot_problem
from ..interact.session import GameConfig
from .app import HarborApp
from .dialogs import deal_companies
from .hours import CHOICES
from .scenes import SCENES, seating
from .skins import DEFAULT_SKIN, SKINS

DEMO_DELAY_MS = 15


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m harbor_sim.gui", description="Play Harbor Sim against bots.")
    parser.add_argument("--demo", action="store_true", help="all seats are bots; play to the end automatically")
    parser.add_argument("--auto-close", action="store_true", help="close the window when the game ends")
    parser.add_argument("--players", type=int, default=4, choices=(3, 4, 5), help="players in a --demo game")
    parser.add_argument("--seed", type=int, default=None, help="seed for a --demo game")
    parser.add_argument("--bot", choices=tuple(BOT_KINDS), default="heuristic", help="who plays a --demo game")
    parser.add_argument("--delay", type=int, default=None, help="bot delay in ms (default 450, or 15 with --demo)")
    parser.add_argument("--postscript", help="save the table as PostScript at the end of the game")
    parser.add_argument("--skin", choices=tuple(SKINS), default=DEFAULT_SKIN,
                        help=f"the table's look (default {DEFAULT_SKIN}; photo if its images are not built)")
    parser.add_argument("--scene", choices=tuple(SCENES), help="show one of the harbor's small scenes again and again")
    parser.add_argument("--time", choices=[choice for choice, _ in CHOICES], default="cycle", help="the time of day")
    return parser.parse_args(argv)


def use_screen_pixels() -> None:
    """On Windows, draw at the screen's real resolution instead of being scaled up and blurred."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    if args.demo and args.bot == "house" and (problem := house_bot_problem()):
        print(f"The house bot cannot play here: {problem.rstrip('.')}. Try --bot heuristic.", file=sys.stderr)
        return 1
    use_screen_pixels()
    root = tk.Tk()
    delay = args.delay if args.delay is not None else (DEMO_DELAY_MS if args.demo else 450)
    app = HarborApp(root, delay_ms=delay, auto_close=args.auto_close, postscript=args.postscript, skin=args.skin,
                    stepping="off" if args.demo else "move", lively=True)
    app.ambience.only = args.scene
    app.hours.set(args.time)
    if args.demo:
        rng = random.Random(None if args.seed is None else f"companies {args.seed}")     # a seeded demo looks the same again
        config = GameConfig(players=args.players, human_seat=None, bots=[args.bot] * args.players, seed=args.seed,
                            colors=seating(args.scene, args.players) or tuple(deal_companies(rng)[:args.players]))
        root.after(50, lambda: app.start(config))
    else:
        root.after(50, app.new_game)
    root.mainloop()
    return 1 if app.errors else 0
