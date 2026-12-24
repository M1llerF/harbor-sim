"""Scripted table partners: one character on top of a normal bot.

options: "character": cooperative, dishonest, opportunist, refuser or silent
         "brain": house (default) or heuristic, "style": a name in presets.STYLES for the heuristic brain,
         anything else goes to the house bot (seconds, sims, time_share ...).

The brain plays the game. The character decides what is said and whether a promised move replaces the brain's move:
- cooperative takes fair offers, makes a counter offer on a bad price, keeps its word, and turns away proven liars
- dishonest takes everything, makes generous offers, keeps only what it wanted to do anyway, lies about its card
- opportunist takes what it can do, and keeps its word when that is about as good as its own plan
- refuser hears everything and declines
- silent has no `talk` at all, so it is the plain brain
An offer that leaves something open gets the usual answer of interact/suggest.py, from all but the refuser."""

import random
from collections import Counter
from dataclasses import replace

from harbor_sim import components as C
from harbor_sim.agents import HeuristicAgent
from harbor_sim.agents.heuristic import counts, marginal_points, remaining
from harbor_sim.ai.bot import HouseBot
from harbor_sim.arena.presets import STYLES
from harbor_sim.arena.sdk import AgentBot, Follower, legal, sample_world
from harbor_sim.containers import Lots
from harbor_sim.decisions import ChooseAction, ChooseBid
from harbor_sim.engine import IllegalMove, step
from harbor_sim.interact.suggest import counter
from harbor_sim.moves import Bid, FactoryPurchase, HarborPurchase, Produce, Reprice, Sail
from harbor_sim.parley import COUNTERS, Act, Deed, Message, Term, did, settled
from harbor_sim.state import Location, Side, total

OFFER_CHANCE, CLAIM_CHANCE = 0.5, 0.15
CLOSE = 1.0                                     # dollars an opportunist gives up to keep its word
TRADE = {Deed.SELL, Deed.MAKE, Deed.BUY}
FAIR_PRICE = {Side.FACTORY: 2, Side.HARBOR: 3}  # what a cooperative one wants at least when it sells
FAIR_COST = 4                                   # and pays at most


