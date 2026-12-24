"""Official evaluation: sandboxed bots, secret seeds, duplicate seat-rotation blocks.

A block is one secret seed and one lineup, played in every cyclic seat rotation, so seat and deal
luck cancel inside it. Formats:
- field:   one focus bot against pool opponents. The same seeds and opponents are given to every focus
           bot (current and past versions of both sides), so their results are paired.
- h2h:     the current A and B together, plus pool opponents.
- history: a current bot against the other side's past versions, plus pool opponents.
Two bots of one lineage never share a game. Results stream to a JSONL file, so a run resumes."""

from __future__ import annotations

import json
import math
import multiprocessing
import random
import secrets
import statistics
from dataclasses import asdict, dataclass, field
from itertools import combinations
from pathlib import Path
from typing import Callable, Iterable, Optional

import numpy as np

from .referee import BotSpec, Confinement, MatchResult, TimeControl, run_match

Z95 = 1.959964


@dataclass(frozen=True)
class Entrant:
    name: str
    path: str
    options: dict = field(default_factory=dict)
    lineage: Optional[str] = None
    kind: str = "pool"  # competitor, history, pool, withheld

    def spec(self) -> BotSpec:
        return BotSpec(self.name, Path(self.path), self.options, self.lineage)


@dataclass(frozen=True)
class Game:
    block: str
    format: str
    rotation: int
    seed: int
    seats: tuple[Entrant, ...]
    focus: tuple[str, ...]


def _rotations(block: str, fmt: str, seed: int, lineup: list[Entrant], focus: tuple[str, ...]) -> list[Game]:
    n = len(lineup)
    return [Game(block, fmt, r, seed, tuple(lineup[(i - r) % n] for i in range(n)), focus) for r in range(n)]


def plan(current: list[Entrant], history: list[Entrant], pool: list[Entrant], *, field_blocks: dict[int, int],
         h2h_blocks: dict[int, int], history_blocks: dict[int, int], rng: random.Random) -> list[Game]:
    """Block counts are per player count. Seeds come from `secrets`, never from `rng`."""
    games: list[Game] = []
    focus_all = current + history
    for players, count in field_blocks.items():
        for b in range(count):
            seed = secrets.randbits(62)
            opponents = rng.sample(pool, players - 1)
            for focus in focus_all:
                games += _rotations(f"F{players}-{b}-{focus.name}", "field", seed, [focus, *opponents],
                                    (focus.name,))
    for players, count in h2h_blocks.items():
        for b in range(count):
            seed = secrets.randbits(62)
            lineup = [*current, *rng.sample(pool, players - len(current))]
            games += _rotations(f"H{players}-{b}", "h2h", seed, lineup, tuple(e.name for e in current))
    by_lineage: dict[str, list[Entrant]] = {}
    for entrant in history:
        by_lineage.setdefault(entrant.lineage, []).append(entrant)
    for players, count in history_blocks.items():
        for b in range(count):
            for now in current:
                olds = [e for lineage, es in by_lineage.items() if lineage != now.lineage for e in es]
                if not olds:
                    continue
                seed = secrets.randbits(62)
                lineup = [now, rng.choice(olds), *rng.sample(pool, players - 2)]
                games += _rotations(f"P{players}-{b}-{now.name}", "history", seed, lineup, (now.name,))
    for game in games:
        lineages = [e.lineage for e in game.seats if e.lineage]
        assert len(lineages) == len(set(lineages)), f"one lineage twice in {game.block}"
    return games


def _play(task: tuple[Game, dict, dict]) -> dict:
    return play_game(task)[0]


def play_game(task: tuple[Game, dict, dict], record: bool = False) -> tuple[dict, MatchResult]:
    """One game as a line for the results file, and all there is to know about it."""
    game, confinement, time_control = task
    confinement = Confinement(python=Path(confinement["python"]) if confinement["python"] else None,
                              local=confinement["local"])
    result = run_match([e.spec() for e in game.seats], game.seed, time_control=TimeControl(**time_control),
                       confinement=confinement, record=record)
    seats = []
    for entrant, stats in zip(game.seats, result.seats):
        latencies = sorted(stats.latencies) or [0.0]
        seats.append({"name": entrant.name, "kind": entrant.kind, "strikes": stats.strikes, "timeouts": stats.timeouts,
                      "illegal": stats.illegal, "crashed": stats.crashed, "forfeited": stats.forfeited,
                      "decisions": stats.decisions, "think": stats.think_seconds, "max": stats.max_decision,
                      "p95": latencies[int(0.95 * (len(latencies) - 1))], "cpu": stats.cpu_seconds,
                      "peak_mb": stats.peak_memory_mb, "errors": stats.errors[:3]})
    row = {"block": game.block, "format": game.format, "rotation": game.rotation, "seed": game.seed,
            "focus": list(game.focus), "players": len(game.seats), "finished": result.finished,
            "scores": list(result.scores), "winners": list(result.winners), "turns": result.turns,
            "seconds": result.seconds, "cards": [list(c) for c in result.cards], "seats": seats}
    return row, result


