"""Fair seats, and the same results on any number of processes."""

from collections import Counter

from harbor_sim.tournament import Entrant, build_tasks, heuristic, random_entrant, run_tournament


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
