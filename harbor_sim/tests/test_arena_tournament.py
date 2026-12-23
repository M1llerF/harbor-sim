"""The arena's tournament plan: fair seats and the same rivals for every bot."""

from __future__ import annotations

import random

from harbor_sim.arena.tournament import Entrant, plan


def _entrant(name, lineage=None, kind="pool"):
    return Entrant(name, ".", {}, lineage, kind)


def test_plan_pairs_field_blocks_and_never_seats_a_lineage_twice():
    current = [_entrant("A2", "A", "competitor"), _entrant("B2", "B", "competitor")]
    history = [_entrant("A1", "A", "history"), _entrant("B1", "B", "history")]
    pool = [_entrant(f"p{i}") for i in range(8)]
    games = plan(current, history, pool, field_blocks={3: 2, 4: 2, 5: 1}, h2h_blocks={4: 2},
                 history_blocks={4: 1}, rng=random.Random(0))
    for game in games:
        lineages = [e.lineage for e in game.seats if e.lineage]
        assert len(lineages) == len(set(lineages))
        assert len(game.seats) == len(set(e.name for e in game.seats))
    field_games = [g for g in games if g.format == "field"]
    assert len(field_games) == 4 * (2 * 3 + 2 * 4 + 5)
    by_seed = {}
    for g in field_games:
        by_seed.setdefault((g.seed, g.rotation), set()).add(tuple(e.name for e in g.seats if e.kind == "pool"))
    assert all(len(opponents) == 1 for opponents in by_seed.values())  # every focus bot met the same field
    assert len({g.seed for g in games}) == 5 + 2 + 2  # field, head-to-head, history (one per current bot)
