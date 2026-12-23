"""CMA-ES search over `HeuristicParams` by self-play: `python -m harbor_sim.search.evolve`.

Each generation samples `popsize` parameter vectors (normalised to [0, 1] within
`HeuristicParams.bounds()`) and plays every one of them, plus the distribution mean, in the same
`games_per_eval` seeded games against the same opponents: a mix of the hand-tuned default, a hall
of fame of past means and this generation's candidates. Fitness is the win share plus a small
weight on the score margin. The run checkpoints after every generation to
`harbor_sim/runs/evolve_<tag>/checkpoint.json`, so `--resume` carries on where it stopped. When the
time budget runs out, a playoff with more games picks the best of the hall of fame and the final
mean, written to `best_params.json` in the run folder."""

from __future__ import annotations

import argparse
import json
import math
import multiprocessing
import os
import time
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from statistics import median
from typing import Optional, Sequence

import numpy as np

from ..agents import HeuristicParams
from ..tournament import DEFAULT_MAX_TURNS, Entrant, GameResult, GameTask, heuristic, play_task

RUNS_DIR = Path(__file__).resolve().parent.parent / "runs"
CANDIDATE = "candidate"
MARGIN_CLIP = 30.0
# Search seeds live far above the tournament's (seed*10 + players) * 1e6 range, so validation
# tournaments with ordinary seeds never replay a game the search has seen.
SEARCH_SEED_BASE = 10 ** 12
PLAYOFF_GENERATION = 90_000


def save_params(path: Path | str, params: HeuristicParams) -> None:
    """Writes the plain field dict that `tournament --params` and `load_params` read."""
    Path(path).write_text(json.dumps(asdict(params), indent=2) + "\n")


def load_params(path: Path | str) -> HeuristicParams:
    return HeuristicParams(**json.loads(Path(path).read_text()))


def to_unit(params: HeuristicParams) -> np.ndarray:
    low, high = HeuristicParams.bounds()
    return (params.to_vector() - low) / (high - low)


def from_unit(unit: Sequence[float]) -> HeuristicParams:
    low, high = HeuristicParams.bounds()
    return HeuristicParams.from_vector(low + np.clip(unit, 0.0, 1.0) * (high - low))


