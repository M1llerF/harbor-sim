"""The promises on the fast engine (ai/native/talk.hpp) against `Pact` in parley.py, move by move with random deals."""

import ctypes as ct
import os
import random
from collections import Counter

from harbor_sim.agents import HeuristicAgent
from harbor_sim.arena.presets import random_params
from harbor_sim.engine import apply_events
from harbor_sim.movegen import legal_moves
from harbor_sim.parley import BROKEN, EXPIRED, KEPT, LAPSED, Act, Message, Pact, at_once, possible
from harbor_sim.state import setup_game
from harbor_sim.view import observe

from .builders import needs_house_bot

GAMES = int(os.environ.get("PROMISE_GAMES", 5))
FATE = {None: -1, BROKEN: 0, KEPT: 1, LAPSED: 2, EXPIRED: 3}


def draw(brain, rng, players, who):
    """A random promise of `who` as the engine has it: often one colour, sometimes several, for any span of time."""
    deed = rng.randrange(11)
    others = [seat for seat in range(players) if seat != who]
    seats = brain.mask(rng.sample(others, rng.choice((1, 1, 2)))) if deed == brain.SHUN else rng.choice(others)
    span = rng.choice((0, 0, 0, 1, 2, 3, 4)) if deed not in brain.AVOIDS else rng.choice((0, 0, 1, 3, 4))
    return (deed, brain.mask(rng.sample(range(5), rng.choice((1, 1, 2, 5)))), rng.randrange(2), rng.randrange(0, 12 if deed == brain.BID else 7),
            seats, rng.choice((1, 1, 2, 3)) if deed in (brain.SELL, brain.MAKE, brain.BUY) else 1, who, rng.choice((1, 1, 2, 3)) if span in (0, 2) else 1, span)


def deal(brain, rng, players, a, b):
    """(ask, give) with `b` as the one asked: two random halves, or a sale in one of the two orders."""
    ask, give = draw(brain, rng, players, b), draw(brain, rng, players, a)
    if rng.random() < 0.6:
        seller, buyer = rng.sample((a, b), 2)
        colors, price, count = ask[1], rng.randrange(2, 6), rng.choice((1, 1, 2, 3))
        goods = (rng.choice((brain.SELL, brain.SELL, brain.MAKE)), colors, rng.randrange(2), price, 0, count, seller, rng.choice((1, 3)), rng.choice((0, 0, 2, 4)))
        sale = (brain.BUY, colors, 0, price, seller, count, buyer, rng.choice((1, 3)), rng.choice((0, 0, 2, 4)))
        goods, sale = (t if t[8] in (0, 2) else (*t[:7], 1, t[8]) for t in (goods, sale))
        ask, give = (goods, sale) if seller == b else (sale, goods)
    return ask, brain.NONE if rng.random() < 0.15 else give


@needs_house_bot
def test_promises_end_the_same_way_on_both_engines():
    from harbor_sim.ai import brain, bridge
    lib = bridge.load()
    assert lib.house_duty_size() == ct.sizeof(brain.Duty) == brain.ROWS.itemsize
    seen = Counter()
    for game in range(GAMES):
        rng, players = random.Random(game), 3 + game % 3
        state = setup_game(players, seed=game)
        state.journal = []
        agents = [HeuristicAgent(random_params(rng, 0.6), game * 10 + seat) for seat in range(players)]
        live, turns = [], rng.choice((30, 90))
        while not state.game_over and state.turn < turns:
            if rng.random() < 0.6:
                a, b = rng.sample(range(players), 2)
                ask, give = deal(brain, rng, players, a, b)
                offer = Message(a, Act.OFFER, b, brain.from_native(ask), brain.from_native(give))
                assert all(term.sound for term in offer.terms), offer
                assert (brain.to_native(offer.ask, b)[0], brain.to_native(offer.ask, b)[4:]) == (ask[0], (ask[4] if ask[0] in brain.SEATED else 0, *ask[5:]))
                duties, turned = brain.pair(ask, give, state.turn)
                duties = (brain.Duty * 2)(*duties)
                if give[0] >= 0:
                    first, second = (offer.give, offer.ask) if turned else (offer.ask, offer.give)
                    assert (duties[1].after < 0) == at_once(first, second), offer
                now = bridge.to_native(state)
                for term, who in ((offer.ask, b), (offer.give, a)):
                    if term is not None:
                        assert bool(lib.house_possible(ct.byref(now), ct.byref(brain.NTerm(*brain.to_native(term, who), 0)))) == possible(term, who, state)
                lib.house_begin(duties, 2 if give[0] >= 0 else 1, ct.byref(now))
                live.append((Pact(offer, state.turn, state), duties, turned, {}))
            before, turn, actor = lib.house_moment(ct.byref(bridge.to_native(state))), state.turn, state.pending.actor
            journal, state.journal = state.journal, None
            view = observe(state, actor)
            state.journal = journal
            move = agents[actor].choose(view, legal_moves(view.state, agents[actor].pricing))
            events = apply_events(state, move)
            after, native = bridge.to_native(state), bridge.move_to_native(move)
            for pact, duties, turned, fates in live:
                size = 1 if pact.offer.give is None else 2
                fates.update(pact.follow(turn, actor, move, events, state))
                lib.house_follow(duties, size, turn, before, actor, ct.byref(native), ct.byref(after))
                fast = [duty.state for duty in duties][:size][::-1 if turned else 1]
                slow = [FATE[fates.get(side)] for side in ("asked", "given")][:size]
                if pact.over:                                   # the other half of a deal that came to nothing
                    slow = [2 if fate == -1 else fate for fate in slow]
                assert fast == slow, (game, turn, pact.offer, fast, slow, move)
            seen.update(fate for *_, pact_fates in [x for x in live if x[0].over] for fate in pact_fates.values())
            live = [x for x in live if not x[0].over]
    assert set(seen) == {KEPT, BROKEN, EXPIRED, LAPSED}
    print(dict(seen))
