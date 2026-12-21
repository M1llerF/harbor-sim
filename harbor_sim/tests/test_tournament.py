import math
from collections import Counter

import pytest

from harbor_sim.tournament import (Entrant, GameResult, TournamentResult, build_tasks, heuristic,
                                   mean_interval, proportion_interval, random_entrant,
                                   run_tournament)


def result(index, seats, scores, winners, finished=True):
    return GameResult(index, index, tuple(seats), tuple(scores), tuple(winners), finished, 10, 20, 0.1)


def test_proportion_interval_matches_wilson():
    estimate = proportion_interval(8, 10)
    assert estimate.mean == 0.8
    assert estimate.low == pytest.approx(0.4902, abs=1e-4)
    assert estimate.high == pytest.approx(0.9433, abs=1e-4)
    assert proportion_interval(0, 50).low == 0.0
    assert proportion_interval(50, 50).high == pytest.approx(1.0)


def test_mean_interval():
    estimate = mean_interval([1.0, 2.0, 3.0, 4.0])
    spread = 1.959964 * math.sqrt(5 / 3) / 2
    assert estimate.mean == 2.5
    assert estimate.low == pytest.approx(2.5 - spread)
    assert estimate.high == pytest.approx(2.5 + spread)


def test_stats_share_tied_wins_and_count_stalls_as_no_win():
    games = [
        result(0, ["a", "b", "b"], [30, 20, 10], [0]),
        result(1, ["b", "a", "b"], [25, 25, 5], [0, 1]),
        result(2, ["b", "b", "a"], [40, 10, 50], [], finished=False),
    ]
    stats = TournamentResult(3, games).stats
    a, b = stats["a"], stats["b"]
    assert a.seats == 3 and b.seats == 6
    assert a.win_rate.mean == pytest.approx(1.5 / 3)
    assert b.win_rate.mean == pytest.approx(0.5 / 6)
    assert a.score.mean == pytest.approx(35)
    assert a.margin.mean == pytest.approx((10 + 0 + 10) / 3)
    assert TournamentResult(3, games).stall_rate.mean == pytest.approx(1 / 3)


def test_seats_rotate_so_each_entrant_plays_each_seat_equally():
    lineup = [Entrant("x", None), Entrant("y", None)]
    tasks = build_tasks(lineup, players=4, games=8, seed=0, length="standard", max_turns=10)
    seats = Counter((seat, entrant.name) for task in tasks for seat, entrant in enumerate(task.seats))
    assert all(seats[(seat, "x")] == 2 for seat in range(4))
    assert len({task.seed for task in tasks}) == 8


def test_results_do_not_depend_on_the_number_of_processes():
    lineup = [heuristic(), random_entrant()]
    kwargs = dict(players=3, games=4, seed=1, max_turns=40)
    inline = run_tournament(lineup, processes=1, **kwargs)
    parallel = run_tournament(lineup, processes=2, **kwargs)
    strip = lambda games: [(g.seats, g.scores, g.winners, g.finished, g.moves) for g in games]  # noqa: E731
    assert strip(inline.games) == strip(parallel.games)
    assert inline.stats["heuristic"].seats == 4