class CMAES:
    """(mu/mu_w, lambda)-CMA-ES on the unit cube, after Hansen's tutorial. Samples outside the
    cube are clipped, and the clipped points (those actually played) drive the update."""

    def __init__(self, mean: np.ndarray, sigma: float, popsize: int):
        n = len(mean)
        self.n, self.popsize = n, popsize
        self.mean = np.array(mean, dtype=float)
        self.sigma = float(sigma)
        self.cov = np.eye(n)
        self.path_c = np.zeros(n)
        self.path_s = np.zeros(n)
        self.updates = 0
        mu = popsize // 2
        weights = math.log(mu + 0.5) - np.log(np.arange(1, mu + 1))
        self.weights = weights / weights.sum()
        self.mueff = 1.0 / float(np.sum(self.weights ** 2))
        self.cc = (4 + self.mueff / n) / (n + 4 + 2 * self.mueff / n)
        self.cs = (self.mueff + 2) / (n + self.mueff + 5)
        self.c1 = 2 / ((n + 1.3) ** 2 + self.mueff)
        self.cmu = min(1 - self.c1, 2 * (self.mueff - 2 + 1 / self.mueff) / ((n + 2) ** 2 + self.mueff))
        self.damps = 1 + 2 * max(0.0, math.sqrt((self.mueff - 1) / (n + 1)) - 1) + self.cs
        self.chi_n = math.sqrt(n) * (1 - 1 / (4 * n) + 1 / (21 * n * n))

    def _eigen(self) -> tuple[np.ndarray, np.ndarray]:
        self.cov = (self.cov + self.cov.T) / 2
        variances, basis = np.linalg.eigh(self.cov)
        return np.sqrt(np.maximum(variances, 1e-20)), basis

    def ask(self, rng: np.random.Generator) -> np.ndarray:
        scales, basis = self._eigen()
        z = rng.standard_normal((self.popsize, self.n))
        samples = self.mean + self.sigma * (z * scales) @ basis.T
        return np.clip(samples, 0.0, 1.0)

    def tell(self, samples: np.ndarray, fitness: Sequence[float], min_sigma: float = 1e-3) -> None:
        """Higher fitness is better. With noisy fitness the step size keeps shrinking, so a floor
        keeps the search exploring."""
        order = np.argsort(-np.asarray(fitness), kind="stable")[:len(self.weights)]
        chosen = samples[order]
        old_mean = self.mean
        self.mean = self.weights @ chosen
        shift = (self.mean - old_mean) / self.sigma
        scales, basis = self._eigen()
        inverse_root = basis @ np.diag(1 / scales) @ basis.T
        self.path_s = (1 - self.cs) * self.path_s + math.sqrt(self.cs * (2 - self.cs) * self.mueff) * inverse_root @ shift
        self.updates += 1
        norm_s = float(np.linalg.norm(self.path_s))
        stalled = norm_s / math.sqrt(1 - (1 - self.cs) ** (2 * self.updates)) / self.chi_n >= 1.4 + 2 / (self.n + 1)
        self.path_c = (1 - self.cc) * self.path_c + (not stalled) * math.sqrt(self.cc * (2 - self.cc) * self.mueff) * shift
        steps = (chosen - old_mean) / self.sigma
        rank_mu = steps.T @ np.diag(self.weights) @ steps
        rank_one = np.outer(self.path_c, self.path_c) + stalled * self.cc * (2 - self.cc) * self.cov
        self.cov = (1 - self.c1 - self.cmu) * self.cov + self.c1 * rank_one + self.cmu * rank_mu
        self.sigma *= math.exp((self.cs / self.damps) * (norm_s / self.chi_n - 1))
        self.sigma = float(np.clip(self.sigma, min_sigma, 0.5))

    def to_dict(self) -> dict:
        return {"mean": self.mean.tolist(), "sigma": self.sigma, "cov": self.cov.tolist(),
                "path_c": self.path_c.tolist(), "path_s": self.path_s.tolist(),
                "updates": self.updates, "popsize": self.popsize}

    @classmethod
    def from_dict(cls, data: dict) -> CMAES:
        cma = cls(np.array(data["mean"]), data["sigma"], data["popsize"])
        cma.cov = np.array(data["cov"])
        cma.path_c = np.array(data["path_c"])
        cma.path_s = np.array(data["path_s"])
        cma.updates = data["updates"]
        return cma


@dataclass(frozen=True)
class SearchConfig:
    players: int = 4
    length: str = "standard"
    popsize: int = 14
    games_per_eval: int = 64
    seed: int = 0
    sigma0: float = 0.15
    margin_weight: float = 0.01
    min_sigma: float = 0.05
    hall_of_fame_every: int = 5
    hall_of_fame_size: int = 10
    playoff_games: int = 240
    max_turns: int = DEFAULT_MAX_TURNS


@dataclass
class SearchState:
    config: SearchConfig
    cma: CMAES
    generation: int = 0
    elapsed: float = 0.0
    hall_of_fame: list = None
    history: list = None
    best: Optional[dict] = None
    playoff: Optional[dict] = None
    finished: bool = False

    def __post_init__(self) -> None:
        self.hall_of_fame = self.hall_of_fame or []
        self.history = self.history or []

    def to_dict(self) -> dict:
        return {"config": asdict(self.config), "generation": self.generation, "elapsed": self.elapsed,
                "cma": self.cma.to_dict(), "mean_params": asdict(from_unit(self.cma.mean)),
                "hall_of_fame": self.hall_of_fame, "best": self.best, "playoff": self.playoff,
                "finished": self.finished, "history": self.history}

    @classmethod
    def from_dict(cls, data: dict) -> SearchState:
        known = {f.name for f in fields(SearchConfig)}
        config = SearchConfig(**{k: v for k, v in data["config"].items() if k in known})
        return cls(config, CMAES.from_dict(data["cma"]), data["generation"], data["elapsed"],
                   data["hall_of_fame"], data["history"], data["best"], data["playoff"], data["finished"])