def run(games: list[Game], out: Path, *, python: Optional[Path], workers: int = 5,
        time_control: TimeControl = TimeControl(), local: bool = False,
        deadline_seconds: Optional[float] = None, play: Callable[[tuple], dict] = _play) -> list[dict]:
    """Plays every game not yet in `out` and returns all results. Order is randomised so that a
    run cut short by the deadline is still a fair sample (whole blocks may be incomplete)."""
    import time
    stop_at = None if deadline_seconds is None else time.monotonic() + deadline_seconds
    done = {(r["block"], r["rotation"]) for r in load(out)} if out.exists() else set()
    todo = [g for g in games if (g.block, g.rotation) not in done]
    random.Random(len(games)).shuffle(todo)
    confinement = {"python": str(python) if python else None, "local": local}
    tasks = [(g, confinement, asdict(time_control)) for g in todo]
    out.parent.mkdir(parents=True, exist_ok=True)
    with multiprocessing.Pool(workers) as pool, open(out, "a") as sink:
        for result in pool.imap_unordered(play, tasks):
            sink.write(json.dumps(result) + "\n")
            sink.flush()
            if stop_at is not None and time.monotonic() > stop_at:
                pool.terminate()  # workers' job handles close, which kills their bots
                break
    return load(out)


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def win_share(result: dict, seat: int) -> float:
    if not result["finished"] or seat not in result["winners"]:
        return 0.0
    return 1 / len(result["winners"])


def margin(result: dict, seat: int) -> float:
    scores = result["scores"]
    return scores[seat] - max(s for i, s in enumerate(scores) if i != seat)


def interval(values: list[float]) -> tuple[float, float]:
    if len(values) < 2:
        return (values[0] if values else math.nan), math.inf
    return statistics.mean(values), Z95 * statistics.stdev(values) / math.sqrt(len(values))


def fmt(values: list[float], digits: int = 3) -> str:
    mean, half = interval(values)
    return f"{mean:.{digits}f} ± {half:.{digits}f}" if values else "-"


def seat_rows(results: Iterable[dict]):
    for r in results:
        for seat, s in enumerate(r["seats"]):
            yield r, seat, s


def entrant_table(results: list[dict], names: list[str], where=lambda r, seat: True) -> list[str]:
    lines = ["| bot | seat-games | win share | fair share | margin | score | stalls |", "|---|---|---|---|---|---|---|"]
    for name in names:
        rows = [(r, seat) for r, seat, s in seat_rows(results) if s["name"] == name and where(r, seat)]
        if not rows:
            continue
        wins = [win_share(r, seat) for r, seat in rows]
        fair = statistics.mean(1 / r["players"] for r, _ in rows)
        lines.append(f"| {name} | {len(rows)} | {fmt(wins)} | {fair:.3f} | {fmt([margin(r, s) for r, s in rows], 1)} | "
                     f"{statistics.mean(r['scores'][s] for r, s in rows):.1f} | "
                     f"{sum(not r['finished'] for r, _ in rows)} |")
    return lines


def paired_field(results: list[dict], a: str, b: str) -> Optional[tuple[str, str, int]]:
    """Paired difference a - b over field blocks that share seed and rotation."""
    by_key: dict[tuple, dict[str, tuple[float, float]]] = {}
    for r in results:
        if r["format"] != "field":
            continue
        key = (r["seed"], r["rotation"])
        seat = next(i for i, s in enumerate(r["seats"]) if s["name"] == r["focus"][0])
        by_key.setdefault(key, {})[r["focus"][0]] = (win_share(r, seat), margin(r, seat))
    pairs = [(v[a], v[b]) for v in by_key.values() if a in v and b in v]
    if len(pairs) < 2:
        return None
    return (fmt([x[0] - y[0] for x, y in pairs]), fmt([x[1] - y[1] for x, y in pairs], 1), len(pairs))


def bradley_terry(results: list[dict], iterations: int = 300) -> dict[str, float]:
    """Ratings (Elo scale, mean 0 over all bots) from every pairwise finish order in every game."""
    names = sorted({s["name"] for r in results for s in r["seats"]})
    index = {n: i for i, n in enumerate(names)}
    wins = np.full((len(names), len(names)), 0.01)  # a tiny prior keeps every rating finite
    for r in results:
        if not r["finished"]:
            continue
        for i, j in combinations(range(r["players"]), 2):
            a, b = index[r["seats"][i]["name"]], index[r["seats"][j]["name"]]
            if a == b:
                continue
            si, sj = r["scores"][i], r["scores"][j]
            wins[a, b] += 1.0 if si > sj else 0.5 if si == sj else 0.0
            wins[b, a] += 1.0 if sj > si else 0.5 if si == sj else 0.0
    strength = np.ones(len(names))
    games = wins + wins.T
    for _ in range(iterations):
        denominator = (games / (strength[:, None] + strength[None, :])).sum(axis=1)
        strength = wins.sum(axis=1) / denominator
        strength /= np.exp(np.log(strength).mean())
    return {n: 400 * math.log10(strength[index[n]]) for n in names}


