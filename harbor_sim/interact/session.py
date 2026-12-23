"""The game model behind the window: owns the real state, the seats and the bots, and the log.

The display only ever gets `display_state()`: the human's PlayerView, or (when spectating
with no human seat) the full state. Every move, human or bot, goes through the engine.

The human acts through guided flows: `catalog()` says what can be done, `start_flow(entry)`
starts an action (or plays a free move such as a loan), and `flow_step(...)` makes its
choices and placements. A finished flow's move is applied at once to the human's turn, an
undoable TurnTransaction: the human sees it (`display_state()`, the log) and may `undo()`.
The bots wait until the turn is committed: `pending_commit` says when it must be confirmed
(End turn, the turn ending by itself, a delivery or an outbid that hands a decision to
another player), and `confirm_commit()` makes it final. Answers to other players' decisions
(bids, accept or buy out, reshelve, place in Bank, seize) are committed as soon as they are made."""

from __future__ import annotations

import json
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from ..agents import HeuristicAgent, HeuristicParams, RandomAgent
from ..arena.codec import encode_move
from ..arena.observation import GameInfo, PublicLog, build_observation
from ..decisions import ChooseAction
from ..engine import IllegalMove, Score, apply_events, final_scores, winners
from ..events import Event
from ..movegen import SimplePricing, legal_moves
from ..moves import Bid, EndTurn, Move
from ..state import GameState, setup_game
from ..view import observe
from ..zones import ZoneId
from . import describe
from .catalog import ActionCatalog, Entry
from .draft import Verdict
from .flows import FlowRun
from .pieces import Token
from .recap import Recaps
from .specs import FlowError
from .table_talk import Reading, TableTalk, read_rival
from .turn import TurnTransaction

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"
BOT_KINDS = {"house": "House bot (strongest)", "heuristic": "Heuristic", "evolved": "Evolved", "random": "Random"}
DEFAULT_MAX_TURNS = 400
HOUSE_SECONDS = 0.5  # the house bot's thinking time per decision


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


def house_bot_problem() -> str:
    """Why the house bot cannot play here, or "" if it can: it needs its compiled engine."""
    try:
        from ..ai import bridge
        bridge.load()
    except Exception as error:  # no compiler, a blocked library, no numpy: any of them only hides this bot
        return str(error) or type(error).__name__
    return ""


@dataclass
class GameConfig:
    players: int = 4
    length: str = "standard"
    human_seat: Optional[int] = 0
    bots: Sequence[str] = ()        # bot kind per seat; the human's entry is ignored
    seed: Optional[int] = None
    max_turns: int = DEFAULT_MAX_TURNS
    record_dir: Optional[Path] = None  # where to record the game, with the house bot's reasoning; None: nowhere
    colors: Optional[tuple] = None  # each seat's company colour (PlayerColor); default the first ones in order

    def bot_kind(self, seat: int) -> str:
        return self.bots[seat] if seat < len(self.bots) else "heuristic"