def new_search(config: SearchConfig) -> SearchState:
    return SearchState(config, CMAES(to_unit(HeuristicParams()), config.sigma0, config.popsize))


def checkpoint_path(run_dir: Path) -> Path:
    return run_dir / "checkpoint.json"


def save_checkpoint(run_dir: Path, search: SearchState) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    temporary = run_dir / "checkpoint.json.tmp"
    temporary.write_text(json.dumps(search.to_dict(), indent=1))
    os.replace(temporary, checkpoint_path(run_dir))


def load_checkpoint(run_dir: Path) -> SearchState:
    return SearchState.from_dict(json.loads(checkpoint_path(run_dir).read_text()))


def search_seed(config: SearchConfig, generation: int, game: int) -> int:
    return SEARCH_SEED_BASE + config.seed * 10 ** 10 + generation * 10 ** 5 + game


def draw_opponents(rng: np.random.Generator, games: int, seats: int, hall_of_fame: list[Entrant],
                   population: list[Entrant]) -> list[list[Entrant]]:
    """For each game, `seats` opponents, each drawn from an equally likely source: the default,
    the hall of fame or the current population (sources that are empty are skipped)."""
    sources = [[heuristic("default")]] + [pool for pool in (hall_of_fame, population) if pool]
    return [[sources[k][rng.integers(len(sources[k]))] for k in rng.integers(len(sources), size=seats)]
            for _ in range(games)]


def build_eval_tasks(candidates: list[HeuristicParams], opponents: list[list[Entrant]],
                     config: SearchConfig, generation: int) -> list[GameTask]:
    """Every candidate plays the same games: same seeds, same opponents in the same seats, with
    its own seat rotating from game to game (common random numbers)."""
    tasks = []
    for c, params in enumerate(candidates):
        me = heuristic(CANDIDATE, params)
        for game, rivals in enumerate(opponents):
            seat = game % config.players
            seats = tuple(rivals[:seat]) + (me,) + tuple(rivals[seat:])
            tasks.append(GameTask(c * len(opponents) + game, search_seed(config, generation, game),
                                  seats, config.length, config.max_turns))
    return tasks


