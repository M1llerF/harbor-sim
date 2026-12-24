"""Plays one game between bot packages, each in its own confined process.

The real state lives only here. Each decision the deciding seat gets an `Observation`. Its answer is
decoded strictly and played with the engine, which alone judges legality. A timeout, a crash, a
malformed or illegal move plays a fallback move and costs a strike. After `strikes_to_forfeit`
strikes (or a crash) the seat plays the fallback for the rest of the game.

Bots with a `talk` method may also speak: at the start of their turn, before a delivery bid, and at once when somebody
makes them an offer. `Parley` decides what may be said. What it refuses is dropped, a malformed message is a strike."""

from __future__ import annotations

import hashlib
import importlib.util
import pickle
import queue
import site
import subprocess
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from ..engine import IllegalMove, apply_events, final_scores, winners
from ..movegen import SimplePricing, legal_moves
from ..decisions import ChooseAction, ChooseBid
from ..moves import EndTurn, Move
from ..parley import Act, Pact, Parley, from_json, settled, to_json
from ..state import GameState, setup_game
from . import sandbox
from .codec import CodecError, decode_move, dumps, encode_move, loads
from .host import read_frame, write_frame
from .observation import Clock, GameInfo, PublicLog, build_observation

from .paths import ENGINE_ROOT

ARENA_DIR = Path(__file__).resolve().parent
MOST_SAID = 8     # messages heard from one call, the rest is dropped


@dataclass(frozen=True)
class BotSpec:
    """One entrant: its folder, its options and who made it."""
    name: str
    path: Path  # folder holding bot.py
    options: dict = field(default_factory=dict)
    lineage: Optional[str] = None  # two bots of one lineage never share a game


@dataclass(frozen=True)
class TimeControl:
    """How long a bot may think, and how many mistakes it may make."""
    decision_limit: float = 1.0
    bank_seconds: float = 20.0
    init_limit: float = 15.0
    strikes_to_forfeit: int = 3
    talk_limit: float = 0.3  # for one call of `talk`, which also counts against the bank


@dataclass(frozen=True)
class Confinement:
    """`python=None` runs bots unconfined: in-process (local=True) or as plain subprocesses."""
    python: Optional[Path] = None
    limits: sandbox.Limits = sandbox.Limits()
    local: bool = False
    stderr_dir: Optional[Path] = None


@dataclass
class TalkStats:
    """What a seat said, and what became of its deals. `asked` counts deals it took, `given` what it promised in return
    for something it got. A promise in return is only due once the other one did their part."""
    calls: int = 0
    seconds: float = 0.0
    slowest: float = 0.0
    refused: int = 0
    offers: int = 0
    counters: int = 0
    accepts: int = 0
    declines: int = 0
    claims: int = 0
    asked_kept: int = 0
    asked_broken: int = 0
    given_kept: int = 0
    given_broken: int = 0


@dataclass
class SeatStats:
    decisions: int = 0
    think_seconds: float = 0.0
    max_decision: float = 0.0
    latencies: list[float] = field(default_factory=list)
    strikes: int = 0
    timeouts: int = 0
    illegal: int = 0
    errors: list[str] = field(default_factory=list)
    crashed: bool = False
    forfeited: bool = False
    bank_left: float = 0.0
    cpu_seconds: float = 0.0
    peak_memory_mb: float = 0.0
    pid: int = 0
    talk: TalkStats = field(default_factory=TalkStats)


@dataclass
class MatchResult:
    seed: int
    names: tuple[str, ...]
    length: str
    finished: bool
    scores: tuple[int, ...]
    winners: tuple[int, ...]
    turns: int
    moves: int
    seconds: float
    seats: list[SeatStats]
    cards: tuple[tuple[str, ...], ...]
    record: Optional[list] = None  # (turn, actor, encoded move) per move, when asked for
    talk: Optional[list] = None    # (turn, moves played before it, speaker, message as JSON), when asked for
    pacts: Optional[list] = None   # (number of the offer, turn it was taken, asked kept, given kept, what became of each half), when asked for


def fallback_move(state: GameState) -> Move:
    moves = legal_moves(state, SimplePricing())
    return next((m for m in moves if isinstance(m, EndTurn)), moves[0])


def bot_seed(game_seed: int, seat: int) -> int:
    """Independent of anything a bot could use to recover the game seed."""
    return int.from_bytes(hashlib.sha256(f"bot-seed:{game_seed}:{seat}".encode()).digest()[:8], "little")


