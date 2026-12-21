"""Validation, ablations and behaviour statistics for searched parameters:
`python -m harbor_sim.search.validate --params harbor_sim/runs/best_params.json`.

All games use ordinary tournament seeds, which the search (seeds of 1e12 and up) never plays."""

from __future__ import annotations

import argparse
import json
import multiprocessing
import time
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from ..agents import PARAM_GROUPS, HeuristicParams
from ..engine import apply, final_scores, winners
from ..engine.scoring import island_value
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, FactoryPurchase,
                     HarborPurchase, LoadFromBank, Produce, RaiseBankBid, RepayLoan, Reprice, Sail,
                     StartBankAuction, TakeLoan)
from ..movegen import SimplePricing, legal_moves
from ..state import GameState, Location, setup_game, total
from ..tournament import (DEFAULT_MAX_TURNS, Entrant, GameTask, TournamentResult, build_tasks, heuristic,
                          mean_interval, random_entrant, run_tournament)
from ..view import observe
from .evolve import RUNS_DIR, load_params


def matchups(best: HeuristicParams, players: int) -> dict[str, list[Entrant]]:
    """Seat lineups (the last entrant fills the remaining seats) for the head-to-head checks."""
    b, d = heuristic("best", best), heuristic("default")
    lineups = {f"1 best + {players - 1} default": [b, d],
               f"1 default + {players - 1} best": [d, b],
               f"1 best + {players - 1} random": [b, random_entrant()]}
    if players >= 4:
        lineups[f"2 best + {players - 2} default"] = [b, b, d]
    return lineups


def row(label: str, result: TournamentResult, entrant: str) -> dict:
    stats = result.stats[entrant]
    return {"matchup": label, "entrant": entrant, "players": result.players, "games": len(result.games),
            "seats": stats.seats, "win_rate": asdict(stats.win_rate), "score": asdict(stats.score),
            "margin": asdict(stats.margin), "stall_rate": asdict(result.stall_rate),
            "turns": sum(g.turns for g in result.games) / len(result.games)}


def validate(best: HeuristicParams, players: int, games: int, seed: int, pool) -> list[dict]:
    rows = []
    for offset, (label, lineup) in enumerate(matchups(best, players).items()):
        result = run_tournament(lineup, players=players, games=games, seed=seed + offset, pool=pool)
        focus = "default" if label.startswith("1 default") else "best"
        rows.append(row(label, result, focus))
        print(f"{label:<26} {focus:<8} win {result.stats[focus].win_rate}  margin {result.stats[focus].margin}  "
              f"stall {result.stall_rate.mean:.3f}", flush=True)
    return rows


def ablate(best: HeuristicParams, players: int, games: int, seed: int, pool) -> list[dict]:
    """For each group: the best with that group reset to default, in one seat against copies of
    the best (fair share 1/players); and the default with that group taken from the best,
    against copies of the default."""
    default = HeuristicParams()
    rows = []
    for offset, group in enumerate(PARAM_GROUPS):
        reset = run_tournament([heuristic("ablated", best.with_group(group, default)), heuristic("best", best)],
                               players=players, games=games, seed=seed + 2 * offset, pool=pool)
        grafted = run_tournament([heuristic("grafted", default.with_group(group, best)), heuristic("default")],
                                 players=players, games=games, seed=seed + 2 * offset + 1, pool=pool)
        rows.append({"group": group, "reset_to_default": row(group, reset, "ablated"),
                     "graft_onto_default": row(group, grafted, "grafted")})
        print(f"{group:<11} best-with-{group}-reset vs best: win {reset.stats['ablated'].win_rate}  "
              f"| default-with-best-{group} vs default: win {grafted.stats['grafted'].win_rate}", flush=True)
    return rows


def bid_worth(state: GameState, bidder: int) -> int:
    """What the cargo on offer adds to the bidder's island under its own (real) card."""
    cargo = state.players[state.delivery.deliverer].ship.cargo
    island = state.island[bidder]
    card = state.players[bidder].scoring_card
    return island_value(card, island + cargo) - island_value(card, island)