class Partner:
    def __init__(self, brain, character, seed):
        self.brain, self.character = brain, character
        self.rng = random.Random(seed)
        self.judge = HeuristicAgent(STYLES["evolved4p"], seed)
        self.follower = Follower()

    # What it does

    def choose(self, obs):
        self.follower.update(obs)
        move = self.brain.choose(obs)
        if self.character in ("cooperative", "opportunist"):
            for term in self._duties(obs.seat):
                move = self._keep(self._one(term, obs), obs, move)
        if self.character == "cooperative" and isinstance(move, FactoryPurchase) and self._saves_room(obs.seat):
            room = obs.view.me.board.harbor_space
            if len(move.bought) >= room:
                move = self._best(obs, legal(obs, self.judge.pricing), lambda m, _: not isinstance(m, FactoryPurchase)
                                  or len(m.bought) < room)[0]
        return move

    def _saves_room(self, me):
        """Whether it promised to buy from a factory once the other has the goods out."""
        return any(p.offer.speaker == me and p.asked is None and p.offer.give and p.offer.give.deed is Deed.BUY
                   and p.offer.ask.side is Side.FACTORY for p in self.follower.pacts)

    def _one(self, term, obs):
        """Of several colours the first that it can do now."""
        ways = [replace(term, color=color) for color in term.colors] if len(term.colors) > 1 else [term]
        return next((way for way in ways if self._able(way, obs)), ways[0])

    def _duties(self, me):
        """The promises that are due now. In a sale both sides may go ahead."""
        for pact in self.follower.pacts:
            ask, give = pact.offer.ask, pact.offer.give
            if pact.over:
                continue
            if pact.offer.to == me and pact.asked is None:
                yield ask
            elif pact.offer.speaker == me and give and pact.given is None and (pact.asked or {ask.deed, give.deed} <= TRADE):
                yield give

    def _keep(self, term, obs, move):
        """The brain's move, or a promised one in its place."""
        state, me = obs.view.state, obs.seat
        if isinstance(obs.view.pending, ChooseBid):
            if term.deed is not Deed.BID or state.delivery.deliverer != term.seat or move.amount >= term.price:
                return move
            keen = self.character == "cooperative" or term.price <= self._worth(obs)
            return Bid(term.price) if keen and term.price <= obs.view.me.cash else move
        if not isinstance(obs.view.pending, ChooseAction) or term.deed is Deed.BID:
            return move
        avoid = term.deed in (Deed.PASS, Deed.SHUN)

        def fits(candidate, then):
            approach = candidate == Sail(Location.OCEAN) and not avoid
            return approach or did(term, obs.seat, obs.seat, candidate, (), then) is not avoid
        planned = self._best(obs, [move], lambda *_: True)
        if did(term, obs.seat, obs.seat, move, (), planned[2]) is not avoid:
            return move
        best, value, _ = self._best(obs, self._ways(term, obs, move, avoid), fits)
        return move if best is None or self.character == "opportunist" and value < planned[1] - CLOSE else best

    def _best(self, obs, moves, fits):
        """The best of these moves that fits, in the eyes of the heuristic, with its value and the state after it."""
        world = sample_world(obs, self.rng)
        self._look(obs)
        best = None, float("-inf"), None
        for move in moves:
            try:
                after = step(world, move)
            except IllegalMove:
                continue
            if fits(move, after) and (value := self.judge.value(after)) > best[1]:
                best = move, value, after
        return best

    def _ways(self, term, obs, move, avoid):
        moves = legal(obs, self.judge.pricing)
        if avoid:
            return moves
        state, me = obs.view.state, obs.view.me
        if term.deed is Deed.SELL:
            kinds = (Produce, Reprice, FactoryPurchase)
            here = me.board.district(term.side).layout()
            return [_cheaper(m, term) for m in [move, Reprice(term.side, here), *moves] if isinstance(m, kinds)]
        away = me.ship.location is not Location.OCEAN and state.turn_state.actions_used == 0
        if term.deed is Deed.BUY:
            ways = [FactoryPurchase(term.seat, wanted, _with(me.board.harbor_district.layout(), term.color, term.count))
                    for wanted in _cheapest(state.players[term.seat].board.factory_district, term)]
            for wanted in _cheapest(state.players[term.seat].board.harbor_district, term):
                ways += [HarborPurchase(wanted), Sail(Location.HARBOR, term.seat, HarborPurchase(wanted))]
                ways += [Sail(Location.OCEAN)] if away and me.ship.harbor_owner != term.seat else []
            return ways
        if term.deed is Deed.SHIP and away and me.ship.cargo[term.color]:
            return [Sail(Location.OCEAN)]
        return moves

    def _look(self, obs):
        """Gives the heuristic our seat's eyes, as its own `choose` would."""
        judge, state = self.judge, obs.view.state
        judge.seat, judge.card, judge.rival_cards = obs.seat, obs.view.scoring_card, tuple(obs.view.unseen_cards())
        judge.root_left, judge.root_lead = remaining(state), judge.lead(state)

    def _worth(self, obs):
        """What the cargo up for bids, or on the ship of the one asking, is worth to us."""
        state = obs.view.state
        owner = state.delivery.deliverer if state.delivery else state.current
        return marginal_points((obs.view.scoring_card,), counts(state.island[obs.seat]), counts(state.players[owner].ship.cargo))

    # What it says

    def talk(self, obs):
        self.follower.update(obs)
        if isinstance(self.brain, HouseBot):
            self.brain.replay.update(obs)  # the history comes only once
        self._look(obs)
        said = [self._answer(offer, obs) for offer in obs.talk if offer.act is Act.OFFER and offer.to == obs.seat]
        if self.character != "refuser" and obs.view.pending == ChooseAction(obs.seat):
            if self.rng.random() < OFFER_CHANCE:
                said += self._propose(obs)
            if self.rng.random() < CLAIM_CHANCE:
                said += self._remark(obs)
        return said

    def _answer(self, offer, obs):
        def reply(act, **terms):
            return Message(obs.seat, act, offer.speaker, about=offer.number, pick=pick if act is Act.ACCEPT else None, **terms)
        leader = self._leader(obs)
        pick = leader if leader in offer.choices else next(iter(offer.choices), None)
        offer = settled(offer, pick)
        if offer.is_open and self.character != "refuser":
            named = counter(offer, obs.view.state)
            return reply(Act.DECLINE) if named is None else named
        if self.character == "dishonest":
            return reply(Act.ACCEPT)
        if self.character == "refuser" or not self._able(self._one(offer.ask, obs), obs):
            return reply(Act.DECLINE)
        if self.character == "opportunist":
            return reply(Act.ACCEPT)
        better = self._fair(offer, obs)
        if better is None or self.follower.trust(offer.speaker) < 0:
            return reply(Act.DECLINE)
        if better == offer.ask:
            return reply(Act.ACCEPT)
        if offer.give is None or self._depth(offer) >= COUNTERS:
            return reply(Act.DECLINE)
        give = offer.give
        if give.price is not None and better.price is not None and {give.deed, better.deed} == {Deed.SELL, Deed.BUY}:
            give = replace(give, price=better.price)
        return reply(Act.OFFER, ask=give, give=better)

    def _depth(self, offer):
        return 0 if offer.about is None else 1 + self._depth(self.follower.offers[offer.about])

    def _able(self, term, obs):
        state, me = obs.view.state, obs.view.me
        makes = term.color in me.board.factories and state.supply.containers[term.color] > 0
        if term.deed is Deed.SELL:
            return me.board.district(term.side).contents()[term.color] >= term.count or makes and term.side is Side.FACTORY
        if term.deed is Deed.MAKE:
            cost = me.board.next_factory_cost
            return makes or cost is not None and me.cash >= cost + 3 and state.supply.factories[term.color] > 0
        if term.deed is Deed.RUSH:
            return makes
        if term.deed is Deed.SHIP:
            return me.ship.cargo[term.color] > 0
        if term.deed is Deed.SHUN:
            return obs.seat not in term.seats
        return term.price is None or me.cash >= term.price * term.count and term.seat != obs.seat

    def _fair(self, offer, obs):
        """The term as it stands if it is fair, one with a better price if that is the trouble, or None."""
        term = offer.ask
        if term.deed is Deed.SELL:
            return replace(term, price=max(term.price, FAIR_PRICE[term.side]))
        if term.deed is Deed.BUY:
            return replace(term, price=min(term.price, FAIR_COST))
        if term.deed is Deed.BID:
            most = int(0.7 * self._worth(obs))
            return replace(term, price=min(term.price, most)) if most > 1 else None
        if term.deed is Deed.SHUN and self._leader(obs) not in term.seats:
            return None
        return term if term.deed in (Deed.MAKE, Deed.SHIP) or offer.give is not None else None

    def _leader(self, obs):
        return max(range(len(obs.view.state.players)), key=lambda seat: self.judge.rough_score(obs.view.state, seat))

    def _propose(self, obs):
        """One offer that could suit both: buying what the other has or makes, a bid on our cargo, or leaving the leader out."""
        state, me = obs.view.state, obs.view.me
        leader, ideas = self._leader(obs), []
        for other in state.opponents(obs.seat):
            board = state.players[other].board
            for color in board.factories:
                if color not in me.board.factories and me.cash >= 4 and me.board.harbor_space > 0:
                    ideas.append((other, Term(Deed.SELL, color, Side.FACTORY, 2), Term(Deed.BUY, color, price=2, seat=other)))
            for color in board.harbor_district.contents():
                if me.ship.space and me.cash >= 6:
                    ideas.append((other, Term(Deed.SELL, color, Side.HARBOR, 3), Term(Deed.BUY, color, price=3, seat=other)))
            if total(me.ship.cargo) >= 2:
                sweet = Term(Deed.SELL, me.board.factories[0], Side.FACTORY, 2)
                ideas += [(other, Term(Deed.BID, price=2 * total(me.ship.cargo), seat=obs.seat), sweet)] * 3
            if leader not in (other, obs.seat):
                ideas.append((other, Term(Deed.SHUN, seat=leader), Term(Deed.SHUN, seat=leader)))
        if self.character == "cooperative":
            ideas = [idea for idea in ideas if self.follower.trust(idea[0]) >= 0]
        if not ideas:
            return []
        other, ask, give = self.rng.choice(ideas)
        return [Message(obs.seat, Act.OFFER, other, ask=ask, give=give)]

    def _remark(self, obs):
        card, leader = obs.view.scoring_card, self._leader(obs)
        if self.character == "dishonest":
            return [Message(obs.seat, Act.CLAIM, give=Term(Deed.LOVES, card[-1]))]  # worth the least
        if self.character == "opportunist":
            return [Message(obs.seat, Act.CLAIM, give=Term(Deed.HATES, card[0]))]   # worth a lot
        return [Message(obs.seat, Act.CLAIM, give=Term(Deed.LEADS, seat=leader))] if leader != obs.seat else []


