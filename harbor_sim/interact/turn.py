"""The human's turn as an undoable transaction.

`TurnTransaction(state, player)` keeps a checkpoint of the real state when the player's turn
starts, and a stack of the actions and free moves applied since. Each move is applied with
the engine to a copy of the latest state, so every earlier state stays untouched and `undo()`
returns to it exactly. Nothing is final until the session commits: the bots act only on
committed states.

A commit is needed (`pending_commit` says why) as soon as the latest move gives the decision
to someone else or ends the turn: End turn, the engine ending the turn after 2 actions, a
delivery that starts an auction, an outbid that makes another player reshelve, or the end of
the game. Until then the player may keep acting or undo."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional

from ..decisions import ChooseReshelving
from ..engine import apply_events
from ..events import Event
from ..moves import EndTurn, Move
from ..state import GameState


@dataclass(frozen=True)
class Applied:
    move: Move
    before: GameState
    after: GameState
    events: tuple[Event, ...]
    note: Any = None  # what the session needs to roll back (log length, counters)


# Whether an applied move of a player needs a commit. The first match gives the reason.
COMMIT_POINTS: tuple[tuple[Callable[[Applied, int], bool], str], ...] = (
    (lambda a, me: a.after.game_over, "the game ends"),
    (lambda a, me: isinstance(a.move, EndTurn), "you end your turn"),
    (lambda a, me: a.before.delivery is None and a.after.delivery is not None,
     "your delivery starts an auction and ends your turn"),
    (lambda a, me: isinstance(a.after.pending, ChooseReshelving) and a.after.pending.actor != me,
     "your outbid sends the other player's containers back to reshelve"),
    (lambda a, me: a.after.turn != a.before.turn, "your actions are used up: the turn ends"),
    (lambda a, me: a.after.pending is None or a.after.pending.actor != me, "another player must decide"),
)


@dataclass
class TurnTransaction:
    checkpoint: GameState
    player: int
    applied: list[Applied] = field(default_factory=list)

    @classmethod
    def begin(cls, state: GameState, player: int) -> TurnTransaction:
        return cls(state.clone(), player)

    @property
    def state(self) -> GameState:
        """The latest state: the checkpoint with every applied move."""
        return self.applied[-1].after if self.applied else self.checkpoint

    @property
    def open(self) -> bool:
        return bool(self.applied)

    @property
    def pending_commit(self) -> Optional[str]:
        """Why the turn must be confirmed now, or None while the player may keep acting."""
        if not self.applied:
            return None
        last = self.applied[-1]
        return next((reason for test, reason in COMMIT_POINTS if test(last, self.player)), None)

    def moves(self) -> list[Move]:
        return [a.move for a in self.applied]

    def apply(self, move: Move, note: Any = None) -> Applied:
        """Plays the move on a copy of the latest state. Raises IllegalMove and changes nothing if refused."""
        if self.pending_commit:
            raise RuntimeError(f"confirm or undo first: {self.pending_commit}")
        before = self.state
        after = before.clone()
        events = tuple(apply_events(after, move))
        applied = Applied(move, before, after, events, note)
        self.applied.append(applied)
        return applied

    def undo(self) -> Optional[Applied]:
        """Takes back the latest move. The state is again exactly what it was before it."""
        return self.applied.pop() if self.applied else None
