"""A short parameter search writes its files and resumes exactly."""

import json

import numpy as np
import pytest

from harbor_sim.search.evolve import SearchConfig, load_checkpoint, load_params, new_search, run_search

TINY = SearchConfig(players=3, popsize=4, games_per_eval=2, playoff_games=2, max_turns=3,
                    hall_of_fame_every=1)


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
