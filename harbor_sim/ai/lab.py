"""Fast native matches for development: a searcher or a parameter set against a population of policies.

Opponents are the arena's style presets, the reference parameters and random presets, played by the
native policy. Variants play the same deals from the same seat, so they compare in pairs."""

from __future__ import annotations

import ctypes as ct
import json
import multiprocessing
import random
import time
from dataclasses import replace
from pathlib import Path

import numpy as np

from ..agents import HeuristicParams
from ..arena.presets import STYLES, random_params
from ..state import setup_game
from . import bridge

EXTRA = {"end_check": 1.0, "noise": 0.0, "bid_noise": 0.0}
POLICY = Path(__file__).resolve().parent / "policy.json"
REFERENCE = Path(__file__).resolve().parent / "reference_params.json"
WORKERS = 6
SEARCH = {"seconds": 0.0, "sims": 400, "arms": 16, "max_extra_turns": 200, "margin_weight": 0.002,
          "prior_weight": 16, "prior_slope": 0.006, "horizon": 0, "net": 0,
          "plans": 1, "explore": 0.25, "idle_cost": 0.015, "bid_room": 1, "bid_boost": 0.0, "pop_from": 0, "pop_count": 0,
          "learn": 3}
CONFIG = len(SEARCH)


def vector(params: HeuristicParams, **extra) -> np.ndarray:
    return np.array([*params.to_vector(), *{**EXTRA, **extra}.values()], dtype=np.float32)


def reference_vector(players: int, **extra) -> np.ndarray:
    """A strong fixed opponent, and the start of every tuning run."""
    return vector(HeuristicParams(**json.loads(REFERENCE.read_text())[str(players)]), **extra)


def tuned_vector(players: int, noise: float = 0.0, bid_noise: float = 0.0) -> np.ndarray:
    """The policy tuned by ai/tune.py."""
    v = np.array(json.loads(POLICY.read_text())[str(players)], dtype=np.float32)
    v[-2:] = noise, bid_noise
    return v


def draw_opponent(rng: random.Random, players: int) -> np.ndarray:
    """A style preset (without an end-of-game check), the reference, or a random preset."""
    roll = rng.random()
    if roll < 0.55:
        return vector(rng.choice(list(STYLES.values())), end_check=0.0)
    if roll < 0.8:
        return reference_vector(players)
    return vector(random_params(rng, spread=0.6), end_check=rng.choice((0.0, 1.0)))


def pointer(array: np.ndarray):
    return array.ctypes.data_as(ct.c_void_p)


def _game(task) -> tuple:
    """One deal, one set of opponents, the subject in one seat (all drawn from the deal's seed)."""
    name, block, players, seed, params, search, sets, net, table = task
    lib = bridge.load()
    if search and search.get("horizon"):
        bridge.install(players, net and net.format(players))
    rng = random.Random(seed)
    seat = rng.randrange(players)
    par = np.zeros((5, lib.house_nparams()), dtype=np.float32)
    for i in range(players):
        par[i] = params if i == seat else draw_opponent(rng, players) if table is None else table[(i - (i > seat)) % len(table)]
    start = bridge.to_native(setup_game(players, seed=seed))
    flags, cfg, out = np.zeros(5, dtype=np.int32), np.zeros((5, CONFIG)), np.zeros(15)
    if search:
        flags[seat], cfg[seat] = 1, list({**SEARCH, **search}.values())
    lib.house_match(ct.byref(start), pointer(par), pointer(flags), pointer(cfg), pointer(sets), len(sets),
                    ct.c_uint64(seed), 400, pointer(out))
    return name, block, [players, out[seat], out[5 + seat], out[10] < 0, out[12], out[13], out[14]]


def evaluate(variants: dict[str, dict], blocks: int, seed: int = 0, counts=(3, 4, 4, 5), seconds: float = 55) -> dict[str, np.ndarray]:
    """Each named variant is a dict of params ({players: vector}), search (a dict or None),
    population ({players: array}), net (a path pattern such as 'value_{}.npz', or None for the bot's own)
    and table (the opponents in seat order, instead of random ones).
    Every variant plays the same deals. Stops after `seconds`, keeping the deals all variants finished."""
    bridge.load()
    tasks = []
    for b in range(blocks):
        n = counts[b % len(counts)]
        for name, v in variants.items():
            tasks.append((name, b, n, seed * 1_000_003 + b, v["params"][n], v.get("search"),
                          v.get("population", {}).get(n, v["params"][n][None]), v.get("net"), v.get("table")))
    done: dict[int, dict] = {}
    stop = time.monotonic() + seconds
    with multiprocessing.Pool(WORKERS) as pool:
        for name, b, row in pool.imap(_game, tasks, chunksize=1 if any(v.get("search") for v in variants.values()) else 16):
            done.setdefault(b, {})[name] = row
            if time.monotonic() > stop:
                pool.terminate()
                break
    whole = [d for _, d in sorted(done.items()) if len(d) == len(variants)]
    return {name: np.array([d[name] for d in whole]) for name in variants}


