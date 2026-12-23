"""Makes self-play data and trains the value network: `python -m harbor_sim.ai.train PLAYERS [options]`.

Data come from the native engine (policies from the population, or searches with --sims). Torch trains.
The bot needs only the weights, saved as ai/value_<players>.npz and run by native/net.hpp."""

from __future__ import annotations

import argparse
import ctypes as ct
import multiprocessing
import random
import time
from pathlib import Path

import numpy as np

from ..state import setup_game
from . import bridge
from .bridge import install, net_path
from .lab import CONFIG, SEARCH, WORKERS, draw_opponent, pointer, reference_vector

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "runs" / "ai"
BATCH = 50


def _generate(task):
    players, seed, search, keep = task
    lib = bridge.load()
    if search:
        install(players)
    rng = random.Random(seed)
    games = BATCH if not search else 5
    starts = (bridge.NState * games)(*[bridge.to_native(setup_game(players, seed=rng.getrandbits(48))) for _ in range(games)])
    params = np.zeros((games, 5, lib.house_nparams()), dtype=np.float32)
    for g in range(games):
        for i in range(players):
            params[g, i] = reference_vector(players) if search or rng.random() < 0.4 else draw_opponent(rng, players)
            params[g, i, -2:] = rng.choice(((0, 0), (1.0, 0.1), (2.5, 0.2)))
    cfg = np.array(list({**SEARCH, "sims": 0, **(search or {})}.values()), dtype=np.float64)
    assert len(cfg) == CONFIG
    X = np.zeros((games * keep, lib.house_feature_count(players)), dtype=np.float32)
    Y = np.zeros((games * keep, 2 * players), dtype=np.float32)
    rows = lib.house_generate(starts, games, pointer(params), pointer(cfg), ct.c_uint64(seed), keep, 400, pointer(X), pointer(Y))
    return X[:rows].astype(np.float16), Y[:rows].astype(np.float16)


def generate(players: int, rows: int, seconds: float, search: dict | None = None, keep: int = 12, seed: int | None = None):
    seed = seed if seed is not None else random.getrandbits(40)
    X, Y, have, stop = [], [], 0, time.monotonic() + seconds
    with multiprocessing.Pool(WORKERS) as pool:
        for x, y in pool.imap_unordered(_generate, ((players, seed + k, search, keep) for k in range(10**7))):
            X.append(x); Y.append(y); have += len(x)
            if have >= rows or time.monotonic() > stop:
                pool.terminate()
                break
    return np.concatenate(X), np.concatenate(Y)


def fit(players: int, X: np.ndarray, Y: np.ndarray, h1: int = 96, h2: int = 32, epochs: int = 6, start: Path | None = None,
        out: Path | None = None) -> float:
    import torch
    from torch import nn
    torch.set_num_threads(4)
    torch.manual_seed(1)
    n, held = players, len(X) // 20  # games stay together in order, so the last rows are unseen games
    net = nn.Sequential(nn.Linear(X.shape[1], h1), nn.ReLU(), nn.Linear(h1, h2), nn.ReLU(), nn.Linear(h2, 2 * n))
    if start is not None and start.exists():
        z = np.load(start)
        with torch.no_grad():
            for i, k in ((0, "1"), (2, "2"), (4, "3")):
                net[i].weight.copy_(torch.tensor(z["w" + k])); net[i].bias.copy_(torch.tensor(z["b" + k]))
    x, y = torch.from_numpy(X), torch.from_numpy(Y)
    train = len(X) - held
    size, steps = 1024, epochs * (train // 1024)
    opt = torch.optim.AdamW(net.parameters(), lr=2e-3, weight_decay=1e-4)
    plan = torch.optim.lr_scheduler.OneCycleLR(opt, 3e-3, total_steps=steps + 1)

    def losses(xb, yb):
        o = net(xb)
        return -(yb[:, :n] * torch.log_softmax(o[:, :n], 1)).sum(1).mean(), ((o[:, n:] - yb[:, n:]) ** 2).mean()

    def check():
        with torch.no_grad():
            return [float(v) for v in losses(x[train:].float(), y[train:].float())]
    for _ in range(epochs):
        order = torch.randperm(train)
        for i in range(0, train - size, size):
            idx = order[i:i + size]
            a, b = losses(x[idx].float(), y[idx].float())
            opt.zero_grad(); (a + 0.5 * b).backward(); opt.step(); plan.step()
    ce, mse = check()
    print(f"{n}p: {train} rows, held-out win loss {ce:.4f} (knowing nothing: {np.log(n):.4f}), margin rmse ${30 * mse ** 0.5:.1f}", flush=True)
    w = {f"{kind}{k}": getattr(net[i], name).detach().numpy().astype(np.float32)
         for i, k in ((0, "1"), (2, "2"), (4, "3")) for kind, name in (("w", "weight"), ("b", "bias"))}
    np.savez(out or net_path(players), **w)
    return ce


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("players", type=int, nargs="+")
    parser.add_argument("--rows", type=int, default=10**9)
    parser.add_argument("--seconds", type=float, default=60, help="of data making, per player count")
    parser.add_argument("--sims", type=int, default=0, help="playouts per decision of the players that make the data")
    parser.add_argument("--horizon", type=int, default=4)
    parser.add_argument("--keep", type=int, default=12, help="positions kept per game")
    parser.add_argument("--save", help="only make data, into runs/ai/<save>_<players>.npz")
    args = parser.parse_args()
    search = {"sims": args.sims, "horizon": args.horizon} if args.sims else None
    for players in args.players:
        X, Y = generate(players, args.rows, args.seconds, search, args.keep)
        if args.save:
            DATA.mkdir(parents=True, exist_ok=True)
            np.savez(DATA / f"{args.save}_{players}.npz", X=X, Y=Y)
            print(f"{players}p: {len(X)} rows saved", flush=True)
        else:
            fit(players, X, Y)


if __name__ == "__main__":
    main()