def _cheaper(move, term):
    """The same move with enough of the colour at the promised price."""
    name = "layout" if hasattr(move, "layout") else "harbor"
    layout = Counter({(price, color): n for price, color, n in getattr(move, name).items})
    if isinstance(move, FactoryPurchase) and term.side is Side.FACTORY or isinstance(move, Reprice) and move.side is not term.side \
            or isinstance(move, Produce) and term.side is Side.HARBOR:
        return move
    prices = C.FACTORY_LOT_PRICES if term.side is Side.FACTORY else C.HARBOR_LOT_PRICES
    target = max((price for price in prices if price <= term.price), default=prices[0])
    short = term.count - sum(n for (price, color), n in layout.items() if color is term.color and price <= term.price)
    for price in sorted(prices, reverse=True):
        shift = min(max(0, short), layout[price, term.color]) if price > target else 0
        layout[price, term.color] -= shift
        layout[target, term.color] += shift
        short -= shift
    return replace(move, **{name: Lots(tuple(sorted((p, c, n) for (p, c), n in layout.items() if n)))})


def _with(layout, color, count, price=4):
    lots = Counter({(p, c): n for p, c, n in layout.items})
    lots[price, color] += count
    return Lots(tuple(sorted((p, c, n) for (p, c), n in lots.items())))


def _cheapest(district, term):
    """The promised containers from this district, if it has them at the promised price."""
    found, need = [], term.count
    for price in sorted(district.lots):
        take = min(need, district.lots[price][term.color]) if price <= term.price else 0
        need -= take
        found += [(price, term.color, take)] if take else []
    return [Lots(tuple(found))] if not need else []


def make_bot(seed, info):
    options = dict(info.options or {})
    character, kind = options.pop("character", "cooperative"), options.pop("brain", "house")
    style = options.pop("style", "evolved4p")
    brain = HouseBot(seed, replace(info, options=options)) if kind == "house" else AgentBot(HeuristicAgent(STYLES[style], seed))
    return brain if character == "silent" else Partner(brain, character, seed)
