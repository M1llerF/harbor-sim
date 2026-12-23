"""Seeded tournaments between agents, run in parallel: `python -m harbor_sim.tournament`.

Each game seats a lineup of entrants, rotated one seat per game, so every entrant plays every
seat equally often. Every game and agent seed comes from the tournament seed and the game's
index, so results are the same whatever the number of processes."""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import time
from dataclasses import asdict, dataclass, field
from statistics import mean, stdev
from typing import Callable, Optional, Sequence

from .agents import Agent, HeuristicAgent, HeuristicParams, RandomAgent
from .engine import winners
from .play import play_game

Z95 = 1.959964
DEFAULT_MAX_TURNS = 400


def random_agent(seed: int) -> Agent:
    return RandomAgent(seed)


@dataclass(frozen=True)
class HeuristicFactory:
    """A picklable agent factory, so worker processes can build the agent."""
    params: HeuristicParams = HeuristicParams()

    def __call__(self, seed: int) -> Agent:
        return HeuristicAgent(self.params, seed)


@dataclass(frozen=True)
class Entrant:
    name: str
    factory: Callable[[int], Agent]


def heuristic(name: str = "heuristic", params: HeuristicParams = HeuristicParams()) -> Entrant:
    return Entrant(name, HeuristicFactory(params))


def random_entrant(name: str = "random") -> Entrant:
    return Entrant(name, random_agent)


@dataclass(frozen=True)
class GameResult:
    index: int
    seed: int
    seats: tuple[str, ...]
    scores: tuple[int, ...]
    winners: tuple[int, ...]
    finished: bool
    turns: int
    moves: int
    seconds: float


@dataclass(frozen=True)
class GameTask:
    index: int
    seed: int
    seats: tuple[Entrant, ...]
    length: str
    max_turns: int


def play_task(task: GameTask) -> GameResult:
    agents = [entrant.factory(task.seed * 10 + seat) for seat, entrant in enumerate(task.seats)]
    start = time.perf_counter()
    record = play_game(agents, length=task.length, seed=task.seed, max_turns=task.max_turns)
    seconds = time.perf_counter() - start
    won = tuple(winners(record.scores)) if record.finished else ()
    return GameResult(task.index, task.seed, tuple(e.name for e in task.seats),
                      tuple(s.total for s in record.scores), won, record.finished,
                      record.final.turn, record.moves, seconds)


@dataclass(frozen=True)
class Estimate:
    mean: float
    low: float
    high: float

    def __str__(self) -> str:
        return f"{self.mean:7.3f} [{self.low:7.3f}, {self.high:7.3f}]"


def mean_interval(values: Sequence[float]) -> Estimate:
    """Normal-approximation 95% interval for the mean."""
    centre = mean(values)
    spread = Z95 * stdev(values) / math.sqrt(len(values)) if len(values) > 1 else math.inf
    return Estimate(centre, centre - spread, centre + spread)


def proportion_interval(successes: float, trials: int) -> Estimate:
    """Wilson 95% interval. `successes` may be fractional (shared wins)."""
    if trials == 0:
        return Estimate(math.nan, 0.0, 1.0)
    p = successes / trials
    denominator = 1 + Z95 ** 2 / trials
    centre = (p + Z95 ** 2 / (2 * trials)) / denominator
    spread = Z95 * math.sqrt(p * (1 - p) / trials + Z95 ** 2 / (4 * trials ** 2)) / denominator
    return Estimate(p, max(0.0, centre - spread), min(1.0, centre + spread))


@dataclass(frozen=True)
class EntrantStats:
    """Per seat played. A shared win counts as 1/k of a win. A stalled game is won by no one.
    Margin is the seat's score minus the best other score in the game."""
    seats: int
    win_rate: Estimate
    score: Estimate
    margin: Estimate


