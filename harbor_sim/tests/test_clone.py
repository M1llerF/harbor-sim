"""A copy of a state is equal to it and shares nothing with it."""

import copy
import dataclasses
from collections import Counter
from enum import Enum

from harbor_sim.agents import RandomAgent
from harbor_sim.engine import apply
from harbor_sim.movegen import legal_moves
from harbor_sim.state import GameState, setup_game
from harbor_sim.view import observe

ATOMS = (int, str, bool, type(None), Enum)


def is_immutable(value) -> bool:
    if isinstance(value, ATOMS):
        return True
    if isinstance(value, tuple):
        return all(is_immutable(v) for v in value)
    if dataclasses.is_dataclass(value) and type(value).__dataclass_params__.frozen:
        return all(is_immutable(getattr(value, f.name)) for f in dataclasses.fields(value))
    return False


def walk(value, path="state"):
    """Yields (path, value) for every mutable object, and fails on any type it does not know."""
    if is_immutable(value):
        return
    yield path, value
    if isinstance(value, (Counter, dict)):
        for key, item in value.items():
            assert is_immutable(key), f"{path} has a mutable key"
            yield from walk(item, f"{path}[{key!r}]")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from walk(item, f"{path}[{i}]")
    elif dataclasses.is_dataclass(value):
        names = [f.name for f in dataclasses.fields(value)]
        assert list(vars(value)) == names, f"{path} has attributes outside its fields"
        for name in names:
            yield from walk(getattr(value, name), f"{path}.{name}")
    else:
        raise AssertionError(f"{path}: clone() does not know how to copy {type(value).__name__}")


def dump(value):
    """A structural snapshot that keeps dict order and container types."""
    if isinstance(value, (Counter, dict)):
        return type(value).__name__, [(k, dump(v)) for k, v in value.items()]
    if isinstance(value, (list, tuple)):
        return type(value).__name__, [dump(v) for v in value]
    if dataclasses.is_dataclass(value):
        return type(value).__name__, [(f.name, dump(getattr(value, f.name))) for f in dataclasses.fields(value)]
    return type(value).__name__, value


def sampled_states() -> list[GameState]:
    states = []
    for players in (3, 4, 5):
        for seed in range(2):
            state = setup_game(players, seed=seed)
            agents = [RandomAgent(seed * 10 + i) for i in range(players)]
            states.append(copy.deepcopy(state))
            moves = 0
            while not state.game_over and state.turn <= 300:
                actor = state.pending.actor
                apply(state, agents[actor].choose(observe(state, actor), legal_moves(state)))
                moves += 1
                if moves % 9 == 0 or state.delivery is not None and moves % 2 == 0 or state.game_over:
                    states.append(copy.deepcopy(state))
    return states


SAMPLES = sampled_states()


def test_clone_equals_original_and_shares_nothing():
    for state in SAMPLES:
        clone = state.clone()
        assert type(clone) is GameState
        assert dump(clone) == dump(state)
        assert clone == state
        original = {id(obj): path for path, obj in walk(state)}
        shared = [path for path, obj in walk(clone) if id(obj) in original]
        assert shared == []


def test_mutating_a_clone_leaves_the_original_alone():
    state = next(s for s in SAMPLES if s.delivery is not None and s.bank.auctions)
    before = dump(state)
    clone = state.clone()
    for path, obj in walk(clone):
        if isinstance(obj, (Counter, dict)):
            obj.clear()
        elif isinstance(obj, list):
            obj.append(None)
        else:
            for f in dataclasses.fields(obj):
                if isinstance(getattr(obj, f.name), int):
                    setattr(obj, f.name, getattr(obj, f.name) + 100)
    assert dump(state) == before
