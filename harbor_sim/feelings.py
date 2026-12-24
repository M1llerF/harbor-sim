"""How a player feels about each of the others: 0 for a stranger, 1 for a friend, -1 for an enemy.

It starts where the characters stand with each other (interact/table_talk.py) and moves with every deal that is kept or
broken. Whoever likes you believes you sooner, means it more often when promising you something, and asks you first.
A feeling never makes a bad deal look good."""

from __future__ import annotations

from typing import Mapping

KEPT, BROKEN = 0.35, -0.75
LOW, HIGH = -1.5, 0.75


class Feelings:
    def __init__(self, start: Mapping[int, float] = {}, grudge: float = 1.0):
        self._now = dict(start)
        self.grudge = grudge              # how much harder than others they take a broken word

    def __getitem__(self, seat: int) -> float:
        return self._now.get(seat, 0.0)

    def settled(self, seat: int, kept: bool) -> None:
        change = KEPT if kept else BROKEN * self.grudge
        self._now[seat] = max(LOW, min(HIGH, self[seat] + change))
