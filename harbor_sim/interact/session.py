"""The game model behind the window: owns the real state, the seats and the log.

The display only ever gets `display_state()`: the human's PlayerView, or (when spectating
with no human seat) the full state. Several people may share the screen: `human` is then the one at
the controls, who changes as decisions fall to them, and the display gets what all of them may see. If the window
`asks`, the next person has to `take` the controls first: until then `handing` names them and nothing can be done.
Every move, human or bot, goes through the engine.

The human acts through guided flows: `catalog()` says what can be done, `start_flow(entry)`
starts an action (or plays a free move such as a loan), and `flow_step(...)` makes its
choices and placements. A finished flow's move is applied at once to the human's turn, an
undoable TurnTransaction: the human sees it (`display_state()`, the log) and may `undo()`.
The bots wait until the turn is committed: `pending_commit` says when it must be confirmed
(End turn, the turn ending by itself, a delivery or an outbid that hands a decision to
another player), and `confirm_commit()` makes it final. Answers to other players' decisions
(bids, accept or buy out, reshelve, place in Bank, seize) are committed as soon as they are made.

People and bots talk through `bargains`: `say` is a person's word, at any time, or in their own turn if several share
the screen. When `talker` names a bot, it has the
word: `words_choice` asks it and `words_play` says what it answered. `bot_step` does both by itself.

A purchase may take any number of containers from one seller, so its flow stays open until something
else is started or the turn ends (`settle`), and buying from that seller again reopens it (`_rejoin`)."""

from __future__ import annotations

import random
import traceback
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Optional, Sequence

from .. import components as C
from ..agents import HeuristicParams
from ..arena.observation import Observation, PublicLog, build_observation
from ..decisions import ChooseAction
from ..engine import IllegalMove, Score, apply_events, final_scores, winners
from ..events import Event
from ..movegen import SimplePricing, legal_moves
from ..moves import Bid, BuyOut, EndTurn, Move, TakeLoan
from ..parley import Act, Message, Pact
from ..state import GameState, setup_game
from ..view import observe
from ..zones import ZoneId
from . import describe
from .bargains import Bargains, Fate
from .history import History, history
from .own_offer import OwnOffer
from .bots import PERSON, make_bot
from .catalog import ActionCatalog, Entry
from .draft import Gesture, Verdict
from .flow_run import CardAction, FlowRun
from .game_record import GameRecord
from .pieces import Token
from .recap import Recap, Recaps
from .rival_reading import Reading, read_rival
from .specs import FlowError
from . import reasons
from .suggest import Idea, ideas
from .table_talk import PERSONAS, TableTalk, feelings
from .turn import Applied, TurnTransaction

DEFAULT_MAX_TURNS = 400
CLEAR = 0.3     # how strong a feeling must be to show
OWN_TURN = "you can talk in your own turn"     # why somebody who shares the screen cannot speak now
EVERYONE = -1   # a viewer without a seat: sees only what is open to all