def report(results: list[dict], title: str, focus_names: list[str]) -> str:
    names = list(dict.fromkeys([*focus_names, *(s["name"] for _, _, s in seat_rows(results))]))
    lines = [f"# {title}", "", f"{len(results)} games, {sum(r['seconds'] for r in results) / 3600:.2f} game-hours "
             f"(sum over parallel workers).", "", "## Overall rating (Bradley-Terry, Elo scale)", "",
             "| bot | rating |", "|---|---|"]
    for name, rating in sorted(bradley_terry(results).items(), key=lambda kv: -kv[1]):
        lines.append(f"| {name} | {rating:+.0f} |")
    for fmt_name in ("field", "h2h", "history"):
        subset = [r for r in results if r["format"] == fmt_name]
        if subset:
            lines += ["", f"## Format: {fmt_name} (focus seats only)", ""]
            lines += entrant_table(subset, focus_names, lambda r, seat: r["seats"][seat]["name"] in r["focus"])
    lines += ["", "## By player count (all formats, focus seats)", ""]
    for players in sorted({r["players"] for r in results}):
        lines += [f"### {players} players", ""]
        lines += entrant_table([r for r in results if r["players"] == players], focus_names,
                               lambda r, seat: r["seats"][seat]["name"] in r["focus"]) + [""]
    lines += ["## By seat (all formats, focus seats, seat 0 moves first only if it is the first player)", "",
              "| bot | " + " | ".join(f"seat {i}" for i in range(5)) + " |", "|---|" + "---|" * 5]
    for name in focus_names:
        cells = []
        for seat_no in range(5):
            w = [win_share(r, seat) for r, seat, s in seat_rows(results) if s["name"] == name and seat == seat_no
                 and name in r["focus"]]
            cells.append(f"{statistics.mean(w):.2f} (n={len(w)})" if w else "-")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "## Against each opponent (focus seat's win share in games where that opponent sat)", ""]
    opponents = sorted({s["name"] for _, _, s in seat_rows(results)} - set(focus_names))
    lines += ["| bot | " + " | ".join(opponents) + " |", "|---|" + "---|" * len(opponents)]
    for name in focus_names:
        cells = []
        for opp in opponents:
            w = [win_share(r, seat) for r, seat, s in seat_rows(results) if s["name"] == name and name in r["focus"]
                 and any(o["name"] == opp for o in r["seats"])]
            cells.append(f"{statistics.mean(w):.2f}" if w else "-")
        lines.append(f"| {name} | " + " | ".join(cells) + " |")
    lines += ["", "## Paired field comparisons (row minus column: win share, margin)", ""]
    for a, b in combinations(focus_names, 2):
        paired = paired_field(results, a, b)
        if paired:
            lines.append(f"- {a} minus {b}: win share {paired[0]}, margin {paired[1]} (n={paired[2]} paired games)")
    lines += ["", "## Cost and conduct", "", "| bot | decisions | mean s/decision | p95 (max over games) | max | "
              "CPU s/game | peak MB | strikes | timeouts | illegal | crashes |", "|---|---|---|---|---|---|---|---|---|---|---|"]
    for name in names:
        seats = [s for _, _, s in seat_rows(results) if s["name"] == name]
        decisions = sum(s["decisions"] for s in seats)
        lines.append(f"| {name} | {decisions} | {sum(s['think'] for s in seats) / max(1, decisions):.4f} | "
                     f"{max(s['p95'] for s in seats):.3f} | {max(s['max'] for s in seats):.3f} | "
                     f"{statistics.mean(s['cpu'] for s in seats):.2f} | {max(s['peak_mb'] for s in seats):.0f} | "
                     f"{sum(s['strikes'] for s in seats)} | {sum(s['timeouts'] for s in seats)} | "
                     f"{sum(s['illegal'] for s in seats)} | {sum(s['crashed'] for s in seats)} |")
    errors = [(s["name"], e) for _, _, s in seat_rows(results) for e in s["errors"]]
    if errors:
        lines += ["", "## First errors", ""] + [f"- {n}: `{e[:300]}`" for n, e in errors[:12]]
    lines += ["", f"Stalled games: {sum(not r['finished'] for r in results)} of {len(results)}."]
    return "\n".join(lines) + "\n"