def note_move(stats: Counter, state: GameState, move) -> None:
    """Adds one move by the acting player to its counters; `state` is the state before the move."""
    anchor = move.anchor if isinstance(move, Sail) else move
    if isinstance(move, BuildFactory):
        stats["factories_built"] += 1
    elif isinstance(move, BuildWarehouse):
        stats["warehouses_built"] += 1
    elif isinstance(move, Produce):
        stats["produce_actions"] += 1
        stats["containers_produced"] += len(move.layout)
        stats["factory_price_sum"] += move.layout.cost()
    elif isinstance(move, FactoryPurchase):
        stats["factory_purchases"] += 1
        stats["factory_containers_bought"] += len(move.bought)
        stats["factory_purchase_spend"] += move.bought.cost()
        stats["harbor_price_sum"] += move.harbor.cost()
        stats["harbor_priced"] += len(move.harbor)
    elif isinstance(move, Reprice):
        stats["reprices"] += 1
    elif isinstance(move, (StartBankAuction, RaiseBankBid)):
        kind = "bank_container_lot_bids" if isinstance(move.bid, CashBid) else "bank_cash_lot_bids"
        stats[kind] += 1
        stats["bank_auctions_started"] += isinstance(move, StartBankAuction)
    elif isinstance(move, TakeLoan):
        stats["loans_taken"] += 1
    elif isinstance(move, RepayLoan):
        stats["loans_repaid"] += 1
    elif isinstance(move, Bid):
        worth = bid_worth(state, state.pending.actor)
        stats["bids"] += 1
        stats["bid_amount_sum"] += move.amount
        stats["bid_worth_sum"] += worth
        stats["bid_loans"] += move.loans
    elif isinstance(move, AcceptBid):
        stats["deliveries_sold"] += 1
        stats["delivery_income"] += 2 * state.delivery.bids[move.winner]
    elif isinstance(move, BuyOut):
        stats["deliveries_bought_out"] += 1
        stats["buy_out_spend"] += max(state.delivery.bids.values(), default=0)
    if isinstance(anchor, HarborPurchase):
        stats["harbor_purchases"] += 1
        stats["harbor_containers_bought"] += len(anchor.bought)
        stats["harbor_purchase_spend"] += anchor.bought.cost()
    elif isinstance(anchor, LoadFromBank):
        stats["bank_loads"] += 1
        stats["bank_containers_loaded"] += len(anchor.containers)
    if isinstance(move, Sail) and move.to is Location.CONTAINER_ISLAND:
        stats["deliveries"] += 1
        stats["delivered_containers"] += total(state.players[state.pending.actor].ship.cargo)


def note_end(stats: list[Counter], state: GameState) -> None:
    scores = final_scores(state)
    won = winners(scores) if state.game_over else []
    for seat, (score, player) in enumerate(zip(scores, state.players)):
        s = stats[seat]
        s.update({"score": score.total, "end_cash": score.cash, "island_points": score.island,
                  "leftover_points": score.leftovers, "end_loans": player.loans,
                  "end_factories": len(player.board.factories), "end_warehouses": player.board.warehouses,
                  "end_bank_holding": total(state.bank.holding[seat]),
                  "end_island_containers": total(state.island[seat])})
        s["wins"] += 1 / len(won) if seat in won else 0.0


def behaviour_task(task: GameTask) -> dict:
    """Plays one game like `play_game` and returns per-seat behaviour counters."""
    agents = [entrant.factory(task.seed * 10 + seat) for seat, entrant in enumerate(task.seats)]
    policies = [getattr(agent, "pricing", SimplePricing()) for agent in agents]
    state = setup_game(len(agents), task.length, task.seed)
    stats = [Counter() for _ in agents]
    triggered = False
    while not state.game_over and state.turn <= task.max_turns:
        actor = state.pending.actor
        move = agents[actor].choose(observe(state, actor), legal_moves(state, policies[actor]))
        note_move(stats[actor], state, move)
        loans_before = [p.loans for p in state.players]
        apply(state, move)
        for seat, before in enumerate(loans_before):
            # Bids, buy-outs and unpaid interest can borrow too, not only TakeLoan.
            stats[seat]["all_loans_taken"] += max(0, state.players[seat].loans - before)
        if state.end_triggered and not triggered:
            triggered = True
            stats[actor]["ended_game"] += 1
    note_end(stats, state)
    for s in stats:
        s["turns"] = state.turn
    return {"seats": [e.name for e in task.seats], "stats": [dict(s) for s in stats],
            "turns": state.turn, "finished": state.game_over}


