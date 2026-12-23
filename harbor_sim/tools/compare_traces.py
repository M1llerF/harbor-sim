"""Compare two trace files from trace_games.py and report the first divergence.

    python harbor_sim/tools/compare_traces.py before.json after.json

Exit code 0 if every game is identical, 1 otherwise."""

from __future__ import annotations

import json
import sys
from pathlib import Path

FIELDS = ("finished", "scores", "final_state_sha256")


def game_key(game: dict) -> tuple:
    return game.get("agents"), game["players"], game.get("length"), game["seed"]


def first_difference(before: dict, after: dict) -> str | None:
    for index, (old, new) in enumerate(zip(before["moves"], after["moves"])):
        if old != new:
            return f"move {index}: {old} != {new}"
    if len(before["moves"]) != len(after["moves"]):
        return f"move count {len(before['moves'])} != {len(after['moves'])}"
    for field in FIELDS:
        if before.get(field) != after.get(field):
            return f"{field}: {before.get(field)} != {after.get(field)}"
    return None


def compare(before: list[dict], after: list[dict]) -> list[str]:
    old_games = {game_key(g): g for g in before}
    new_games = {game_key(g): g for g in after}
    problems = [f"{key}: missing from the second file" for key in old_games if key not in new_games]
    problems += [f"{key}: missing from the first file" for key in new_games if key not in old_games]
    for key in old_games.keys() & new_games.keys():
        difference = first_difference(old_games[key], new_games[key])
        if difference:
            problems.append(f"{key}: {difference}")
    return sorted(problems)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) != 2:
        sys.exit(__doc__)
    before, after = (json.loads(Path(name).read_text()) for name in args)
    problems = compare(before, after)
    moves = sum(len(g["moves"]) for g in before)
    if problems:
        print(f"{len(problems)} of {len(before)} games differ. First divergence:")
        for line in problems[:10]:
            print("  " + line)
        return 1
    print(f"identical: {len(before)} games, {moves} moves")
    return 0


if __name__ == "__main__":
    sys.exit(main())