def make_bot(kind: str, seed: int, evolved: Optional[HeuristicParams], seat: int = 0, players: int = 4,
             length: str = "standard"):
    if kind == "house":
        from ..ai.bot import HouseBot
        return HouseBot(seed, GameInfo(seat, players, length, 0.0, 0.0, {"seconds": HOUSE_SECONDS}))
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
        self.committed: GameState = setup_game(self.config.players, self.config.length, seed,
                                               colors=self.config.colors)
        self.turn: Optional[TurnTransaction] = None
        self.flow: Optional[FlowRun] = None
        self.human = self.config.human_seat
        self.agents = [None if seat == self.human else make_bot(self.config.bot_kind(seat), seed * 10 + seat, self.evolved,
                                                                seat, self.config.players, self.config.length)
                       for seat in range(self.config.players)]
        self.names = describe.seat_names(self.committed, self.human)
        self.log: list[str] = [f"Game start: {self.config.players} players, {self.config.length} length, seed {seed}.",
                               describe.turn_header(self.committed, self.names)]
        self.moves_played = 0
        self.history = PublicLog(self.config.players)  # every committed move, for the bots that follow the game
        self.recaps = Recaps(self.committed)           # each turn in short steps, for the window
        self.turn_ended = False                        # whether the latest committed move ended a turn
        self.record_path = self._start_record()
        self.talk = TableTalk([p.color for p in self.committed.players],
                              [seat for seat in range(self.config.players) if seat != self.human], seed, self._suspicion)
        # The last move's events that the human may see, for animation.
        self.last_events: tuple[Event, ...] = ()

    @property
    def state(self) -> GameState:
        """The latest state: the committed one, with the human's uncommitted actions if a turn is open."""
        return self.turn.state if self.turn is not None else self.committed

    @state.setter
    def state(self, value: GameState) -> None:
        """Replaces the game (for tests and tools): drops any open turn and flow."""
        self.committed, self.turn, self.flow = value, None, None

    @property
    def spectating(self) -> bool:
        return self.human is None

    @property
    def finished(self) -> bool:
        return self.state.game_over and self.turn is None

    @property
    def stalled(self) -> bool:
        return not self.state.game_over and self.state.turn > self.config.max_turns

    @property
    def over(self) -> bool:
        return self.finished or self.stalled

    @property
    def actor(self) -> Optional[int]:
        """Who decides next: the human while their turn awaits confirmation."""
        if self.pending_commit:
            return self.human
        return None if self.state.game_over or self.stalled or self.state.pending is None else self.state.pending.actor

    @property
    def human_to_move(self) -> bool:
        return self.human is not None and self.actor == self.human

    @property
    def pending_commit(self) -> Optional[str]:
        return self.turn.pending_commit if self.turn is not None else None

    @property
    def bots_may_act(self) -> bool:
        return self.turn is None and self.actor is not None and self.actor != self.human

    def display_state(self) -> GameState:
        """What the window may show: the human's view (with their own uncommitted actions), or everything when spectating."""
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
        if self.pending_commit:
            return f"Confirm your turn: {self.pending_commit}."
        return describe.describe_decision(self.state.pending, self.display_state(), self.names)

    def legal_moves_for_human(self) -> list[Move]:
        # Movegen runs on the real state, as play.py does; for the human's own decision it
        # gives the same list as their view.
        return legal_moves(self.state, self.human_pricing) if self.human_to_move and not self.pending_commit else []

    def option_text(self, move: Move) -> str:
        return describe.option_text(move, self.display_state(), self.human, self.names)

    def catalog(self) -> ActionCatalog:
        """What the human can do now (nothing while it is not their decision)."""
        seat = self.human if self.human is not None else 0
        return ActionCatalog(observe(self.state, seat), turn=self.turn, flow=self.flow)

    def start_flow(self, entry: Entry) -> Verdict:
        """Starts the entry's action (finishing it at once if nothing is left to choose), or plays its free move."""
        if not self.human_to_move or self.pending_commit:
            return Verdict(False, "confirm or undo first" if self.pending_commit else "it is not your decision")
        if entry.current and self.flow is not None:
            return Verdict(True)
        if entry.move is not None:
            if self.flow is not None:
                return Verdict(False, "finish or cancel the current action first")
            return self.request_end_turn() if isinstance(entry.move, EndTurn) else self._play_human(entry.move)
        try:
            self.flow = self.catalog().run(entry)
        except FlowError as error:
            return Verdict(False, str(error))
        return self._finish_flow()

    def flow_step(self, op: str, *args) -> Verdict:
        """Advances the current flow: ("choose", value), ("place", token, src, dst[, count]) for a drag,
        ("group", moves) for several pieces moved together, ("done",), ("back",) or ("cancel",).
        The move is applied when the flow is complete."""
        flow = self.flow
        if flow is None:
            return Verdict(False, "no action is in progress")
        if op == "cancel":
            self.flow = None
            return Verdict(True)
        ops = {"choose": flow.choose, "place": flow.place, "group": flow.group, "done": flow.done, "back": flow.back}
        if op not in ops:
            return Verdict(False, f"unknown step {op!r}")
        verdict = ops[op](*args)
        return self._finish_flow() if verdict else verdict

    def drag_targets(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Where a dragged piece may go: on the current flow's step, or by starting a flow it fits."""
        if not self.human_to_move or self.pending_commit:
            return []
        catalog = self.catalog()
        if self.flow is not None and self.flow.targets(token, src):
            return self.flow.targets(token, src)
        return catalog.targets(token, src)

    def drop(self, token: Token, src: ZoneId, dst: ZoneId, count: int = 1) -> Verdict:
        """A drag-and-drop: advances the current flow, or starts the flow the drag fits and advances it."""
        if not self.human_to_move or self.pending_commit:
            return Verdict(False, "confirm or undo first" if self.pending_commit else "it is not your decision")
        if self.flow is not None and dst in self.flow.targets(token, src):
            return self.flow_step("place", token, src, dst, count)
        catalog = self.catalog()
        for entry in catalog.for_drag(token, src):
            if entry.current:
                continue
            run = catalog.run(entry)
            if dst in run.targets(token, src):
                if self.flow is not None and self.flow._history:
                    return Verdict(False, "finish or cancel the current action first")
                self.flow = run
                return self.flow_step("place", token, src, dst, count)
        if self.flow is not None:
            return self.flow.place(token, src, dst, count)  # for its reason
        return Verdict(False, "that piece cannot go there now")

    def _finish_flow(self) -> Verdict:
        flow = self.flow
        if flow is None or not flow.complete:
            return Verdict(True)
        verdict = flow.check()
        if verdict:
            verdict = self._play_human(flow.compose(), flow)
        if verdict:
            self.flow = None
        elif not flow.back():  # the engine refused: back to the last step, with the reason
            self.flow = None
        return verdict

    def request_end_turn(self) -> Verdict:
        if self.flow is not None:
            return Verdict(False, "finish or cancel the current action first")
        return self._play_human(EndTurn())

    def undo(self) -> Verdict:
        """Cancels the current flow, or else takes back the turn's latest move exactly."""
        if self.flow is not None:
            self.flow = None
            return Verdict(True)
        if self.turn is None or not self.turn.open:
            return Verdict(False, "nothing to undo")
        applied = self.turn.undo()
        self.log[applied.note[0]:] = []
        self.moves_played = applied.note[1]
        self.last_events = ()
        if not self.turn.open:
            self.turn = None
        return Verdict(True)

    @property
    def can_back(self) -> bool:
        """Whether the turn's latest move came from a flow that can be reopened at its last step."""
        if self.flow is not None or self.turn is None or not self.turn.open:
            return False
        flow = self.turn.applied[-1].note[2]
        return flow is not None and bool(flow._history)

    def back(self) -> Verdict:
        """Takes back the turn's latest move and reopens its flow one step before the end, so a
        choice or a placement can be changed (the confirm dialog's Back)."""
        if not self.can_back:
            return Verdict(False, "nothing to go back to")
        flow = self.turn.applied[-1].note[2]
        self.undo()
        flow.back()
        self.flow = flow
        return Verdict(True)

    def turn_moves(self) -> list[Move]:
        """The moves of the human's open turn, for the confirmation."""
        return self.turn.moves() if self.turn is not None else []

    def confirm_commit(self) -> Verdict:
        """Makes the open turn final, once it has reached a commit point; the bots may then act."""
        if not self.pending_commit:
            return Verdict(False, "nothing to confirm yet")
        states = [applied.before for applied in self.turn.applied[1:]] + [self.turn.state]
        for applied, after in zip(self.turn.applied, states):
            self._commit(self.human, applied.move, applied.before, applied.events, after)
            self.talk.hear(applied.before, self.human, applied.move, applied.events, len(self.log))
        self.committed, self.turn = self.turn.state, None
        return Verdict(True)

    def play(self, move: Move) -> None:
        """Plays a whole move for the human and confirms any commit point it reaches (for scripts
        and tests). Raises IllegalMove, with the engine's reason, and changes nothing if it is not legal."""
        verdict = self._play_human(move)
        if not verdict:
            raise IllegalMove(verdict.reason)
        if self.pending_commit:
            self.confirm_commit()

    def try_play(self, move: Move) -> Optional[str]:
        try:
            self.play(move)
        except IllegalMove as error:
            return str(error)
        return None

    def _play_human(self, move: Move, flow: Optional[FlowRun] = None) -> Verdict:
        """Applies a human move: actions and free moves go into the open turn, answers are committed at once.
        `flow` is the finished flow that made the move, kept so that `back()` can reopen it."""
        if not self.human_to_move or self.pending_commit:
            return Verdict(False, "confirm or undo first" if self.pending_commit else "it is not your decision")
        before = self.state
        note = (len(self.log), self.moves_played, flow)
        try:
            if isinstance(before.pending, ChooseAction) or self.turn is not None:
                if self.turn is None:
                    self.turn = TurnTransaction.begin(before, self.human)
                events = self.turn.apply(move, note).events
            else:
                after = before.clone()
                events = apply_events(after, move)
                self._commit(self.human, move, before, events, after)
                self.committed = after
        except IllegalMove as error:
            if self.turn is not None and not self.turn.open:
                self.turn = None
            return Verdict(False, str(error))
        self.flow = None  # a move played outside the running flow (a script's) ends it too
        self._record(self.human, move, before, events)
        if self.turn is None:  # an answer, final at once; a turn's moves are heard when it is confirmed
            self.talk.hear(before, self.human, move, events, len(self.log))
        return Verdict(True)

    def bot_step(self) -> Move:
        """Plays the next bot's move on the committed state; refused while the human's turn is open."""
        move = self.bot_choice()()
        self.bot_play(move)
        return move

    @property
    def bot_is_slow(self) -> bool:
        """Whether the next bot should think off the display thread."""
        return self.bots_may_act and getattr(self.agents[self.actor], "slow", False)

    def bot_choice(self) -> Callable[[], Move]:
        """The next bot's thinking, as a function that returns its move and leaves the session alone, so it
        may run on another thread. Play the move with `bot_play`."""
        if self.turn is not None:
            raise RuntimeError("the human's turn is not committed yet")
        actor = self.actor
        if actor is None or actor == self.human:
            raise RuntimeError("no bot decision is pending")
        agent = self.agents[actor]
        if getattr(agent, "wants_observation", False):
            observation = build_observation(self.committed, actor, self.history)
            return lambda: agent.choose(observation)
        view, moves = observe(self.committed, actor), legal_moves(self.committed, getattr(agent, "pricing", self.human_pricing))
        return lambda: agent.choose(view, moves)

    def bot_play(self, move: Move) -> None:
        actor = self.actor
        after = self.committed.clone()
        events = apply_events(after, move)
        before, self.committed = self.committed, after
        self._commit(actor, move, before, events, after)
        self._record(actor, move, before, events)
        self.talk.hear(before, actor, move, events, len(self.log))

    def _commit(self, actor: int, move: Move, before: GameState, events, after: GameState) -> None:
        """Notes a move that is now final, in the public history, the turn's recap and the record."""
        self.turn_ended = self.recaps.add(before, actor, move, events, after)
        self.history.add(before.turn, actor, move, before.delivery is not None and before.delivery.runoff, list(events))
        if self.record_path is not None:
            thoughts = getattr(self.agents[actor], "last", None) or {}
            self._write_record({"turn": before.turn, "actor": actor, "move": encode_move(move),
                                "cash": [p.cash for p in before.players],
                                **({"thoughts": {**thoughts, "top": [(encode_move(m), v, n) for m, v, n in thoughts.get("top", ())]}}
                                   if thoughts else {})})

    def _start_record(self) -> Optional[Path]:
        config = self.config
        if config.record_dir is None:
            return None
        Path(config.record_dir).mkdir(parents=True, exist_ok=True)
        self.record_path = Path(config.record_dir) / f"{time.strftime('%Y%m%d-%H%M%S')}-seed{config.seed}.jsonl"
        self._write_record({"players": config.players, "length": config.length, "seed": config.seed, "human": config.human_seat,
                            "bots": [config.bot_kind(seat) for seat in range(config.players)]})
        return self.record_path

    def _write_record(self, row: dict) -> None:
        with open(self.record_path, "a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")

    def _record(self, actor: int, move: Move, before: GameState, events) -> None:
        self.moves_played += 1
        self.last_events = tuple(event for event in events if self._may_see(event))
        reveal = actor == self.human or not isinstance(move, Bid)
        self.log.append(describe.describe_move(move, before, actor, self.names, reveal_bid=reveal))
        self.log.extend(describe.event_lines(self.last_events, self.names, self.state))

    def _suspicion(self, seat: int, about: int):
        """What a bot that keeps a belief about the scoring cards thinks `about` holds; None for the others."""
        suspicion = getattr(self.agents[seat], "suspicion", None)
        return suspicion(about) if suspicion is not None else None

    def reading(self, seat: int) -> Reading:
        """What a seat seems to be up to, from the public record and the open position."""
        return read_rival(self.display_state(), self.history.entries, seat)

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
