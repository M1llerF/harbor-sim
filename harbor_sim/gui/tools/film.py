"""Films the running window with a stepped clock, for checking movement.

The window is transparent and behind the others. Time only passes when `Film.wait` says so, so a film of a seed
is the same every time and takes no longer than its pictures.

    python -m harbor_sim.gui.tools.film moves OUT [--seeds 1 2 3] [--players 3]     one sheet per kind of move
    python -m harbor_sim.gui.tools.film life OUT [--only truck gull] [--time night] one sheet per scene"""

from __future__ import annotations

import argparse
import heapq
import itertools
import tkinter as tk
from pathlib import Path
from typing import Callable, Optional

from PIL import Image, ImageChops, ImageDraw

from ...components import PlayerColor
from ...events import Built, CashPaid, ContainersMoved, ShipMoved
from ...interact.session import GameConfig
from ...movegen import legal_moves
from ...moves import RepayLoan, Reprice, TakeLoan
from ..app import HarborApp
from ..art_layout import SEATS
from ..scenes import SCENES
from ..stage import PICTURES, STILL
from .pixel.art.frames import LEVIATHAN
from .pixel.art.table import QUAY
from .turn_exam import photograph

SIZE = (640, 360)
WINDOW = (664, 384)          # a little larger, so no scroll bars show
PHOTO_SCALE = 3              # the photo table does not get smaller than this window
DELAY = 700
RARE = (TakeLoan, Reprice, RepayLoan)      # moves the bots seldom choose, which `moves` plays for them once


class Clock:
    """Stands in for tkinter's timers: callbacks run in order as `advance` passes their time."""

    def __init__(self):
        self.now, self.queue, self.dead, self.ids = 0, [], set(), itertools.count(1)

    def after(self, widget, ms, func=None, *args):
        name = f"film#{next(self.ids)}"
        heapq.heappush(self.queue, (self.now + int(ms), int(name[5:]), func, args))
        return name

    def cancel(self, widget, name):
        self.dead.add(name)

    def advance(self, ms: int) -> None:
        end = self.now + ms
        while self.queue and self.queue[0][0] <= end:
            when, number, func, args = heapq.heappop(self.queue)
            self.now = max(self.now, when)
            if f"film#{number}" not in self.dead and func is not None:
                func(*args)
        self.now = end


class Film:
    def __init__(self, seed: int = 1, colours: Optional[list[str]] = None, players: int = 4, scale: int = 1,
                 human: Optional[int] = None):
        self.clock, self.scale = Clock(), scale
        self.saved = tk.Misc.after, tk.Misc.after_cancel
        tk.Misc.after = lambda w, ms, func=None, *args: self.clock.after(w, ms, func, *args)
        tk.Misc.after_cancel = lambda w, name: self.clock.cancel(w, name)
        self.root = tk.Tk()
        self.root.overrideredirect(True)
        self.app = HarborApp(self.root, delay_ms=0, auto_close=True, stepping="off", lively=True)
        self.root.minsize(1, 1)
        self.root.geometry(f"{WINDOW[0] * scale}x{WINDOW[1] * scale}+0+0")
        self.root.attributes("-alpha", 0.0)
        self.root.lower()
        self.root.update()
        self.app.start(GameConfig(players=players, human_seat=human, bots=["heuristic"] * players, seed=seed,
                                  colors=[PlayerColor(c) for c in colours] if colours else None))
        self.app._cancel_tick()
        self.session = self.app.session

    def close(self) -> None:
        self.root.destroy()
        tk.Misc.after, tk.Misc.after_cancel = self.saved

    def picture(self) -> Image.Image:
        self.root.update()
        return photograph(self.root).crop((0, 0, *(side * self.scale for side in SIZE)))

    def wait(self, ms: int) -> None:
        self.clock.advance(ms)

    def step(self, wanted: Callable[[tuple], bool] = lambda events: False, move=None) -> bool:
        """One bot move, or the one given. If its events are wanted it starts to play at normal speed, else it is
        shown at once."""
        self.session.bot_play(move or self.session.bot_choice()())
        film = wanted(self.session.last_events)
        self.app.delay.set(DELAY if film else 0)
        self.app._after_bot()
        self.app._cancel_tick()
        self.app.holding = False
        return film

    def shots(self, count: int, every: int) -> list[Image.Image]:
        found = [self.picture()]
        for _ in range(count - 1):
            self.wait(every)
            found.append(self.picture())
        return found


def sheet(rows: list[tuple[str, list[Image.Image]]], columns: int, zoom: int = 1) -> Image.Image:
    """Pictures in rows with their names above."""
    w, h = max(p.width for _, ps in rows for p in ps) * zoom, max(p.height for _, ps in rows for p in ps) * zoom
    lines = [(name if k == 0 else "", ps[k:k + columns]) for name, ps in rows for k in range(0, len(ps), columns)]
    out = Image.new("RGB", (columns * (w + 4), len(lines) * (h + 16)), (24, 24, 28))
    draw = ImageDraw.Draw(out)
    for r, (name, ps) in enumerate(lines):
        draw.text((3, r * (h + 16) + 2), name, fill=(255, 255, 255))
        for c, p in enumerate(ps):
            out.paste(p.resize((p.width * zoom, p.height * zoom), Image.NEAREST), (c * (w + 4), r * (h + 16) + 14))
    return out