def play_all(tasks: list[GameTask], pool) -> list[GameResult]:
    if pool is None:
        return [play_task(task) for task in tasks]
    chunk = max(1, len(tasks) // (8 * (os.cpu_count() or 8)))
    return sorted(pool.map(play_task, tasks, chunksize=chunk), key=lambda r: r.index)


def game_outcome(result: GameResult) -> tuple[float, float]:
    """The candidate's win share and its margin over the best other score."""
    seat = result.seats.index(CANDIDATE)
    win = 1 / len(result.winners) if seat in result.winners else 0.0
    margin = result.scores[seat] - max(s for i, s in enumerate(result.scores) if i != seat)
    return win, margin


@dataclass(frozen=True)
class Evaluation:
    fitness: float
    win_rate: float
    margin: float
    stall_rate: float


def evaluate(results: list[GameResult], margin_weight: float) -> Evaluation:
    outcomes = [game_outcome(r) for r in results]
    win = float(np.mean([w for w, _ in outcomes]))
    margin = float(np.mean([m for _, m in outcomes]))
    clipped = float(np.mean([np.clip(m, -MARGIN_CLIP, MARGIN_CLIP) for _, m in outcomes]))
    stalls = float(np.mean([not r.finished for r in results]))
    return Evaluation(win + margin_weight * clipped, win, margin, stalls)


def evaluate_candidates(candidates: list[HeuristicParams], opponents: list[list[Entrant]],
                        config: SearchConfig, generation: int, pool) -> list[Evaluation]:
    results = play_all(build_eval_tasks(candidates, opponents, config, generation), pool)
    games = len(opponents)
    return [evaluate(results[c * games:(c + 1) * games], config.margin_weight) for c in range(len(candidates))]


def hall_of_fame_entrants(search: SearchState) -> list[Entrant]:
    return [heuristic(f"hof{i}", HeuristicParams(**entry["params"])) for i, entry in enumerate(search.hall_of_fame)]


def run_generation(search: SearchState, pool) -> dict:
    """Plays one generation, updates the distribution and returns its history entry."""
    config, generation = search.config, search.generation
    start = time.perf_counter()
    rng = np.random.default_rng([config.seed, generation])
    samples = search.cma.ask(rng)
    candidates = [from_unit(x) for x in samples]
    population = [heuristic(f"pop{i}", p) for i, p in enumerate(candidates)]
    opponents = draw_opponents(rng, config.games_per_eval, config.players - 1,
                               hall_of_fame_entrants(search), population)
    mean_params = from_unit(search.cma.mean)
    evaluations = evaluate_candidates(candidates + [mean_params], opponents, config, generation, pool)
    scored, mean_eval = evaluations[:-1], evaluations[-1]
    search.cma.tell(samples, [e.fitness for e in scored], config.min_sigma)
    top = int(np.argmax([e.fitness for e in scored]))
    search.best = {"generation": generation, "params": asdict(candidates[top]), **asdict(scored[top])}
    search.generation += 1
    if search.generation % config.hall_of_fame_every == 0:
        search.hall_of_fame.append({"generation": search.generation, "params": asdict(from_unit(search.cma.mean))})
        search.hall_of_fame = search.hall_of_fame[-config.hall_of_fame_size:]
    seconds = time.perf_counter() - start
    return {"generation": generation, "sigma": search.cma.sigma, "games": len(evaluations) * len(opponents),
            "seconds": round(seconds, 2), "best_fitness": scored[top].fitness,
            "median_fitness": median(e.fitness for e in scored),
            "mean_fitness": mean_eval.fitness, "mean_win_rate": mean_eval.win_rate,
            "mean_margin": mean_eval.margin,
            "stall_rate": float(np.mean([e.stall_rate for e in evaluations]))}


def run_playoff(search: SearchState, pool) -> dict:
    """Plays the hall of fame, the final mean and the default against the default and the hall of
    fame, on seeds the generations never used, and keeps the entry with the best fitness."""
    config = search.config
    entries = [("default", HeuristicParams())] + [(f"hof gen {e['generation']}", HeuristicParams(**e["params"]))
                                                   for e in search.hall_of_fame]
    entries.append((f"mean gen {search.generation}", from_unit(search.cma.mean)))
    rng = np.random.default_rng([config.seed, PLAYOFF_GENERATION])
    opponents = draw_opponents(rng, config.playoff_games, config.players - 1, hall_of_fame_entrants(search), [])
    evaluations = evaluate_candidates([p for _, p in entries], opponents, config, PLAYOFF_GENERATION, pool)
    table = [{"name": name, **asdict(e)} for (name, _), e in zip(entries, evaluations)]
    winner = max(range(len(entries)), key=lambda i: evaluations[i].fitness)
    return {"games": config.playoff_games, "table": table, "winner": entries[winner][0],
            "params": asdict(entries[winner][1])}


def log_line(entry: dict) -> str:
    return (f"gen {entry['generation']:4d}  sigma {entry['sigma']:.3f}  best {entry['best_fitness']:.3f}  "
            f"median {entry['median_fitness']:.3f}  mean-entrant {entry['mean_fitness']:.3f} "
            f"(win {entry['mean_win_rate']:.3f}, margin {entry['mean_margin']:+.1f})  "
            f"stalls {entry['stall_rate']:.3f}  {entry['seconds']:.0f} s")


def counted_seconds(seconds: float, history: list[dict]) -> float:
    """A generation far slower than usual means the machine slept. Count a typical one instead."""
    if len(history) < 3:
        return seconds
    typical = median(entry["seconds"] for entry in history[-10:])
    return min(seconds, 5 * typical)


def run_search(search: SearchState, run_dir: Path, hours: float, pool=None,
               max_generations: Optional[int] = None, verbose: bool = True) -> SearchState:
    """Runs generations until the total time (over all resumes, sleep excluded) would pass
    `hours`, leaving room for the playoff, or until `max_generations` in total. Then runs the
    playoff."""
    budget = hours * 3600
    search.finished = False
    while max_generations is None or search.generation < max_generations:
        last = search.history[-1] if search.history else None
        if last:
            playoff_seconds = last["seconds"] * (len(search.hall_of_fame) + 2) * search.config.playoff_games / last["games"]
            if search.elapsed + last["seconds"] + playoff_seconds > budget:
                break
        entry = run_generation(search, pool)
        entry["seconds"] = round(counted_seconds(entry["seconds"], search.history), 2)
        search.elapsed = entry["elapsed"] = round(search.elapsed + entry["seconds"], 1)
        search.history.append(entry)
        save_checkpoint(run_dir, search)
        if verbose:
            print(log_line(entry), flush=True)
    playoff_start = time.perf_counter()
    search.playoff = run_playoff(search, pool)
    search.elapsed = round(search.elapsed + time.perf_counter() - playoff_start, 1)
    search.finished = True
    save_checkpoint(run_dir, search)
    save_params(run_dir / "best_params.json", HeuristicParams(**search.playoff["params"]))
    if verbose:
        for row in search.playoff["table"]:
            print(f"playoff  {row['name']:<16} fitness {row['fitness']:.3f}  win {row['win_rate']:.3f}  "
                  f"margin {row['margin']:+.1f}", flush=True)
        print(f"winner: {search.playoff['winner']}; total {search.elapsed / 3600:.2f} h", flush=True)
    return search


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    defaults = SearchConfig()
    parser.add_argument("--players", type=int, default=defaults.players)
    parser.add_argument("--length", default=defaults.length)
    parser.add_argument("--hours", type=float, default=3.0, help="total wall-clock budget, over all resumes")
    parser.add_argument("--games-per-eval", type=int, default=defaults.games_per_eval)
    parser.add_argument("--popsize", type=int, default=defaults.popsize)
    parser.add_argument("--seed", type=int, default=defaults.seed)
    parser.add_argument("--playoff-games", type=int, default=defaults.playoff_games)
    parser.add_argument("--generations", type=int, default=None, help="stop after this many generations in total")
    parser.add_argument("--processes", type=int, default=None)
    parser.add_argument("--tag", default="main")
    parser.add_argument("--resume", action="store_true",
                        help="continue the checkpoint in runs/evolve_<tag>/ (its config wins over the flags)")
    args = parser.parse_args()

    run_dir = RUNS_DIR / f"evolve_{args.tag}"
    if args.resume:
        search = load_checkpoint(run_dir)
        print(f"resuming {run_dir} at generation {search.generation}, {search.elapsed / 3600:.2f} h used", flush=True)
    else:
        if checkpoint_path(run_dir).exists():
            parser.error(f"{run_dir} already has a checkpoint, use --resume or another --tag")
        search = new_search(SearchConfig(players=args.players, length=args.length, popsize=args.popsize,
                                         games_per_eval=args.games_per_eval, seed=args.seed,
                                         playoff_games=args.playoff_games))
    with multiprocessing.Pool(args.processes) as pool:
        run_search(search, run_dir, args.hours, pool, args.generations)


if __name__ == "__main__":
    main()
