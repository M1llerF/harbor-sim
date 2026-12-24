"""The promises on the fast engine (ai/native/talk.hpp) against `Pact` in parley.py, move by move with random deals."""

import ctypes as ct
import os
import random
from collections import Counter

from harbor_sim.agents import HeuristicAgent
from harbor_sim.arena.presets import random_params
from harbor_sim.components import Color
from harbor_sim.containers import Lots
from harbor_sim.engine import apply_events
from harbor_sim.movegen import legal_moves
from harbor_sim.moves import FactoryPurchase
from harbor_sim.parley import BROKEN, EXPIRED, KEPT, LAPSED, Act, Deed, Message, Pact, Term, at_once, possible
from harbor_sim.state import setup_game
from harbor_sim.view import observe

from .builders import game, needs_house_bot, stock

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


@needs_house_bot
def test_a_deal_that_somebody_else_crosses_is_no_broken_promise():
    from harbor_sim.ai import brain, bridge
    from harbor_sim.ai.bot import load_model
    red_for = lambda price: Lots.of({price: {Color.RED: 1}})  # noqa: E731
    state, red = game(4), Term(Deed.BUY, Color.RED, None, 2, 2)
    for seat in range(4):
        state.players[seat].board.factory_district.lots.clear()
    stock(state, state.players[2].board.factory_district.lots.setdefault(2, Counter()), Color.RED)
    sold = state.clone()                                             # somebody else has bought it
    sold.players[2].board.factory_district.lots.clear()
    after, shun = bridge.to_native(sold), Term(Deed.SHUN, seat=3)
    buys = bridge.move_to_native(FactoryPurchase(2, red_for(2), red_for(4)))
    for me, buyer, loser in ((0, 1, 1), (1, 1, 1), (0, 3, None)):     # deals of others, of our own, and the buyer's own
        mind = brain.Brain(me, 4, load_model(4), 1)
        now = bridge.to_native(state)
        mind.begin(now)
        deal = Message(2, Act.OFFER, buyer, red, number=0)
        mind.hear([deal, Message(buyer, Act.ACCEPT, 2, about=0, number=1)], now)
        mind.follow(1, mind.moment(now), 3, buys, after)
        assert [(c.by, c.loser) for c in mind.crossings] == ([(3, loser)] if loser is not None else [])
        assert all(not rival.broken and rival.word == mind._stranger(seat).word for seat, rival in mind.people.items() if loser is not None)
        assert all(mind.feelings[seat] == 0 for seat in range(4) if loser is not None)
        if loser == me:                                              # the seller is free for another deal, and nothing is decided yet
            assert mind.deals[0].quiet and mind._targets() == ({3}, set())
        elif loser is not None:
            known = mind.people[1].answers
            mind.hear([Message(1, Act.OFFER, 0, shun, shun, number=2, turn=1)], after)
            said = mind.people[1].answers
            assert said > known and mind._standing()[1] == 2
            mind.crossings[0].open = True
            mind.follow(2, mind.moment(after), 1, bridge.move_to_native(FactoryPurchase(3, red_for(2), red_for(4))), after)
            assert mind.people[1].answers < said / 2             # buys from them all the same
