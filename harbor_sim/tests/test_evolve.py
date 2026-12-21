import json

import numpy as np
import pytest

from harbor_sim.agents import HeuristicParams
from harbor_sim.search.evolve import (CMAES, SearchConfig, build_eval_tasks, draw_opponents, from_unit,
                                      load_checkpoint, load_params, new_search, run_search, save_params,
                                      to_unit)
from harbor_sim.tournament import heuristic

TINY = SearchConfig(players=3, popsize=4, games_per_eval=2, playoff_games=2, max_turns=3,
                    hall_of_fame_every=1)


def test_unit_round_trip_and_bounds_are_respected():
    default = HeuristicParams()
    assert np.allclose(to_unit(default), np.clip(to_unit(default), 0, 1))
    assert np.allclose(from_unit(to_unit(default)).to_vector(), default.to_vector())
    low, high = HeuristicParams.bounds()
    for unit in (np.full(len(low), -3.0), np.full(len(low), 4.0), np.random.default_rng(0).normal(0.5, 2, len(low))):
        vector = from_unit(unit).to_vector()
        assert np.all(vector >= low) and np.all(vector <= high)


def test_cma_samples_stay_in_the_unit_cube_and_climb_a_simple_hill():
    target = np.linspace(0.1, 0.9, 5)
    cma = CMAES(np.full(5, 0.5), 0.3, 10)
    rng = np.random.default_rng(1)
    for _ in range(80):
        samples = cma.ask(rng)
        assert samples.min() >= 0 and samples.max() <= 1
        cma.tell(samples, [-np.sum((x - target) ** 2) for x in samples])
    assert np.allclose(cma.mean, target, atol=0.05)


def test_candidates_share_seeds_and_opponents():
    rng = np.random.default_rng(0)
    population = [heuristic(f"pop{i}") for i in range(3)]
    opponents = draw_opponents(rng, 4, 3, [], population)
    tasks = build_eval_tasks([HeuristicParams(), from_unit(np.full(23, 0.5))], opponents,
                             SearchConfig(players=4), generation=7)
    first, second = tasks[:4], tasks[4:]
    for a, b in zip(first, second):
        assert a.seed == b.seed
        assert [e.name for e in a.seats] == [e.name for e in b.seats]
    assert [t.seats[t.index % 4].name for t in first] == ["candidate"] * 4


def test_one_generation_smoke_run_writes_checkpoint_and_best_params(tmp_path):
    search = run_search(new_search(TINY), tmp_path, hours=1, max_generations=1, verbose=False)
    assert search.generation == 1 and search.finished
    saved = json.loads((tmp_path / "checkpoint.json").read_text())
    assert saved["generation"] == 1 and len(saved["history"]) == 1 and len(saved["hall_of_fame"]) == 1
    best = load_params(tmp_path / "best_params.json")
    assert best.to_vector().shape == (23,)


def test_resume_continues_exactly_where_the_run_stopped(tmp_path):
    straight = run_search(new_search(TINY), tmp_path / "a", hours=1, max_generations=2, verbose=False)
    run_search(new_search(TINY), tmp_path / "b", hours=1, max_generations=1, verbose=False)
    resumed = run_search(load_checkpoint(tmp_path / "b"), tmp_path / "b", hours=1, max_generations=2, verbose=False)
    assert resumed.generation == 2
    assert np.allclose(resumed.cma.mean, straight.cma.mean)
    assert np.allclose(resumed.cma.cov, straight.cma.cov)
    assert resumed.cma.sigma == pytest.approx(straight.cma.sigma)
    assert [h["best_fitness"] for h in resumed.history] == [h["best_fitness"] for h in straight.history]
    assert resumed.hall_of_fame == straight.hall_of_fame


def test_params_file_matches_the_tournament_format(tmp_path):
    params = from_unit(np.full(23, 0.25))
    save_params(tmp_path / "p.json", params)
    assert HeuristicParams(**json.loads((tmp_path / "p.json").read_text())) == params


def test_behaviour_counters_cover_a_short_game():
    from harbor_sim.search.validate import behaviour, behaviour_lineups

    report = behaviour(behaviour_lineups(HeuristicParams()), players=3, games=1, seed=0, pool=None, max_turns=6)
    stats = report["1 best + rest default"]["best"]
    assert stats["seat_games"] == 1
    assert stats["produce_actions"] >= 1 and "score" in stats


def test_a_generation_slowed_by_machine_sleep_counts_as_a_typical_one():
    from harbor_sim.search.evolve import counted_seconds

    history = [{"seconds": s} for s in (100, 90, 110)]
    assert counted_seconds(120, history) == 120
    assert counted_seconds(40_000, history) == 500
    assert counted_seconds(40_000, history[:2]) == 40_000
