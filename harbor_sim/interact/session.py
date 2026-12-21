"""The game model behind the window: owns the real state, the seats and the bots, and the log.

The display only ever gets `display_state()`: the human's PlayerView, or (when spectating
with no human seat) the full state. Every move, human or bot, goes through the engine.
The human makes moves by hand through a Draft (`gesture`, `control`, `confirm`), or picks
one from `legal_moves_for_human`. The log is built from each move's events, filtered to
what the human may see."""

from __future__ import annotations

import json
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional, Sequence

from ..agents import HeuristicAgent, HeuristicParams, RandomAgent
from ..engine import IllegalMove, Score, apply_events, final_scores, winners
from ..events import Event
from ..movegen import SimplePricing, legal_moves
from ..moves import Bid, Move
from ..state import GameState, setup_game
from ..view import observe
from ..zones import ZoneId
from . import describe
from .draft import Draft, DraftError, Verdict
from .pieces import Token
from .specs import CONTROLS

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"
BOT_KINDS = {"heuristic": "Heuristic (default)", "evolved": "Evolved", "random": "Random"}
DEFAULT_MAX_TURNS = 400


def load_evolved_params(runs_dir: Path = RUNS_DIR) -> tuple[Optional[HeuristicParams], str]:
    """The Phase 4 best parameters, read the way `tournament.py --params` reads them.

    Looks for runs/best_params.json, else the newest runs/*/best_params.json. Returns
    (None, reason) when there is no usable file."""
    candidates = [runs_dir / "best_params.json"]
    candidates += sorted(runs_dir.glob("*/best_params.json"), key=lambda p: p.stat().st_mtime, reverse=True)
    for path in candidates:
        if not path.is_file():
            continue
        try:
            return HeuristicParams(**json.loads(path.read_text())), str(path)
        except (OSError, ValueError, TypeError) as error:
            return None, f"{path.name} could not be loaded: {error}"
    return None, "no best_params.json in runs/ yet"


@dataclass
class GameConfig:
    players: int = 4
    length: str = "standard"
    human_seat: Optional[int] = 0
    bots: Sequence[str] = ()        # bot kind per seat; the human's entry is ignored
    seed: Optional[int] = None
    max_turns: int = DEFAULT_MAX_TURNS

    def bot_kind(self, seat: int) -> str:
        return self.bots[seat] if seat < len(self.bots) else "heuristic"


def make_bot(kind: str, seed: int, evolved: Optional[HeuristicParams]):
    if kind == "random":
        return RandomAgent(seed)
    if kind == "evolved":
        if evolved is None:
            raise ValueError("evolved parameters are not available")
        return HeuristicAgent(evolved, seed)
    if kind == "heuristic":
        return HeuristicAgent(HeuristicParams(), seed)
    raise ValueError(f"unknown bot kind {kind!r}")