def _duel(task) -> tuple:
    block, players, seed, sides = task
    lib = bridge.load()
    rng = random.Random(seed)
    for slot, side in enumerate(sides):
        bridge.install(players, side.get("net") and side["net"].format(players), slot)
    seats = rng.sample(range(players), players // 2 * 2)
    team = {seat: k % 2 for k, seat in enumerate(seats)}
    if rng.random() < 0.5:
        team = {seat: 1 - k for seat, k in team.items()}
    par, flags = np.zeros((5, lib.house_nparams()), dtype=np.float32), np.zeros(5, dtype=np.int32)
    cfg, out = np.zeros((5, CONFIG)), np.zeros(15)
    for i in range(players):
        par[i] = reference_vector(players) if i in team else draw_opponent(rng, players)
        if i in team:
            flags[i], cfg[i] = 1, list({**SEARCH, **sides[team[i]]["search"], "net": team[i],
                                      "pop_from": team[i] * len(sides[0]["population"][players]),
                                      "pop_count": len(sides[team[i]]["population"][players])}.values())
    start, sets = bridge.to_native(setup_game(players, seed=seed)), np.concatenate([side["population"][players] for side in sides])
    lib.house_match(ct.byref(start), pointer(par), pointer(flags), pointer(cfg), pointer(sets), len(sets),
                    ct.c_uint64(seed), 400, pointer(out))
    win = [sum(out[i] for i in team if team[i] == k) / (players // 2) for k in (0, 1)]
    margin = [np.mean([out[5 + i] for i in team if team[i] == k]) for k in (0, 1)]
    return players, win[0], win[1], margin[0] - margin[1], out[10] < 0, 1000 * out[12] / max(1, out[13])


def duel(a: dict, b: dict, label: str = "", games: int = 100000, seed: int = 0, seconds: float = 55, counts=(3, 4, 4, 5)) -> float:
    """Two versions in the same games, in equal numbers. A spare seat goes to a population player.
    Each side: {search, population, net}. Prints a's win share minus b's."""
    bridge.load()
    tasks = ((k, counts[k % len(counts)], seed * 1_000_003 + k, (a, b)) for k in range(games))
    rows, stop = [], time.monotonic() + seconds
    with multiprocessing.Pool(WORKERS) as pool:
        for row in pool.imap(_duel, tasks):
            rows.append(row)
            if time.monotonic() > stop:
                pool.terminate()
                break
    r = np.array(rows)
    d = r[:, 1] - r[:, 2]
    half = 1.96 * d.std() / len(d) ** 0.5
    parts = " ".join(f"{k:.0f}p {d[r[:, 0] == k].mean():+.2f}" for k in sorted(set(r[:, 0])))
    print(f"{label:28s} n={len(r):4d} {r[:, 1].mean():.3f} vs {r[:, 2].mean():.3f}  diff {d.mean():+.3f}+-{half:.3f} ({parts}) "
          f"margin {r[:, 3].mean():+.1f} unfinished {r[:, 4].mean():.3f} ms/search {r[:, 5].mean():.0f}", flush=True)
    return d.mean()


def show(results: dict[str, np.ndarray]) -> None:
    first = next(iter(results.values()))
    for name, r in results.items():
        n, win = r[:, 0], r[:, 1]
        half = lambda x: 1.96 * x.std() / max(1, len(x)) ** 0.5
        parts = " ".join(f"{k:.0f}p {win[n == k].mean():.2f}" for k in sorted(set(n)))
        diff, dm = win - first[:, 1], r[:, 2] - first[:, 2]
        print(f"{name:22s} n={len(r):4d} win {win.mean():.3f}+-{half(win):.3f} ({parts}) diff {diff.mean():+.3f}+-{half(diff):.3f} "
              f"margin {r[:, 2].mean():+5.1f} (diff {dm.mean():+.1f}+-{half(dm):.1f}) unfinished {r[:, 3].mean():.3f} "
              f"ms/search {1000 * r[:, 4].sum() / max(1, r[:, 5].sum()):.0f} belief {r[:, 6].mean():.2f}", flush=True)


def plans(players: int) -> list[np.ndarray]:
    """The styles we consider for our own later turns: tuned, reference, a shipper, a wholesaler."""
    ship = vector(replace(STYLES["shipping"], bid_fraction=0.7, runoff_fraction=0.9))
    return [tuned_vector(players), reference_vector(players), ship, vector(STYLES["wholesale"])]


def population(players: int, us: np.ndarray, *others: np.ndarray, mixed: int = 0, seed: int = 99) -> np.ndarray:
    """Playout models: the first sets are our own plans. Opponents are drawn from all sets, which
    end with `mixed` random opponents."""
    rng = random.Random(seed)
    return np.stack([us, *others, *(draw_opponent(rng, players) for _ in range(mixed))])
