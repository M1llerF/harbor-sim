"""Official round evaluation, run by the orchestrator from the frozen engine copy:

    cd runs/competition/engine
    python -m harbor_sim.arena.evaluate --round 2 --current A:2 B:2 --history A:1 B:1 \
        --digests digests.json --field 3:6 4:10 5:6 --h2h 3:4 4:8 5:4 --history-blocks 4:4 --workers 5

Every frozen folder is checked against the digest the orchestrator recorded at freeze time, and
the engine copy against its own, before any game is played. Seeds are drawn inside the run."""

from __future__ import annotations

import argparse
import json
import random
import secrets
import time
from pathlib import Path

from . import sandbox
from .freeze import ARCHIVE, ENGINE_COPY, verify
from .paths import COMPETITION, LOW_PYTHON_DIR
from .presets import STYLES, withheld_params
from .referee import ARENA_DIR, TimeControl
from .tournament import Entrant, plan, report, run

BASELINE = str(ARENA_DIR / "bots" / "baseline")


def pool(withheld: int = 0) -> list[Entrant]:
    entrants = [Entrant(style, BASELINE, {"style": style}) for style in STYLES]
    entrants.append(Entrant("unpredictable", BASELINE, {"style": "unpredictable"}))
    for i in range(withheld):
        params = withheld_params(secrets.randbits(62))
        entrants.append(Entrant(f"withheld{i}", BASELINE, {"params": params.__dict__}, None, "withheld"))
    return entrants


def counts(specs: list[str]) -> dict[int, int]:
    return {int(p): int(n) for p, n in (s.split(":") for s in specs)}


def frozen(tag: str, kind: str, digests: dict) -> Entrant:
    who, round_no = tag.split(":")
    folder = ARCHIVE / who / f"r{round_no}"
    verify(folder, digests[f"{who}{round_no}"])
    return Entrant(f"{who}{round_no}", str(folder), {}, who, kind)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--round", required=True)
    parser.add_argument("--current", nargs="+", default=[])
    parser.add_argument("--history", nargs="+", default=[])
    parser.add_argument("--digests", type=Path, required=True)
    parser.add_argument("--field", nargs="+", default=[])
    parser.add_argument("--h2h", nargs="+", default=[])
    parser.add_argument("--history-blocks", nargs="+", default=[])
    parser.add_argument("--withheld", type=int, default=0)
    parser.add_argument("--workers", type=int, default=5)
    parser.add_argument("--tag", default="")
    parser.add_argument("--minutes", type=float, default=None, help="wall-clock deadline for the games")
    args = parser.parse_args()

    digests = json.loads(args.digests.read_text())
    verify(ENGINE_COPY, digests["engine"])
    current = [frozen(t, "competitor", digests) for t in args.current]
    history = [frozen(t, "history", digests) for t in args.history]
    entrants_pool = pool(args.withheld)
    games = plan(current, history, entrants_pool, field_blocks=counts(args.field), h2h_blocks=counts(args.h2h),
                 history_blocks=counts(args.history_blocks), rng=random.Random(secrets.randbits(62)))
    name = f"round_{args.round}{args.tag}"
    out = COMPETITION / "results" / f"{name}.jsonl"
    print(f"{len(games)} games planned, written to {out}", flush=True)
    started = time.time()
    results = run(games, out, python=sandbox.low_python(LOW_PYTHON_DIR), workers=args.workers,
                  time_control=TimeControl(), deadline_seconds=args.minutes * 60 if args.minutes else None)
    focus = [e.name for e in current + history]
    text = report(results, f"Round {args.round} evaluation", focus)
    text += f"\nWall-clock: {(time.time() - started) / 60:.1f} min with {args.workers} workers.\n"
    (COMPETITION / "results" / f"{name}.md").write_text(text, encoding="utf-8")
    print(f"report: {COMPETITION / 'results' / (name + '.md')}")


if __name__ == "__main__":
    main()