def summarise_behaviour(games: list[dict]) -> dict[str, dict]:
    """Mean of each counter per seat-game, by entrant, plus a few ratios."""
    by_name: dict[str, list[Counter]] = {}
    for game in games:
        for name, s in zip(game["seats"], game["stats"]):
            by_name.setdefault(name, []).append(Counter(s))
    summary = {}
    for name, seats in by_name.items():
        keys = sorted({k for s in seats for k in s})
        sums = {k: sum(s[k] for s in seats) for k in keys}
        means = {k: sums[k] / len(seats) for k in keys}
        means["seat_games"] = len(seats)
        means["bid_fraction_of_worth"] = sums.get("bid_amount_sum", 0) / max(1, sums.get("bid_worth_sum", 0))
        means["mean_factory_price"] = sums.get("factory_price_sum", 0) / max(1, sums.get("containers_produced", 0))
        means["mean_harbor_price"] = sums.get("harbor_price_sum", 0) / max(1, sums.get("harbor_priced", 0))
        means["used_loan_share"] = sum(s["all_loans_taken"] > 0 for s in seats) / len(seats)
        means["containers_per_delivery"] = sums.get("delivered_containers", 0) / max(1, sums.get("deliveries", 0))
        means["score_ci"] = asdict(mean_interval([s["score"] for s in seats]))
        summary[name] = means
    return summary


def behaviour(lineups: dict[str, list[Entrant]], players: int, games: int, seed: int, pool,
              length: str = "standard", max_turns: int = DEFAULT_MAX_TURNS) -> dict[str, dict]:
    report = {}
    for offset, (label, lineup) in enumerate(lineups.items()):
        tasks = build_tasks(lineup, players, games, seed + offset, length, max_turns)
        report[label] = summarise_behaviour(pool.map(behaviour_task, tasks) if pool else
                                            [behaviour_task(t) for t in tasks])
    return report


def behaviour_lineups(best: HeuristicParams) -> dict[str, list[Entrant]]:
    return {"best self-play": [heuristic("best", best)],
            "default self-play": [heuristic("default")],
            "1 best + rest default": [heuristic("best", best), heuristic("default")]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--params", default=str(RUNS_DIR / "best_params.json"))
    parser.add_argument("--players", nargs="+", type=int, default=[4])
    parser.add_argument("--games", type=int, default=400)
    parser.add_argument("--ablation-games", type=int, default=400)
    parser.add_argument("--behaviour-games", type=int, default=100)
    parser.add_argument("--seed", type=int, default=4000)
    parser.add_argument("--sections", nargs="+", default=["validate", "ablate", "behaviour"])
    parser.add_argument("--json", required=True, help="write the results here")
    args = parser.parse_args()

    best = load_params(args.params)
    out: dict = {"params": asdict(best), "seed": args.seed, "players": {}}
    start = time.perf_counter()
    with multiprocessing.Pool() as pool:
        for players in args.players:
            print(f"== {players} players", flush=True)
            section: dict = {}
            if "validate" in args.sections:
                section["validation"] = validate(best, players, args.games, args.seed + 100 * players, pool)
            if "ablate" in args.sections:
                section["ablations"] = ablate(best, players, args.ablation_games, args.seed + 100 * players + 50, pool)
            if "behaviour" in args.sections:
                section["behaviour"] = behaviour(behaviour_lineups(best), players, args.behaviour_games,
                                                 args.seed + 100 * players + 90, pool)
            out["players"][players] = section
    out["seconds"] = round(time.perf_counter() - start, 1)
    Path(args.json).write_text(json.dumps(out, indent=1))
    print(f"done in {out['seconds'] / 60:.1f} min", flush=True)


if __name__ == "__main__":
    main()
