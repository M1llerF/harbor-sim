"""Baseline opponents: existing agents and style presets of HeuristicAgent.

Each style moves a few parameters away from the evolved 4-player best toward one way of playing.
`behaviour` tests in the competition check that each preset really plays its style. The withheld
opponents of the final tournament are random presets drawn by `withheld_params` with a secret seed."""

from __future__ import annotations

import random
from dataclasses import replace

from ..agents import HeuristicParams
from ..agents.heuristic import BOUNDS

EVOLVED_4P = HeuristicParams(
    factory_price=1.9934, harbor_price=4.0201, bid_fraction=0.5361, runoff_fraction=0.8244,
    bid_loan_margin=11.8375, factory_value=11.5832, warehouse_value=4.1337, loan_cost=5.9134,
    cash_reserve=1.0490, reserve_bonus=0.1976, bank_win_chance=0.8395, bank_container_value=4.1707,
    expected_bid_fraction=0.7553, ship_discount=0.8872, delivery_cost=1.6763, dock_cost=1.6864,
    factory_stock_share=0.2793, harbor_stock_share=1.1087, endgame_horizon=0.1543, opponent_weight=0.0732,
    progress_value=3.3501, stall_urgency=13.2894, lead_weight=1.2602)
EVOLVED_3P = HeuristicParams(
    factory_price=1.716, harbor_price=3.818, bid_fraction=0.477, runoff_fraction=0.602, bid_loan_margin=10.685,
    factory_value=14.853, warehouse_value=5.077, loan_cost=5.354, cash_reserve=3.459, reserve_bonus=0.132,
    bank_win_chance=0.763, bank_container_value=4.148, expected_bid_fraction=0.729, ship_discount=0.913,
    delivery_cost=1.835, dock_cost=1.773, factory_stock_share=0.547, harbor_stock_share=1.06,
    endgame_horizon=0.347, opponent_weight=0.35, progress_value=27.691, stall_urgency=12.645, lead_weight=1.923)
EVOLVED_5P = HeuristicParams(
    factory_price=2.071, harbor_price=4.231, bid_fraction=0.622, runoff_fraction=0.739, bid_loan_margin=6.35,
    factory_value=20.229, warehouse_value=3.6, loan_cost=5.952, cash_reserve=2.81, reserve_bonus=0.534,
    bank_win_chance=0.728, bank_container_value=3.939, expected_bid_fraction=0.908, ship_discount=0.946,
    delivery_cost=3.424, dock_cost=1.852, factory_stock_share=0.436, harbor_stock_share=0.833,
    endgame_horizon=0.342, opponent_weight=0.089, progress_value=16.225, stall_urgency=5.533, lead_weight=1.424)

STYLES: dict[str, HeuristicParams] = {
    "default": HeuristicParams(),
    "evolved4p": EVOLVED_4P,
    "evolved3p": EVOLVED_3P,
    "evolved5p": EVOLVED_5P,
    # Builds and produces: factories are prized, stock in the factory district too.
    "industrial": replace(EVOLVED_4P, factory_value=45.0, factory_stock_share=0.9, warehouse_value=2.0,
                          stall_urgency=25.0),
    # Buys from factories and sells from a big harbor.
    "wholesale": replace(EVOLVED_4P, warehouse_value=25.0, harbor_stock_share=1.2, factory_value=4.0,
                         harbor_price=5.0),
    # Lives on deliveries: cargo is worth nearly full value, idle ships are costly.
    "shipping": replace(EVOLVED_4P, ship_discount=1.0, delivery_cost=0.0, dock_cost=4.0,
                        expected_bid_fraction=0.5, harbor_stock_share=0.6),
    # Off-Shore Bank: values held containers and expects to win auctions.
    "bank": replace(EVOLVED_4P, bank_container_value=8.0, bank_win_chance=1.0, cash_reserve=4.0),
    # Undercuts: lowest prices on both sides.
    "cutprice": replace(EVOLVED_4P, factory_price=1.0, harbor_price=2.6),
    # Keeps cash, avoids loans, bids low.
    "conservative": replace(EVOLVED_4P, loan_cost=20.0, cash_reserve=10.0, reserve_bonus=1.5, bid_fraction=0.35,
                            runoff_fraction=0.45, bid_loan_margin=20.0),
    # Bids high and borrows to win cargo, races the game end when ahead.
    "opportunist": replace(EVOLVED_4P, bid_fraction=0.9, runoff_fraction=1.0, bid_loan_margin=0.0, loan_cost=1.0,
                           lead_weight=3.0, progress_value=30.0),
}

POOL = tuple(STYLES) + ("unpredictable", "random")


def random_params(rng: random.Random, spread: float = 1.0, centre: HeuristicParams = EVOLVED_4P) -> HeuristicParams:
    """Parameters drawn around `centre`: each moves up to `spread` of its bound range, then is clipped."""
    values = {}
    for name, (low, high) in BOUNDS.items():
        middle = getattr(centre, name)
        values[name] = min(high, max(low, middle + rng.uniform(-spread, spread) * (high - low) / 2))
    return HeuristicParams(**values)


def withheld_params(secret_seed: int) -> HeuristicParams:
    return random_params(random.Random(secret_seed), spread=0.6)