@dataclass
class TournamentResult:
    players: int
    games: list[GameResult]
    stats: dict[str, EntrantStats] = field(default_factory=dict)

    def __post_init__(self) -> None:
        names = dict.fromkeys(name for game in self.games for name in game.seats)
        self.stats = {name: self._entrant_stats(name) for name in names}

    def _entrant_stats(self, name: str) -> EntrantStats:
        wins, scores, margins = [], [], []
        for game in self.games:
            for seat, seated in enumerate(game.seats):
                if seated != name:
                    continue
                wins.append(1 / len(game.winners) if seat in game.winners else 0.0)
                scores.append(game.scores[seat])
                margins.append(game.scores[seat] - max(s for i, s in enumerate(game.scores) if i != seat))
        return EntrantStats(len(wins), proportion_interval(sum(wins), len(wins)),
                            mean_interval(scores), mean_interval(margins))

    @property
    def stall_rate(self) -> Estimate:
        return proportion_interval(sum(not g.finished for g in self.games), len(self.games))

    @property
    def seconds_per_game(self) -> float:
        return mean(g.seconds for g in self.games)

    def report(self) -> str:
        lines = [f"{self.players} players, {len(self.games)} games: stall rate {self.stall_rate}, "
                 f"{self.seconds_per_game:.2f} s/game (one core), "
                 f"{mean(g.turns for g in self.games):.0f} turns/game",
                 f"  {'entrant':<14}{'seats':>6}  {'win rate [95% CI]':<28}{'score [95% CI]':<28}"
                 f"{'margin [95% CI]':<28}"]
        for name, s in self.stats.items():
            lines.append(f"  {name:<14}{s.seats:>6}  {s.win_rate!s:<28}{s.score!s:<28}{s.margin!s:<28}")
        return "\n".join(lines)

    def summary(self) -> dict:
        return {"players": self.players, "games": len(self.games),
                "stall_rate": asdict(self.stall_rate), "seconds_per_game": self.seconds_per_game,
                "stats": {name: asdict(s) for name, s in self.stats.items()}}


def game_seed(seed: int, players: int, index: int) -> int:
    return (seed * 10 + players) * 1_000_000 + index


def build_tasks(lineup: Sequence[Entrant], players: int, games: int, seed: int,
                length: str, max_turns: int) -> list[GameTask]:
    """`lineup` gives seat 0, 1, ... A short lineup is padded with its last entrant."""
    seated = list(lineup)[:players]
    seated += [seated[-1]] * (players - len(seated))
    tasks = []
    for index in range(games):
        shift = index % players
        seats = tuple(seated[(seat - shift) % players] for seat in range(players))
        tasks.append(GameTask(index, game_seed(seed, players, index), seats, length, max_turns))
    return tasks


def run_tournament(lineup: Sequence[Entrant], *, players: int = 4, games: int = 100, seed: int = 0,
                   processes: Optional[int] = None, pool=None, length: str = "standard",
                   max_turns: int = DEFAULT_MAX_TURNS) -> TournamentResult:
    """Plays `games` seeded games. Pass an open multiprocessing `pool` to reuse it across calls.
    Otherwise one is made with `processes` workers (default: all cores, and 1 runs in this process).
    Call it under `if __name__ == "__main__":` on Windows."""
    tasks = build_tasks(lineup, players, games, seed, length, max_turns)
    chunk = max(1, len(tasks) // (8 * (processes or multiprocessing.cpu_count())))
    if pool is not None:
        results = pool.map(play_task, tasks, chunksize=chunk)
    elif processes == 1:
        results = [play_task(task) for task in tasks]
    else:
        with multiprocessing.Pool(processes) as own_pool:
            results = own_pool.map(play_task, tasks, chunksize=chunk)
    return TournamentResult(players, sorted(results, key=lambda r: r.index))


def _entrant(spec: str, params: HeuristicParams) -> Entrant:
    if spec == "random":
        return random_entrant()
    if spec == "heuristic":
        return heuristic(params=params)
    raise ValueError(f"unknown entrant {spec!r}, use 'heuristic' or 'random'")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lineup", nargs="+", default=["heuristic", "random"],
                        help="entrants for seats 0, 1, ... The last fills the remaining seats")
    parser.add_argument("--players", nargs="+", type=int, default=[3, 4, 5])
    parser.add_argument("--games", type=int, default=120, help="games per player count")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--processes", type=int, default=None)
    parser.add_argument("--length", default="standard")
    parser.add_argument("--max-turns", type=int, default=DEFAULT_MAX_TURNS)
    parser.add_argument("--params", help="JSON file of HeuristicParams fields for 'heuristic'")
    parser.add_argument("--json", help="also write the summaries to this file")
    args = parser.parse_args()

    params = HeuristicParams()
    if args.params:
        with open(args.params) as f:
            params = HeuristicParams(**json.load(f))
    lineup = [_entrant(spec, params) for spec in args.lineup]
    summaries = []
    with multiprocessing.Pool(args.processes) as pool:
        for players in args.players:
            result = run_tournament(lineup, players=players, games=args.games, seed=args.seed, pool=pool,
                                    length=args.length, max_turns=args.max_turns)
            print(result.report(), flush=True)
            summaries.append(result.summary())
    if args.json:
        with open(args.json, "w") as f:
            json.dump(summaries, f, indent=2)


if __name__ == "__main__":
    main()