@dataclass
class GameConfig:
    players: int = 4
    length: str = "standard"
    human_seat: Optional[int] = 0
    bots: Sequence[str] = ()        # bot kind per seat, or PERSON (the human's entry is ignored)
    seed: Optional[int] = None
    max_turns: int = DEFAULT_MAX_TURNS
    record_dir: Optional[Path] = None  # where to record the game, with the house bot's reasoning (None: nowhere)
    bargaining: bool = True         # whether players can make each other offers
    colors: Optional[tuple] = None  # each seat's company colour (PlayerColor), by default the first ones in order
    lesson: Optional[object] = None # the tutorial (lesson.py): it sets the table, plays the rivals and says what may be done

    def bot_kind(self, seat: int) -> str:
        return self.bots[seat] if seat < len(self.bots) else "heuristic"

    @property
    def humans(self) -> tuple[int, ...]:
        """The seats that people play."""
        return tuple(seat for seat in range(self.players) if seat == self.human_seat or self.bot_kind(seat) == PERSON)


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
                                               colors=self.config.colors, first_player=0 if self.config.lesson else None)
        self.stays: list[Applied] = []                 # what the person did in this turn before a deal, which cannot be undone any more
        self.answering: Optional[int] = None           # the rival that is finding words for what the person said in their open turn
        self.lesson = self.config.lesson
        if self.lesson is not None:
            self.lesson.prepare(self.committed)
        self.turn: Optional[TurnTransaction] = None
        self.flow: Optional[FlowRun] = None
        self.humans = self.config.humans
        self.human = self.humans[0] if self.humans else None
        self.asks = False                              # whether the next person has to take the controls, and a broken promise a second word
        self.tempted: Optional[tuple[list[Fate], Move]] = None      # a sealed bid held back, and the promises it breaks
        self.taken: Optional[int] = None               # who took them last
        self.card_open = False                         # whether a shared screen shows the scoring card
        colors = [player.color for player in self.committed.players]
        self.agents = [None if seat in self.humans else make_bot(
            self.config.bot_kind(seat), seed * 10 + seat, self.evolved, seat, self.config.players, self.config.length,
            PERSONAS[colors[seat]], feelings(seat, colors, self.humans)) for seat in range(self.config.players)]
        if self.lesson is not None:
            self.agents = [agent and self.lesson.rival(seat) for seat, agent in enumerate(self.agents)]
        self.names = describe.seat_names(self.committed, None if self.shared else self.human)
        self.log: list[str] = [f"Game start: {self.config.players} players, {self.config.length} length, seed {seed}.",
                               describe.turn_header(self.committed, self.names)]
        self.moves_played = 0
        self.history = PublicLog(self.config.players)  # every committed move, for the bots that follow the game
        self.recaps = Recaps(self.committed)           # each turn in short steps, for the window
        self._last_choice: Optional[tuple[GameState, Move]] = None  # the human's last committed move, and where it was made
        self.turn_ended = False                        # whether the latest committed move ended a turn
        self.record = GameRecord(self.config)
        self._ahead: tuple = (None, None)              # (a flow and its steps, the state once it ends): see ahead
        self.talk = TableTalk([p.color for p in self.committed.players],
                              [seat for seat in range(self.config.players) if seat not in self.humans], seed, self._suspicion)
        self.bargains = Bargains(self.agents, self.humans, self.talk, self._present)
        self.bargains.on = self.config.bargaining
        # The last move's events that the human may see, for animation.
        self.last_events: tuple[Event, ...] = ()
        self._hand_over()

    @property
    def state(self) -> GameState:
        """The latest state: the committed one, with the human's uncommitted actions if a turn is open."""
        return self.turn.state if self.turn is not None else self.committed

    @state.setter
    def state(self, value: GameState) -> None:
        """Replaces the game (for tests and tools): drops any open turn and flow."""
        self.committed, self.turn, self.flow, self._last_choice = value, None, None, None
        self.stays, self.answering = [], None
        self._hand_over()

    @property
    def companies(self) -> list[str]:
        """How the players call each other."""
        return self.talk.companies

    @property
    def spectating(self) -> bool:
        return self.human is None

    @property
    def shared(self) -> bool:
        """Whether several people play at this screen."""
        return len(self.humans) > 1

    @property
    def card_covered(self) -> bool:
        """Whether the scoring card of the one at the controls lies face down."""
        return self.shared and not self.card_open and not self.over

    def _hand_over(self) -> None:
        """The controls go to the person who decides next. Their card is face down."""
        actor = self.actor
        if actor in self.humans and actor != self.human:
            self.human, self._last_choice, self.card_open = actor, None, False

    @property
    def handing(self) -> Optional[int]:
        """The person who decides next and has not taken the controls yet."""
        waits = self.asks and self.shared and self.human != self.taken and self.human_decides and not self.over
        return self.human if waits else None

    def take(self) -> None:
        self.taken = self.human

    @property
    def finished(self) -> bool:
        return self.state.game_over and self.turn is None

    @property
    def stalled(self) -> bool:
        return self.turn is None and not self.state.game_over and self.state.turn > self.config.max_turns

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
    def human_decides(self) -> bool:
        """Whether the next decision is a person's, also while they have not taken the controls yet."""
        return self.human is not None and self.actor == self.human

    @property
    def human_to_move(self) -> bool:
        return self.human_decides and self.handing is None

    @property
    def pending_commit(self) -> Optional[str]:
        return self.turn.pending_commit if self.turn is not None else None

    @property
    def settled_log(self) -> list[str]:
        """The log, without the next turn's first lines while this one still waits to be confirmed."""
        first = self.turn.applied[-1].note[0] if self.pending_commit and self.turn.applied else len(self.log)
        end = next((k for k in range(first, len(self.log)) if self.log[k].startswith("---") or self.log[k] == "Game over."), len(self.log))
        return self.log[:end]

    @property
    def bots_may_act(self) -> bool:
        return self.turn is None and self.actor is not None and self.actor not in self.humans

    def display_state(self) -> GameState:
        """What the window may show: the human's view (with their own uncommitted actions), or everything when spectating.
        A shared screen shows no card and no sealed bid."""
        if self.spectating:
            return self.state.clone()
        return observe(self.state, EVERYONE if self.shared else self.human).state

    def sealed_bidders(self) -> tuple[int, ...]:
        if self.spectating:
            return ()
        return observe(self.state, EVERYONE if self.shared else self.human).sealed_bidders

    def status(self) -> str:
        if self.stalled:
            return f"Game stopped after {self.config.max_turns} turns without ending (stalled)."
        if self.pending_commit:
            return f"Confirm your turn: {self.pending_commit}."
        return describe.describe_decision(self.state.pending, self.display_state(), self.names)

    def legal_moves_for_human(self) -> list[Move]:
        # Movegen runs on the real state, as play.py does. For the human's own decision it
        # gives the same list as their view.
        return legal_moves(self.state, self.human_pricing) if self.human_to_move and not self.pending_commit else []

    def catalog(self) -> ActionCatalog:
        """What the human can do now (nothing while it is not their decision)."""
        seat = self.human if self.human is not None else 0
        return ActionCatalog(observe(self.state, seat), turn=self.turn, flow=self.flow)

    def ahead(self) -> Optional[GameState]:
        """The state once the open purchase ends where it stands, or None if no action is open that can end so."""
        flow = self.flow
        if flow is None:
            return None
        key = (id(flow), tuple(flow._history))
        if self._ahead[0] != key:
            finished = flow.ended()
            after = self.state.clone() if finished is not None else None
            if after is not None:
                apply_events(after, finished.compose())
            self._ahead = key, after
        return self._ahead[1]

    def latest_choice(self) -> Optional[tuple[GameState, Move]]:
        """The human's latest move and the state it was made in, None once they have something new to decide.
        An open purchase counts as it stands."""
        if self.ahead() is not None:
            return self.state, self.flow.ended().compose()
        if self.turn is not None and self.turn.open:
            return self.turn.applied[-1].before, self.turn.applied[-1].move
        return None if self.human_to_move else self._last_choice

    def catalog_ahead(self) -> ActionCatalog:
        """What could be started now: what an open purchase leaves possible, else the usual catalog."""
        after = self.ahead()
        return self.catalog() if after is None else ActionCatalog(observe(after, self.human))

    def settle(self) -> Verdict:
        """Makes room for something else: an open purchase ends, and an action with nothing done is dropped.
        New goods in a tray are never dropped without a word."""
        if self.ahead() is not None:
            return self.flow_step("done")
        if self.flow is not None and self.flow.staged:
            return Verdict(False, "Price your new containers first, or go back with Esc.")
        if self.flow is not None and self.flow._history:
            return Verdict(False, "Finish what you have begun first, or press Cancel.")
        self.flow = None
        return Verdict(True)

    def start_flow(self, entry: Entry) -> Verdict:
        """Starts the entry's action (finishing it at once if nothing is left to choose), or plays its free move."""
        if not self.human_to_move or self.pending_commit:
            return Verdict(False, "Confirm or undo your turn first." if self.pending_commit else "It is not your turn to decide.")
        if entry.current and self.flow is not None:
            return Verdict(True)
        if self.lesson is not None and (held := self.lesson.refuses(self, entry.action)):
            return Verdict(False, held)
        if isinstance(entry.move, EndTurn):
            return self.request_end_turn()
        if isinstance(entry.move, TakeLoan) and self.ahead() is not None:
            return self._borrow()
        settled = self.settle()
        if not settled or self.pending_commit:
            return settled
        if entry.move is not None:
            return self._play_human(entry.move)
        try:
            self.flow = self.catalog().run(entry)
        except FlowError as error:
            return Verdict(False, str(error))
        self._rejoin()
        return self._finish_flow()

    def _borrow(self) -> Verdict:
        """A loan taken in the middle of a purchase comes before it, so the purchase stays open."""
        flow, self.flow = self.flow, None
        verdict = self._play_human(TakeLoan())
        if verdict:
            history, flow = flow._history, FlowRun(flow.flow, observe(self.state, self.human), flow.prefill.items())
            flow._replay(history)
        self.flow = flow
        return verdict

    def _rejoin(self) -> None:
        """Buying on from the same seller belongs to the purchase just made: that one opens again, one action."""
        flow = self.flow
        last = self.turn.applied[-1].note[2] if self.turn is not None and self.turn.open else None
        if last is None or not last._history or last._history[-1] != ("done",):
            return
        action, before = flow.flow.action, last.flow.action
        if action is CardAction.FACTORY_PURCHASE:
            same = before is action and flow.choices.get("seller") == last.choices["seller"]
        else:
            same = action is CardAction.HARBOR_PURCHASE and before in (action, CardAction.SAIL)
        if same:
            self.flow = None
            self.undo()
            last.back()
            self.flow = last

    def flow_step(self, op: str, *args) -> Verdict:
        """Advances the current flow: ("choose", value), ("place", token, src, dst[, count]) for a drag,
        ("group", moves) for several pieces moved together, ("switch", place) for another Bank lot, ("done",), ("back",)
        or ("cancel",).
        The move is applied when the flow is complete."""
        flow = self.flow
        if flow is None:
            return Verdict(False, "no action is in progress")
        if op == "cancel":
            self.flow = None
            return Verdict(True)
        if op == "back" and flow.dragged:
            return self.undo()
        ops = {"choose": flow.choose, "place": flow.place, "group": flow.group, "done": flow.done, "back": flow.back,
               "switch": flow.switch}
        if op not in ops:
            return Verdict(False, f"unknown step {op!r}")
        home = op == "place" and args[2] in flow.draft.origins(*args[:2])
        verdict = ops[op](*args)
        if verdict and home and flow.dragged and not flow.taken:
            self.flow = None                      # a drag began it, and its last piece is home again: as if nothing had been
            return verdict
        if verdict and op == "choose":
            self._rejoin()
        return self._finish_flow() if verdict else verdict

    def drag_targets(self, token: Token, src: ZoneId) -> list[ZoneId]:
        """Where a dragged piece may go: on the current flow's step, or by starting a flow it fits."""
        if not self.human_to_move or self.pending_commit:
            return []
        if self.flow is not None and self.flow.targets(token, src):
            return self.flow.targets(token, src)
        return self.catalog_ahead().targets(token, src)

    def drop(self, token: Token, src: ZoneId, dst: ZoneId, count: int = 1) -> Verdict:
        """A drag-and-drop: advances the current flow, or starts the flow the drag fits and advances it."""
        if not self.human_to_move or self.pending_commit:
            return Verdict(False, "Confirm or undo your turn first." if self.pending_commit else "It is not your turn to decide.")
        if self.flow is not None and dst in self.flow.targets(token, src):
            return self.flow_step("place", token, src, dst, count)
        catalog = self.catalog_ahead()
        for entry in catalog.for_drag(token, src):
            if entry.current or dst not in catalog.run(entry).targets(token, src):
                continue
            if self.lesson is not None and (held := self.lesson.refuses(self, entry.action)):
                return Verdict(False, held)
            settled = self.settle()
            if not settled:
                return settled
            self.flow = self.catalog().run(entry)
            self.flow.dragged = True
            self._rejoin()
            return self.flow_step("place", token, src, dst, count)
        return Verdict(False, reasons.drop(self.state if self.flow is None else self.flow.preview, self.human, token, src, dst))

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
        if self.lesson is not None and (held := self.lesson.refuses(self, CardAction.END_TURN)):
            return Verdict(False, held)
        settled = self.settle() if self.flow is None or self.flow.staged or self.ahead() is not None else Verdict(
            False, "Finish what you have begun first, or press Cancel.")
        return self._play_human(EndTurn()) if settled and not self.pending_commit else settled

    def undo(self) -> Verdict:
        """Takes back the latest step of the running action (or drops it, with none left), or else the
        turn's latest move exactly."""
        if self.flow is not None:
            if not self.flow.back() or self.flow.dragged and not self.flow._history:
                self.flow = None
            return Verdict(True)
        if self.answering is not None:
            return Verdict(False, self._answers_first)
        if self.turn is None or not self.turn.open:
            return Verdict(False, "You made a deal, so what you did before it stays." if self.stays else "There is nothing to undo.")
        applied = self.turn.undo()
        self.log[applied.note[0]:] = []
        self.talk.taken_back(len(self.log))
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

    def filled(self) -> list[Gesture]:
        """What the game priced by itself in the open turn, for the confirmation to say so."""
        flows = [applied.note[2] for applied in self.turn.applied] if self.turn is not None else []
        return [gesture for flow in flows if flow is not None for gesture in flow.filled]

    def back_to_prices(self) -> Verdict:
        """Takes the turn back to the latest action the game priced, with its goods in hand again."""
        if not self.filled():
            return Verdict(False, "you set every price")
        while self.turn.applied[-1].note[2] is None or not self.turn.applied[-1].note[2].filled:
            self.undo()
        return self.back()

    def turn_moves(self) -> list[Move]:
        """The moves of the human's open turn."""
        return self.turn.moves() if self.turn is not None else []

    def breaking(self, but: int = 0) -> list[Fate]:
        """The promises that the person's open turn breaks as it stands, without its last `but` moves."""
        applied = self.turn.applied[:len(self.turn.applied) - but] if self.turn is not None else []
        moves = [(a.before.turn, a.move, a.events, a.after) for a in applied]
        if applied and applied[-1].before.delivery is None and applied[-1].after.delivery is not None:
            turn, after = applied[-1].before.turn, applied[-1].after       # nothing can be done after a delivery
            moves += [(turn, BuyOut(), (), after), (turn, EndTurn(), (), after)]
        elif applied and self._others_end_it(applied[-1]):
            moves.append((applied[-1].before.turn, EndTurn(), (), applied[-1].after))
        return self.bargains.breaking(self.human, moves)

    def _others_end_it(self, last) -> bool:
        """Whether the turn is over once somebody else has answered the last move."""
        after = last.after
        return (not isinstance(last.move, EndTurn) and after.turn == last.before.turn and not after.game_over and after.pending is not None
                and after.pending.actor != self.human and after.turn_state.actions_used >= C.ACTIONS_PER_TURN)

    def break_word(self, move: Move) -> Verdict:
        """The sealed bid that was held back is meant so."""
        return self._play_human(move, meant=True)

    def turn_recap(self) -> Recap:
        """The human's open turn told step by step, for the confirmation."""
        recaps = Recaps(self.turn_start)
        for applied in self.stays + self.turn.applied:
            recaps.add(applied.before, self.human, applied.move, applied.events, applied.after)
        return recaps.last or recaps.current

    @property
    def turn_start(self) -> GameState:
        """The position in which the person's turn began."""
        return self.stays[0].before if self.stays else self.turn.checkpoint if self.turn is not None else self.committed

    @property
    def _answers_first(self) -> str:
        return f"{self.companies[self.answering]} is answering you."

    def _make_final(self) -> None:
        """What the person has done so far in their turn cannot be taken back any more. The turn goes on."""
        if self.turn is None or not self.turn.open:
            return
        self._last_choice, done = self.latest_choice(), self.turn.applied
        for applied in done:
            self._commit(self.human, applied.move, applied.before, applied.events, applied.after)
            self._hear(applied.before, self.human, applied.move, applied.events, applied.after)
        self.stays += done
        self.committed, self.turn = done[-1].after, None

    def confirm_commit(self) -> Verdict:
        """Makes the open turn final, once it has reached a commit point. The bots may then act."""
        if not self.pending_commit:
            return Verdict(False, "nothing to confirm yet")
        self._make_final()
        self.stays = []
        self.card_open = False
        self._hand_over()
        return Verdict(True)

    def play(self, move: Move) -> None:
        """Plays a whole move for the human and confirms any commit point it reaches (for scripts
        and tests). Raises IllegalMove, with the engine's reason, and changes nothing if it is not legal."""
        self.take()
        verdict = self._play_human(move, meant=True)
        if not verdict:
            raise IllegalMove(verdict.reason)
        if self.pending_commit:
            self.confirm_commit()

    def _play_human(self, move: Move, flow: Optional[FlowRun] = None, meant: bool = False) -> Verdict:
        """Applies a human move: actions and free moves go into the open turn, answers are committed at once.
        `flow` is the finished flow that made the move, kept so that `back()` can reopen it. A sealed bid that goes against
        a promise is held back (`tempted`) unless it is `meant` so, as it cannot be undone."""
        if not self.human_to_move or self.pending_commit:
            return Verdict(False, "Confirm or undo your turn first." if self.pending_commit else "It is not your turn to decide.")
        if self.answering is not None:
            return Verdict(False, self._answers_first)
        if self.lesson is not None and (held := self.lesson.objects(self, move)):
            return Verdict(False, held)
        before = self.state
        if self.asks and not meant and isinstance(move, Bid) and (staked := self.bargains.staked(self.human, move, before)):
            self.tempted = staked, move
            return Verdict(False, "")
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
                self.committed, self._last_choice = after, (before, move)
        except IllegalMove as error:
            if self.turn is not None and not self.turn.open:
                self.turn = None
            return Verdict(False, str(error))
        self.flow = None  # a move played outside the running flow (a script's) ends it too
        self._record(self.human, move, before, events)
        if self.turn is None:  # an answer, final at once (a turn's moves are heard when it is confirmed)
            self._hear(before, self.human, move, events, self.committed)
            self.card_open = False
            self._hand_over()
        return Verdict(True)

    def bot_step(self) -> Move:
        """Plays the next bot's move on the committed state, once every bot that has the word has used it. Refused
        while the human's turn is open."""
        while self.talker is not None:
            self.words_play(self.talker, self.words_choice()())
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
        if actor is None or actor in self.humans:
            raise RuntimeError("no bot decision is pending")
        agent = self.agents[actor]
        if getattr(agent, "wants_observation", False):
            observation = self._observation(actor)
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
        self._hear(before, actor, move, events, after)
        self._hand_over()

    def _observation(self, seat: int) -> Observation:
        """What a rival may know. If it is spoken to in the middle of a person's turn, it sees what they have done so far."""
        return build_observation(self.state, seat, self.history, parley=self.bargains.parley if self.bargains.on else None, ahead=self.turn is not None)

    # --- deals ---------------------------------------------------------------------------------------
    @property
    def talker(self) -> Optional[int]:
        """The bot that has the word now, before anything else happens. While your turn waits to be confirmed, nobody has."""
        return None if self.pending_commit else self.bargains.due(self.state)

    @property
    def talker_is_slow(self) -> bool:
        return self.talker is not None and getattr(self.agents[self.talker], "slow", False)

    def words_choice(self) -> Callable[[], Optional[list[Message]]]:
        """Asks the bot that has the word: a function that returns what it says, None if it failed. Like `bot_choice` it
        may run on another thread, but never while the same bot is choosing a move."""
        seat = self.talker
        observation, agent = self._observation(seat), self.agents[seat]
        self.bargains.given(seat, self.state)
        self.answering = seat if self.turn is not None else None

        def ask() -> Optional[list[Message]]:
            try:
                return list(agent.talk(observation))
            except Exception:                       # a bot that cannot talk still plays
                traceback.print_exc()
                return None
        return ask

    def words_play(self, seat: int, messages: Optional[list[Message]]) -> list[Message]:
        """Says what the bot answered, and returns what was fit to be said."""
        if messages is None:
            self.bargains.mute.add(seat)
        self.answering = None
        if any(message.act is Act.ACCEPT and message.to == self.human and not self.bargains.refusal(message, self.state) for message in messages or ()):
            self._make_final()                      # a deal: both have seen what the person did before it
        self.bargains.parley.moves = len(self.history.entries)
        said = self.bargains.hear(seat, messages or (), self.state, len(self.log))
        for message in said:
            self.record.say(message)
        return said

    def say(self, message: Message) -> Verdict:
        """A person's word. A bot that is spoken to has the word next."""
        if message.speaker not in self.humans:
            problem = "no person says this"
        elif message.speaker != self.human:
            problem = OWN_TURN
        else:
            problem = self.not_your_word or (self.pending_commit and "confirm or undo your turn first") or self.bargains.refusal(message, self.state)
        if problem:
            return Verdict(False, problem)
        if message.act is Act.ACCEPT:
            self._make_final()
        self.bargains.parley.moves = len(self.history.entries)
        self.record.say(self.bargains.say(message, self.state, len(self.log)))
        return Verdict(True)

    def say_all(self, messages: Sequence[Message]) -> Verdict:
        """The same offer to several players at once. Whoever cannot hear it now is left out, and `reason` says why."""
        verdicts = [self.say(message) for message in messages]
        reasons = [f"{self.companies[message.to]}: {verdict.reason}" for message, verdict in zip(messages, verdicts) if not verdict]
        if len(messages) > 1 and any(verdicts):
            return Verdict(True, ". ".join(reasons))
        return verdicts[0]

    def own_offer(self, to) -> OwnOffer:
        """An offer of the person at the controls to one seat or several, still to be put together."""
        return OwnOffer(self.display_state(), self.human, to, self.busy)

    @property
    def busy(self) -> dict[int, str]:
        """The seats that cannot be asked anything now, and why."""
        why = {seat: "it makes no deals" if not self.bargains.talks(seat) else "it still thinks about your last offer" if
               self.bargains.thinks(seat, self.human) else "" for seat in range(self.config.players) if seat != self.human}
        return {seat: words for seat, words in why.items() if words}

    def counter(self, offer: Message) -> OwnOffer:
        """The same for an answer to an offer: its terms turned round, to be changed."""
        return OwnOffer.counter(self.display_state(), offer)

    @property
    def past(self) -> History:
        """All negotiations, promises, trades and claims so far, as everybody at the table could know them."""
        return history(self.bargains.parley.messages, self.bargains.pacts, self.history.entries, self.committed)

    @property
    def not_your_word(self) -> str:
        """Why the person at the controls cannot talk now, or "": people who share the screen do so in their own turn."""
        return "" if not self.shared or self.human_to_move else OWN_TURN

    def _present(self, seat: int) -> bool:
        """Whether a person hears now what is said to them: the only one always, one of several during their turn."""
        return not self.shared or seat == self.human and self.human_to_move and not self.pending_commit

    def offers(self) -> list[Message]:
        """The offers that wait for an answer of the person at the controls."""
        return self.bargains.open_to(self.human, self.committed) if not self.not_your_word else []

    def quicker(self) -> list[Pact]:
        """The deals of the person at the controls that somebody else spoiled, as long as nothing is said about it."""
        return self.bargains.quicker(self.human) if not self.not_your_word else []

    def ideas(self, to: int) -> list[Idea]:
        """What the person at the controls could say to another seat now."""
        return ideas(self.display_state(), self.human, to)

    def _hear(self, before: GameState, actor: int, move: Move, events, after: GameState) -> None:
        """The table hears of a move that is final and is in the log."""
        self.bargains.follow(before.turn, actor, move, events, after, self.log)
        self.talk.hear(before, actor, move, events, len(self.log))

    def _commit(self, actor: int, move: Move, before: GameState, events, after: GameState) -> None:
        """Notes a move that is now final, in the public history, the turn's recap and the record."""
        self.turn_ended = self.recaps.add(before, actor, move, events, after)
        self.history.add(before.turn, actor, move, before.delivery is not None and before.delivery.runoff, list(events))
        self.record.add(before, actor, move, self.agents[actor])

    def _record(self, actor: int, move: Move, before: GameState, events) -> None:
        self.moves_played += 1
        self.last_events = tuple(event for event in events if self._may_see(event))
        reveal = not isinstance(move, Bid) or actor == self.human and not self.shared
        self.log.append(describe.describe_move(move, before, actor, self.names, reveal_bid=reveal))
        self.log.extend(describe.event_lines(self.last_events, self.names, self.state))

    def _suspicion(self, seat: int, about: int):
        """What a bot that keeps a belief about the scoring cards thinks `about` holds, None for the others."""
        suspicion = getattr(self.agents[seat], "suspicion", None)
        return suspicion(about) if suspicion is not None else None

    def reading(self, seat: int) -> Reading:
        """What a seat seems to be up to, from the public record and the open position."""
        return read_rival(self.display_state(), self.history.entries, seat)

    def likes(self, seat: int) -> tuple[list[str], list[str]]:
        """Whom a bot likes, and whom it does not trust: from who they are, and how their deals with it went."""
        feeling = getattr(self.agents[seat], "feelings", None)
        others = [other for other in range(self.config.players) if other != seat and feeling is not None]
        name = lambda other: ("you" if other == self.human and not self.shared else  # noqa: E731
                              self.talk.personas[other].name if other not in self.humans else self.names[other])
        return ([name(other) for other in others if feeling[other] >= CLEAR],
                [name(other) for other in others if feeling[other] <= -CLEAR])

    def _may_see(self, event: Event) -> bool:
        """Spectators and a shared screen see only public events: sealed bids stay sealed in the log until revealed."""
        return event.visible_to is None or event.visible_to == self.human and not self.shared

    def scores(self) -> list[Score]:
        return final_scores(self.state)

    def winners(self) -> list[int]:
        return winners(self.scores()) if self.finished else []

    def revealed_cards(self) -> list[tuple]:
        """Every player's scoring card, only for the end-of-game table."""
        if not self.over:
            raise RuntimeError("cards stay hidden until the game is over")
        return [player.scoring_card for player in self.state.players]
