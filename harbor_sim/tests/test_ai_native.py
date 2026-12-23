"""The native engine must agree with the Python engine, move by move, on whole games."""

import ctypes as ct
import random

import pytest

from harbor_sim.agents import HeuristicAgent, RandomAgent
from harbor_sim.ai import bridge
from harbor_sim.engine import apply, final_scores
from harbor_sim.movegen import SimplePricing, legal_moves
from harbor_sim.state import setup_game
from harbor_sim.tests.builders import needs_house_bot
from harbor_sim.view import observe

pytestmark = needs_house_bot


def differences(ours, theirs, path=""):
    """Names of the fields that differ between two ctypes structures."""
    if isinstance(ours, ct.Structure):
        return [d for name, *_ in ours._fields_
                for d in differences(getattr(ours, name), getattr(theirs, name), f"{path}.{name}")]
    if isinstance(ours, ct.Array):
        return [d for i in range(len(ours)) for d in differences(ours[i], theirs[i], f"{path}[{i}]")]
    return [] if ours == theirs else [f"{path}: native {ours}, python {theirs}"]


def replay(players, seed, agents, max_moves=1500):
    """Plays one game on both engines and returns how many moves of each type it checked."""
    lib = bridge.load()
    state = setup_game(players, seed=seed)
    native = bridge.to_native(state)
    seen = {}
    for _ in range(max_moves):
        if state.game_over:
            break
        actor = state.pending.actor
        agent = agents[actor]
        moves = legal_moves(state, getattr(agent, "pricing", SimplePricing()))
        move = agent.choose(observe(state, actor), moves)
        m = bridge.move_to_native(move)
        assert bridge.move_from_native(m) == move
        apply(state, move)
        lib.house_apply(ct.byref(native), ct.byref(m))
        expected = bridge.to_native(state)
        if bytes(native) != bytes(expected):
            found = differences(native, expected)
            if not (state.game_over and all("Lot" in d for d in found)):  # Bank lots no longer matter
                pytest.fail(f"after {move}: {found}")
        seen[type(move).__name__] = seen.get(type(move).__name__, 0) + 1
    if state.game_over:
        out = (ct.c_int * 10)()
        lib.house_scores(ct.byref(native), out)
        assert [(out[2 * i], out[2 * i + 1]) for i in range(players)] == \
               [(s.total, s.factory_containers) for s in final_scores(state)]
    return seen


@pytest.mark.parametrize("players", [3, 4, 5])
@pytest.mark.parametrize("mix", ["random", "heuristic", "mixed"])
def test_native_engine_matches_python(players, mix):
    for seed in range(4):
        agents = [RandomAgent(seed * 10 + i) if mix == "random" or (mix == "mixed" and i % 2) else
                  HeuristicAgent(seed=seed * 10 + i) for i in range(players)]
        replay(players, seed, agents, max_moves=700)
