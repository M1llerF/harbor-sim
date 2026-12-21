"""Record seeded games as move traces, to compare two engine versions.

Standalone: it imports harbor_sim from --root and uses only APIs that every version since
Phase 3 has (setup_game, play_game, HeuristicAgent, HeuristicParams, RandomAgent).

    python harbor_sim/tools/trace_games.py --root <folder holding harbor_sim> \
        --agents heuristic --players 3 4 5 --seeds 0-99 --out traces.json

Agent seeds follow the tournament: game_seed * 10 + seat."""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from dataclasses import astuple
from pathlib import Path

AGENT_MIXES = ("heuristic", "random", "mixed")


def parse_seeds(text: str) -> range:
    first, _, last = text.partition("-")
    return range(int(first), int(last or first) + 1)


def make_agents(mix: str, players: int, game_seed: int, params):
    from harbor_sim.agents import HeuristicAgent, RandomAgent

    def agent(seat: int):
        seed = game_seed * 10 + seat
        use_heuristic = mix == "heuristic" or (mix == "mixed" and seat % 2 == 0)
        return HeuristicAgent(params, seed) if use_heuristic else RandomAgent(seed)

    return [agent(seat) for seat in range(players)]


def trace_game(mix: str, players: int, seed: int, params, length: str, max_turns: int) -> dict:
    from harbor_sim import play_game

    moves: list[str] = []
    record = play_game(make_agents(mix, players, seed, params), length=length, seed=seed,
                       max_turns=max_turns, on_move=lambda state, move: moves.append(repr(move)))
    return {
        "agents": mix,
        "players": players,
        "length": length,
        "seed": seed,
        "moves": moves,
        "finished": record.finished,
        "scores": [list(astuple(score)) for score in record.scores],
        "final_state_sha256": hashlib.sha256(repr(record.final).encode()).hexdigest(),
    }


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", required=True, help="folder containing the harbor_sim package to trace")
    parser.add_argument("--agents", choices=AGENT_MIXES, default="heuristic",
                        help="mixed puts heuristic agents in even seats and random agents in odd seats")
    parser.add_argument("--params", help="JSON file of HeuristicParams fields (as tournament --params)")
    parser.add_argument("--players", type=int, nargs="+", default=[3, 4, 5])
    parser.add_argument("--seeds", type=parse_seeds, default=parse_seeds("0-9"), help="inclusive range a-b")
    parser.add_argument("--length", default="standard")
    parser.add_argument("--max-turns", type=int, default=400)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    sys.path.insert(0, str(Path(args.root).resolve()))
    from harbor_sim.agents import HeuristicParams

    params = HeuristicParams()
    if args.params:
        params = HeuristicParams(**json.loads(Path(args.params).read_text()))
    games = [trace_game(args.agents, players, seed, params, args.length, args.max_turns)
             for players in args.players for seed in args.seeds]
    Path(args.out).write_text(json.dumps(games, indent=1))
    print(f"{len(games)} games, {sum(len(g['moves']) for g in games)} moves -> {args.out}")


if __name__ == "__main__":
    main()