@dataclass
class GameSession:
    config: GameConfig
    evolved: Optional[HeuristicParams] = None
    human_pricing: SimplePricing = field(default_factory=SimplePricing)

    def __post_init__(self) -> None:
        if self.config.seed is None:
            self.config.seed = random.randrange(1_000_000)
        seed = self.config.seed
        self.state: GameState = setup_game(self.config.players, self.config.length, seed)
        self.human = self.config.human_seat
        self.agents = [None if seat == self.human else make_bot(self.config.bot_kind(seat), seed * 10 + seat, self.evolved)
                       for seat in range(self.config.players)]
        self.names = describe.seat_names(self.state, self.human)
        self.log: list[str] = [f"Game start: {self.config.players} players, {self.config.length} length, seed {seed}.",
                               describe.turn_header(self.state, self.names)]
        self.moves_played = 0
        self.draft: Optional[Draft] = None
        # The last move's events that the human may see, for animation.
        self.last_events: tuple[Event, ...] = ()

    @property
    def spectating(self) -> bool:
        return self.human is None

    @property
    def finished(self) -> bool:
        return self.state.game_over

    @property
    def stalled(self) -> bool:
        return not self.state.game_over and self.state.turn > self.config.max_turns

    @property
    def over(self) -> bool:
        return self.finished or self.stalled

    @property
    def actor(self) -> Optional[int]:
        return None if self.over or self.state.pending is None else self.state.pending.actor

    @property
    def human_to_move(self) -> bool:
        return self.human is not None and self.actor == self.human

    def display_state(self) -> GameState:
        """What the window may show: the human's view, or everything when spectating."""
        if self.spectating:
            return self.state.clone()
        return observe(self.state, self.human).state

    def sealed_bidders(self) -> tuple[int, ...]:
        if self.spectating:
            return ()
        return observe(self.state, self.human).sealed_bidders

    def status(self) -> str:
        if self.stalled:
            return f"Game stopped after {self.config.max_turns} turns without ending (stalled)."
        return describe.describe_decision(self.state.pending, self.display_state(), self.names)

    def legal_moves_for_human(self) -> list[Move]:
        # Movegen runs on the real state, as play.py does; for the human's own decision it
        # gives the same list as their view.
        return legal_moves(self.state, self.human_pricing) if self.human_to_move else []

    def option_text(self, move: Move) -> str:
        return describe.option_text(move, self.display_state(), self.human, self.names)

    def play(self, move: Move) -> None:
        """Plays the human's move; raises IllegalMove (with the engine's reason) and changes nothing if it is not legal."""
        if not self.human_to_move:
            raise IllegalMove("it is not your decision")
        self._apply(self.human, move)

    def try_play(self, move: Move) -> Optional[str]:
        try:
            self.play(move)
        except IllegalMove as error:
            return str(error)
        return None

    def begin_draft(self) -> Draft:
        """A fresh draft of the human's next move, from the human's view."""
        if not self.human_to_move:
            raise IllegalMove("it is not your decision")
        self.draft = Draft(observe(self.state, self.human))
        return self.draft

    def _current_draft(self) -> Optional[Draft]:
        if not self.human_to_move:
            return None
        return self.draft or self.begin_draft()

    def gesture(self, token: Token, src: ZoneId, dst: ZoneId, count: int = 1) -> Verdict:
        draft = self._current_draft()
        return draft.try_gesture(token, src, dst, count) if draft else Verdict(False, "it is not your decision")

    def control(self, name: str, value=None) -> Verdict:
        """Sets a control on the draft; a control that plays (End turn, Accept...) also confirms."""
        draft = self._current_draft()
        if draft is None:
            return Verdict(False, "it is not your decision")
        verdict = draft.control(name, value)
        if verdict and CONTROLS[name].plays:
            return self.confirm()
        return verdict

    def confirm(self) -> Verdict:
        """Plays the draft's move. On a refusal (the draft's or the engine's) the draft stays as it was."""
        draft = self._current_draft()
        if draft is None:
            return Verdict(False, "it is not your decision")
        try:
            move = draft.compose()
        except DraftError as error:
            return Verdict(False, str(error))
        reason = self.try_play(move)
        return Verdict(reason is None, reason or "")

    def bot_step(self) -> Move:
        actor = self.actor
        if actor is None or actor == self.human:
            raise RuntimeError("no bot decision is pending")
        agent = self.agents[actor]
        moves = legal_moves(self.state, getattr(agent, "pricing", self.human_pricing))
        move = agent.choose(observe(self.state, actor), moves)
        self._apply(actor, move)
        return move

    def _apply(self, actor: int, move: Move) -> None:
        before = self.state
        after = before.clone()
        events = apply_events(after, move)  # refused moves raise and leave `before` as it was
        self.state = after
        self.moves_played += 1
        self.draft = None
        self.last_events = tuple(event for event in events if self._may_see(event))
        reveal = actor == self.human or not isinstance(move, Bid)
        self.log.append(describe.describe_move(move, before, actor, self.names, reveal_bid=reveal))
        self.log.extend(describe.event_lines(self.last_events, self.names, after))

    def _may_see(self, event: Event) -> bool:
        """Spectators see only public events: sealed bids stay sealed in the log until revealed."""
        return event.visible_to is None or event.visible_to == self.human

    def scores(self) -> list[Score]:
        return final_scores(self.state)

    def winners(self) -> list[int]:
        return winners(self.scores()) if self.finished else []

    def revealed_cards(self) -> list[tuple]:
        """Every player's scoring card; only for the end-of-game table."""
        if not self.over:
            raise RuntimeError("cards stay hidden until the game is over")
        return [player.scoring_card for player in self.state.players]