class _Seat:
    pid = 0
    talks = False  # known once the seat is ready

    def start(self, info: GameInfo, seed: int) -> None: ...
    def ready(self, timeout: float) -> Optional[str]: ...
    def decide(self, seq: int, observation, timeout: float, kind: str = "decide") -> tuple[Optional[dict], float, float]: ...
    def usage(self) -> tuple[float, float]: return 0.0, 0.0
    def close(self) -> None: ...


class _ProcessSeat(_Seat):
    def __init__(self, spec: BotSpec, confinement: Confinement, engine_root: Path, label: str):
        stderr = subprocess.DEVNULL
        if confinement.stderr_dir is not None:
            confinement.stderr_dir.mkdir(parents=True, exist_ok=True)
            stderr = open(confinement.stderr_dir / f"{label}.log", "wb")
        host = engine_root / "harbor_sim" / "arena" / "host.py"
        libraries = [site.getusersitepackages()]
        self.proc = sandbox.spawn([str(host), str(engine_root), str(spec.path), *libraries], python=confinement.python,
                                  limits=confinement.limits, cwd=spec.path, stderr=stderr)
        self.pid = self.proc.process.pid
        self.replies: queue.Queue = queue.Queue()
        self.last_cpu = 0.0
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        stream = self.proc.process.stdout
        while True:
            try:
                frame = read_frame(stream)
            except (OSError, ValueError):
                frame = None
            self.replies.put(frame)
            if frame is None:
                return

    def _send(self, message) -> bool:
        try:
            write_frame(self.proc.process.stdin, pickle.dumps(message, protocol=pickle.HIGHEST_PROTOCOL))
            return True
        except (OSError, ValueError):
            return False

    def _reply(self, timeout: float):
        try:
            frame = self.replies.get(timeout=max(0.0, timeout))
        except queue.Empty:
            return "timeout"
        if frame is None:
            return "crash"
        try:
            return loads(frame)
        except CodecError as error:
            return {"error": str(error)}

    def start(self, info: GameInfo, seed: int) -> None:
        self._send(("init", info, seed))

    def ready(self, timeout: float) -> Optional[str]:
        reply = self._reply(timeout)
        self.last_cpu = self.proc.cpu_seconds()  # initialisation is not charged to the bank
        if isinstance(reply, dict) and reply.get("ready"):
            self.talks = reply.get("talks") is True
            return None
        return reply if isinstance(reply, str) else str(reply.get("error", reply))[:2000]

    def decide(self, seq, observation, timeout, kind="decide"):
        start = time.perf_counter()
        if not self._send((kind, seq, observation)):
            return "crash", 0.0, 0.0
        while True:
            reply = self._reply(timeout - (time.perf_counter() - start))
            # A late answer to an earlier, timed-out decision is dropped.
            if not (isinstance(reply, dict) and "seq" in reply and reply["seq"] != seq):
                break
        wall = time.perf_counter() - start
        # CPU since the end of the previous decision, so pondering on others' turns is charged too.
        cpu_now = self.proc.cpu_seconds()
        cpu, self.last_cpu = cpu_now - self.last_cpu, cpu_now
        return reply, wall, cpu

    def usage(self) -> tuple[float, float]:
        try:
            return self.proc.cpu_seconds(), self.proc.peak_memory_mb()
        except OSError:
            return 0.0, 0.0

    def close(self) -> None:
        self._send(("quit",))
        try:
            self.proc.process.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        self.proc.kill()
        for stream in (self.proc.process.stdin, self.proc.process.stdout):
            try:
                stream.close()
            except OSError:
                pass


class _LocalSeat(_Seat):
    """In-process and unconfined, for fast development runs. The bot still gets a pickled copy of the
    observation and its move still goes through the JSON codec, exactly as in the sandbox."""

    def __init__(self, spec: BotSpec):
        name = f"bot_{uuid.uuid4().hex}"
        loader = importlib.util.spec_from_file_location(name, spec.path / "bot.py")
        self.module = importlib.util.module_from_spec(loader)
        loader.loader.exec_module(self.module)
        self.bot = None
        self.error: Optional[str] = None

    def start(self, info, seed):
        try:
            self.bot = self.module.make_bot(seed, info)
            self.talks = callable(getattr(self.bot, "talk", None))
        except Exception as error:
            self.error = repr(error)

    def ready(self, timeout):
        return self.error

    def decide(self, seq, observation, timeout, kind="decide"):
        start = time.perf_counter()
        try:
            copy = pickle.loads(pickle.dumps(observation, protocol=pickle.HIGHEST_PROTOCOL))
            answer = ({"talk": [to_json(said) for said in self.bot.talk(copy)]} if kind == "talk"
                      else {"move": encode_move(self.bot.choose(copy))})
            reply = loads(dumps({"seq": seq, **answer}))
        except Exception as error:
            reply = {"seq": seq, "error": repr(error)}
        wall = time.perf_counter() - start
        return ("timeout" if wall > timeout else reply), wall, wall


