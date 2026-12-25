"""What the referee sends a bot: the engine's PlayerView plus the public history since its last turn.

The public log lives in the referee. Each seat reads it through its own cursor, so a bot gets each
record once. Other seats' unrevealed delivery bids appear only as `SealedBid`. The amounts arrive
later in the public `BidsRevealed` event.

What the players said to each other comes in `Observation.talk`, each message once, like the history. Every seat gets
the same messages. They are claims and wishes, never facts of the game."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Union

from ..events import Event
from ..moves import Bid, Move
from ..parley import Message, Parley
from ..state import GameState
from ..view import PlayerView, observe


@dataclass(frozen=True)
class SealedBid:
    """Another seat placed a sealed delivery bid. Its amount and loans are hidden until revealed."""
    runoff: bool


@dataclass(frozen=True)
class Record:
    """One move as this seat may see it, with the events it caused that this seat may see."""
    turn: int
    actor: int
    move: Union[Move, SealedBid]
    events: tuple[Event, ...] = ()


@dataclass(frozen=True)
class Clock:
    """The time a bot has left."""
    bank_seconds: float
    decision_limit: float


@dataclass(frozen=True)
class GameInfo:
    """Sent once when a game starts. It never says who sits in the other seats."""
    seat: int
    players: int
    length: str
    decision_limit: float
    bank_seconds: float
    options: dict = field(default_factory=dict)


@dataclass(frozen=True)
class Observation:
    """Everything a bot gets for one decision, or when it may speak."""
    view: PlayerView
    history: tuple[Record, ...]
    clock: Optional[Clock] = None
    decision: int = 0
    talk: tuple[Message, ...] = ()
    ahead: bool = False          # the view shows moves that may still be taken back, so they are not in the history yet

    @property
    def seat(self) -> int:
        return self.view.viewer

    @property
    def state(self) -> GameState:
        """The redacted state. Determinize it (view.determinize) before scoring or searching."""
        return self.view.state


@dataclass(frozen=True)
class _Entry:
    turn: int
    actor: int
    move: Move
    runoff: bool
    events: tuple[Event, ...]


class PublicLog:
    """Every move played, with its events. `since(seat)` returns what the seat hasn't seen yet."""

    def __init__(self, players: int):
        self.entries: list[_Entry] = []
        self.cursors = [0] * players

    def add(self, turn: int, actor: int, move: Move, runoff: bool, events: list[Event]) -> None:
        """`runoff`: whether the move was made in a runoff round (only matters for bids)."""
        self.entries.append(_Entry(turn, actor, move, runoff, tuple(events)))

    def since(self, seat: int) -> tuple[Record, ...]:
        start, self.cursors[seat] = self.cursors[seat], len(self.entries)
        return tuple(_record(entry, seat) for entry in self.entries[start:])


def _record(entry: _Entry, seat: int) -> Record:
    hidden = isinstance(entry.move, Bid) and entry.actor != seat
    move = SealedBid(entry.runoff) if hidden else entry.move
    return Record(entry.turn, entry.actor, move, tuple(e for e in entry.events if e.visible(seat)))


def build_observation(state: GameState, seat: int, log: PublicLog,
                      clock: Optional[Clock] = None, decision: int = 0, parley: Optional[Parley] = None,
                      ahead: bool = False) -> Observation:
    journal, state.journal = state.journal, None  # the history already carries the events
    try:
        view = observe(state, seat)
    finally:
        state.journal = journal
    return Observation(view, log.since(seat), clock, decision, parley.since(seat) if parley else (), ahead)
