"""Which of the harbor's little scenes is on (scenes.py): one at a time, in rounds, and very rarely something big
under the water. The odds and pauses are the constants below."""

from __future__ import annotations

import random
from typing import Callable, Optional

from .scenes import ANY, SCENES
from .stage import STILL, Board, Scene, Seen

FIRST = (45, 120)                            # ticks before a game's first scene (9 ticks are a second)
EVERY = (130, 210)                           # ticks from the start of one scene to the start of the next
REST = 10                                    # and at least this long after the end of a long one
SIGHTS_A_ROUND = 2                           # a round shows every company once and this many sights of nobody's
SEA_MONSTER_ODDS = 0.25                      # the chance that a game has one: about once in four games
SEA_MONSTER_TURNS = (12, 45)                 # it comes at the start of one of these turns


class Program:
    """Which scene is on. One at a time, in rounds that show every company, so none is left out, and no scene comes
    again before the others of its owner. `only` names one to show again and again, for checking it. Its dice are
    its own, never the game's."""

    def __init__(self, seed: int, colours: dict[int, str], only: Optional[str] = None):
        self.rng = random.Random(f"harbor life {seed}")
        self.colours = colours
        self.only = only if only and self.can_play(only) else None
        self.scene: Optional[Scene] = None
        self.began = 0
        self.next = 5 if self.only else self.rng.randrange(*FIRST)
        self.round: list[str] = []                       # whose turn is still to come: colours, or "" for a sight
        self.seen: set[str] = set()                      # scenes that wait until the others of their owner were on
        self.last = ""
        self.monster_turn = self.rng.randrange(*SEA_MONSTER_TURNS) if self.rng.random() < SEA_MONSTER_ODDS else None

    def tick(self, clock: int, turn: int, board: Callable[[int], Board], look: str = "day") -> None:
        """Ends the scene that is over and starts the next when its time has come. `look`: the hour of the day."""
        if self.scene is not None:
            if clock - self.began < self.scene.length:
                return
            self.scene = None
            self.next = max(self.next, clock + REST)
        monster = self.monster_turn is not None and turn >= self.monster_turn
        if clock >= self.next or monster:
            if monster:
                self.monster_turn = None
            self.scene, self.began = self._scene("sea monster" if monster else self.only or self._draw(look), board), clock
            self.next = clock + (REST if self.only else self.rng.randrange(*EVERY))

    def can_play(self, name: str) -> bool:
        return set(SCENES[name].needs) <= set(self.colours.values())

    def _draw(self, look: str) -> str:
        """The next scene: the round says whose it is."""
        if not self.round:
            self.round = [*self.colours.values(), *[""] * SIGHTS_A_ROUND]
            self.rng.shuffle(self.round)
        owner = self.round.pop()
        own = [name for name, habit in SCENES.items() if (habit.owner if habit.owner != ANY else "") == owner
               and look in (habit.hours or (look,)) and self.can_play(name)]
        fresh = [name for name in own if name not in self.seen]
        if not fresh:                                    # all of the owner's scenes of this hour have been on
            self.seen -= set(own)
            fresh = [name for name in own if name != self.last] or own
        self.last = self.rng.choice(fresh)
        self.seen.add(self.last)
        return self.last

    def _scene(self, name: str, board: Callable[[int], Board]) -> Scene:
        habit = SCENES[name]
        seats = [seat for seat, colour in self.colours.items() if habit.owner in (colour, ANY)]
        seat = self.rng.choice(seats) if seats else None
        guests = [board(guest) for colour in habit.guests for guest, its in self.colours.items() if its == colour]
        actors = habit.play(None if seat is None else board(seat), self.rng, *guests)
        moved = {beat.picture for actor in actors for beat in actor.beats if beat.picture.startswith(STILL)}
        return Scene(name, seat, actors, (*moved, *(f"{STILL}{prop}" if seat is None else f"{STILL}{seat} {prop}" for prop in habit.plays)))

    def cast(self, clock: int) -> list[tuple[int, Seen, bool]]:
        """Who is on stage now: their number, how they look, and whether they are below the pieces."""
        if self.scene is None:
            return []
        return [(n, seen, actor.under) for n, actor in enumerate(self.scene.actors)
                if (seen := actor.at(clock - self.began)) is not None]