def _open_seat(spec: BotSpec, confinement: Confinement, engine_root: Path, label: str) -> _Seat:
    if confinement.local:
        return _LocalSeat(spec)
    return _ProcessSeat(spec, confinement, engine_root, label)


def run_match(specs: list[BotSpec], seed: int, *, length: str = "standard", time_control: TimeControl = TimeControl(),
              confinement: Confinement = Confinement(), engine_root: Path = ENGINE_ROOT, max_turns: int = 400,
              record: bool = False) -> MatchResult:
    started = time.perf_counter()
    players = len(specs)
    state = setup_game(players, length, seed)
    state.journal = []
    log = PublicLog(players)
    stats = [SeatStats(bank_left=time_control.bank_seconds) for _ in specs]
    seats: list[Optional[_Seat]] = [None] * players
    moves_played, recorded = 0, [] if record else None
    table = _Table(seats, stats, state, log, time_control, [] if record else None)
    try:
        for i, spec in enumerate(specs):
            seats[i] = _open_seat(spec, confinement, engine_root, f"{seed}-{i}-{spec.name}")
            stats[i].pid = seats[i].pid
        for i, spec in enumerate(specs):
            info = GameInfo(i, players, length, time_control.decision_limit, time_control.bank_seconds,
                            dict(spec.options))
            seats[i].start(info, bot_seed(seed, i))
        for i, seat in enumerate(seats):
            problem = seat.ready(time_control.init_limit)
            if problem is not None:
                stats[i].crashed = stats[i].forfeited = True
                stats[i].errors.append(f"init: {problem}"[:2000])

        while not state.game_over and state.turn <= max_turns:
            actor = state.pending.actor
            table.speak(moves_played)
            move = _ask(seats[actor], stats[actor], state, log, time_control, moves_played, table.parley)
            before_turn, mark = state.turn, len(state.journal)
            snapshot_runoff = state.delivery is not None and state.delivery.runoff
            try:
                events = apply_events(state, move)
            except IllegalMove as error:
                del state.journal[mark:]
                _strike(stats[actor], time_control, f"illegal: {error}", illegal=True)
                move = fallback_move(state)
                events = apply_events(state, move)
            log.add(before_turn, actor, move, snapshot_runoff, events)
            table.follow(before_turn, actor, move, events)
            moves_played += 1
            if recorded is not None:
                recorded.append((before_turn, actor, encode_move(move)))
    finally:
        for i, seat in enumerate(seats):
            if seat is not None:
                stats[i].cpu_seconds, stats[i].peak_memory_mb = seat.usage()
                seat.close()

    finished = state.game_over
    scores = tuple(s.total for s in final_scores(state)) if finished else tuple(0 for _ in specs)
    won = tuple(winners(final_scores(state))) if finished else ()
    cards = tuple(tuple(c.value for c in p.scoring_card) for p in state.players)
    return MatchResult(seed, tuple(s.name for s in specs), length, finished, scores, won, state.turn,
                       moves_played, time.perf_counter() - started, stats, cards, recorded, table.record,
                       table.outcomes() if record else None)


def _strike(stats: SeatStats, tc: TimeControl, why: str, illegal: bool = False, timeout: bool = False) -> None:
    stats.strikes += 1
    stats.illegal += illegal
    stats.timeouts += timeout
    if len(stats.errors) < 10:
        stats.errors.append(why[:2000])
    if stats.strikes >= tc.strikes_to_forfeit:
        stats.forfeited = True