def busy(pictures: list[Image.Image], margin: int = 12) -> list[Image.Image]:
    """The pictures cut to the part of the table where something changes. The strip below it does not count."""
    w, h = pictures[0].width, pictures[0].height * 330 // SIZE[1]
    boxes = [ImageChops.difference(a, b).crop((0, 0, w, h)).getbbox() for a, b in zip(pictures, pictures[1:])]
    boxes = [b for b in boxes if b] or [(0, 0, w, h)]
    x0, y0 = max(0, min(b[0] for b in boxes) - margin), max(0, min(b[1] for b in boxes) - margin)
    x1, y1 = min(w, max(b[2] for b in boxes) + margin), min(h, max(b[3] for b in boxes) + margin)
    return [p.crop((x0, y0, x1, y1)) for p in pictures]


def kinds(events) -> set[str]:
    """The names of the kinds of move among the events."""
    found = set()
    for e in events:
        match e:
            case ContainersMoved(src=src, dst=dst):
                found.add(f"crate {src.kind.name} to {dst.kind.name}")
            case CashPaid(payer=src, payee=dst, amount=n) if n:
                found.add(f"cash {src.kind.name} to {dst.kind.name}")
            case Built(piece=piece):
                found.add(f"build {piece.name}")
            case ShipMoved(src=src, dst=dst):
                found.add(f"ship {src.key.name} to {dst.key.name}")
    return found


def moves(out: Path, seeds: list[int], players: int = 4) -> None:
    """Films the first case of every kind of move: eight pictures from its first frame to its last."""
    seen: set[str] = set()
    for seed in seeds:
        film, rare = Film(seed, players=players, scale=1 if players < 5 else PHOTO_SCALE), list(RARE)
        while not film.session.over and film.session.state.turn < 120:
            legal = legal_moves(film.session.committed) if film.session.state.turn > 12 else []
            move = next((m for kind in rare[:1] for m in legal if isinstance(m, kind)), None)
            if move is not None:
                rare.pop(0)
            new: set[str] = set()

            def wanted(events) -> bool:
                new.update(kinds(events) | ({type(move).__name__} if move else set()))
                new.difference_update(seen)
                return bool(new)
            if film.step(wanted, move):
                seen |= new
                sails = any("ship" in k for k in new)
                pictures = busy(film.shots(8, 142 if sails else 80))
                name = f"seed {seed} turn {film.session.state.turn}: " + ", ".join(sorted(new))
                sheet([(name, pictures)], 4 if pictures[0].width < 330 else 2).save(out / f"move-{len(list(out.glob('move-*.png'))):02d}.png")
                print(name)
                film.wait(3000)
        film.close()


# Seats from the bottom left, clockwise. Each company has its quay on both sides once.
TEAMS = (["orange", "purple", "teal", "pink"], ["black", "teal", "orange", "purple"], ["teal", "black", "pink", "orange"],
         ["black", "pink", "teal", "purple"])


def size(picture: str) -> tuple[int, int]:
    """Its width and height, for a still piece a guess."""
    if picture not in PICTURES:
        return LEVIATHAN if picture == "sea_monster" else (12, 12)
    rows = PICTURES[picture][0][0]
    return len(rows[0]), len(rows)


def life(out: Path, only: list[str], time: str = "day", shots: int = 14) -> None:
    """Films each scene from its start to its end, a company's on both kinds of board."""
    done = set()
    for team, colours in enumerate(TEAMS):
        film = Film(5, colours)
        app = film.app
        for _ in range(60):
            film.step()
        app.hours.set(time)
        app.daytime.changed()
        film.wait(6000)
        for name in only:
            owner = SCENES[name].owner
            quay = QUAY[app.scene.cell_of[colours.index(owner)]] if owner in colours else ""
            if not set(SCENES[name].needs) <= set(colours) or (name, quay) in done:
                continue
            done.add((name, quay))
            ambience = app.ambience
            ambience.only = name
            ambience.start()
            while ambience.program.scene is None:
                film.wait(110)
            scene, pictures = ambience.program.scene, []
            length = scene.length
            spots = [s for actor in scene.actors for t in range(0, length, 2) if (s := actor.at(t))]
            place = {s.style: s for s in app.renderer.sprites}           # a still piece's spots are offsets from its place
            spots = [s._replace(x=s.x + round(p.x - p.w / 2), y=s.y + round(p.y - p.h / 2))
                     if s.picture.startswith(STILL) and (p := place[s.picture]) else s for s in spots]
            x0, x1 = max(0, min(s.x for s in spots) - 14), min(640, max(s.x + size(s.picture)[0] for s in spots) + 14)
            y0, y1 = max(0, min(s.y for s in spots) - 14), min(332, max(s.y + size(s.picture)[1] for s in spots) + 14)
            for _ in range(shots):
                pictures.append(film.picture().crop((x0, y0, x1, y1)))
                film.wait(110 * max(1, length // (shots - 1)))
            zoom = max(1, min(4, 900 // (x1 - x0)))
            columns = max(1, 1800 // ((x1 - x0) * zoom))
            sheet([(f"{name}, {length * 110 // 1000} s", pictures)], columns, zoom).save(out / f"scene-{name.replace(' ', '-')}-{quay or 'sea'}-{time}.png")
            print(name, quay, length)
        film.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("what", choices=("moves", "life"))
    parser.add_argument("out", type=Path)
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2])
    parser.add_argument("--players", type=int, default=4, choices=SEATS)
    parser.add_argument("--only", nargs="+", default=list(SCENES))
    parser.add_argument("--time", choices=("day", "night"), default="day")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    if args.what == "moves":
        moves(args.out, args.seeds, args.players)
    else:
        life(args.out, args.only, args.time)


if __name__ == "__main__":
    main()