class _Table:
    """The talk of one game: who may speak when, what was said, and which deals were kept."""

    def __init__(self, seats: list, stats: list[SeatStats], state: GameState, log: PublicLog, tc: TimeControl,
                 record: Optional[list]):
        self.seats, self.stats, self.state, self.log, self.tc, self.record = seats, stats, state, log, tc, record
        self.parley = Parley(len(stats))
        self.pacts: list[Pact] = []
        self.running: list[Pact] = []
        self.calls = 0
        self.opened = -1  # the last turn whose player had the word at its start

    def speak(self, moves_played: int) -> None:
        """Gives the deciding seat the word if this is a moment for it, then everyone who got an offer from that."""
        pending = self.state.pending
        opening = isinstance(pending, ChooseAction) and self.opened != self.state.turn
        if opening:
            self.opened = self.state.turn
        if not opening and not isinstance(pending, ChooseBid):
            return
        offers = self._hear(pending.actor, moves_played)
        while offers:
            offer = offers.pop(0)
            if offer in self.parley.open(self.state):
                offers = self._hear(offer.to, moves_played) + offers  # one conversation ends before the next begins

    def _hear(self, seat: int, moves_played: int) -> list:
        """Asks one seat what it says. Returns the offers in it."""
        stats, talk = self.stats[seat], self.stats[seat].talk
        if stats.forfeited or not self.seats[seat].talks:
            return []
        self.calls += 1
        reply = _question(self.seats[seat], stats, self.state, seat, self.log, self.tc, moves_played, self.parley,
                          seq=-self.calls)
        if reply is None:
            return []
        try:
            if not isinstance(reply.get("talk"), list):
                raise ValueError("not a list of messages")
            messages = [from_json(seat, said) for said in reply["talk"][:MOST_SAID]]
        except ValueError as error:
            _strike(stats, self.tc, f"malformed talk: {error}", illegal=True)
            return []
        talk.refused += len(reply["talk"]) - len(messages)
        offers = []
        for message in messages:
            if self.parley.refusal(message, self.state):
                talk.refused += 1
                continue
            said = self.parley.say(message, self.state)
            if self.record is not None:
                self.record.append((said.turn, moves_played, seat, to_json(said)))
            if said.act is Act.OFFER:
                offers.append(said)
                talk.offers += said.about is None
                talk.counters += said.about is not None
            elif said.act is Act.ACCEPT:
                talk.accepts += 1
                self.pacts.append(Pact(settled(self.parley.messages[said.about], said.pick), said.turn, self.state))
                self.running.append(self.pacts[-1])
            elif said.act is Act.DECLINE:
                talk.declines += 1
            else:
                talk.claims += 1
        return offers

    def follow(self, turn: int, actor: int, move: Move, events: list) -> None:
        for pact in self.running:
            before = pact.asked, pact.given
            pact.follow(turn, actor, move, events, self.state)
            asked, given = self.stats[pact.offer.to].talk, self.stats[pact.offer.speaker].talk
            if pact.asked is not before[0]:
                asked.asked_kept += pact.asked
                asked.asked_broken += not pact.asked
            if pact.given is not before[1]:
                given.given_kept += pact.given
                given.given_broken += not pact.given
        self.running = [pact for pact in self.running if not pact.over]

    def outcomes(self) -> list:
        return [(pact.offer.number, pact.turn, pact.asked, pact.given, dict(pact.fates)) for pact in self.pacts]


def _question(seat: _Seat, stats: SeatStats, state: GameState, who: int, log: PublicLog, tc: TimeControl, decision: int,
              parley: Parley, seq: Optional[int] = None) -> Optional[dict]:
    """Asks a seat for a move, or with a `seq` of its own for what it says. None if it failed, which is then on its record."""
    talking = seq is not None
    limit = min(tc.talk_limit if talking else tc.decision_limit, stats.bank_left)
    observation = build_observation(state, who, log, Clock(stats.bank_left, limit), decision, parley)
    reply, wall, cpu = seat.decide(seq if talking else decision, observation, limit, "talk" if talking else "decide")
    if talking:
        stats.talk.calls += 1
        stats.talk.seconds += wall
        stats.talk.slowest = max(stats.talk.slowest, wall)
    else:
        stats.decisions += 1
        stats.latencies.append(wall)
        stats.think_seconds += wall
        stats.max_decision = max(stats.max_decision, wall)
    stats.bank_left -= max(wall, cpu)  # CPU spent pondering between decisions is charged too
    if reply == "crash":
        stats.crashed = stats.forfeited = True
        stats.errors.append("process ended")
        return None
    if reply == "timeout" or stats.bank_left < 0:
        _strike(stats, tc, f"timeout after {wall:.3f}s", timeout=True)
        if stats.bank_left < 0:
            stats.forfeited = True
        return None
    if not isinstance(reply, dict) or "error" in reply:
        _strike(stats, tc, f"bot error: {reply['error'] if isinstance(reply, dict) else 'not an answer'}")
        return None
    return reply


def _ask(seat: _Seat, stats: SeatStats, state: GameState, log: PublicLog, tc: TimeControl, seq: int, parley: Parley) -> Move:
    if stats.forfeited:
        log.since(state.pending.actor)  # keep the cursor moving, though the bot no longer listens
        return fallback_move(state)
    reply = _question(seat, stats, state, state.pending.actor, log, tc, seq, parley)
    if reply is None:
        return fallback_move(state)
    try:
        return decode_move(reply.get("move"))
    except CodecError as error:
        _strike(stats, tc, f"malformed: {error}", illegal=True)
        return fallback_move(state)
