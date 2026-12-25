"""Table talk for the simple bots: a few lines of judgement round a bot that has none.

`SmallTalker` answers offers, now and then makes one (from the same list as the menu, suggest.py) and names a sum
before it bids. It weighs an offer in dollars, roughly, from the open position and its own card. How often it means
what it says is its character's: a promise made in good faith is kept if there is a way, one made in bad faith is
forgotten at once. Apart from that the bot plays as it always did."""

from __future__ import annotations

import random
from dataclasses import dataclass, field, replace
from typing import Mapping, Optional

from .. import components as C
from ..agents.heuristic import HeuristicAgent, counts, marginal_points
from ..containers import Lots
from ..decisions import ChooseAction, ChooseBid
from ..engine import IllegalMove, step
from ..feelings import Feelings
from ..moves import (Bid, BuildFactory, FactoryPurchase, HarborPurchase, Move, Produce, Reprice, Sail)
from ..parley import OPEN, REFRAINS, SHOWN, Act, Deed, Message, Pact, Span, Term, breaks, did, filled, patience, settled
from ..state import GameState, Location, LotKind, Side, total
from ..view import determinize
from .suggest import USUAL, Spot, agreed, counter, ideas, idle, in_stock, shorter, standing

OPENS = 0.6           # how often a chatty character opens a talk at the start of a turn
AGAIN = 12             # turns before the same thing is asked of the same player again
WORTH_ASKING = 0.7     # dollars from which an offer is worth making
LOYAL = 0.3            # how much likelier a promise to a friend is meant
FRIENDS_FIRST = 1.0    # dollars by which a friend is asked before others
TIRED = 1.0            # dollars by which it wants something less for each of its last wishes of that kind, and as much for the colour
REMARK = 0.04          # chance of a remark about a colour or a leader instead
WORD = 2               # own turns in which a promise is tried
MOVES = {Deed.MAKE: (Produce, BuildFactory), Deed.RUSH: (Produce,), Deed.BUY: (FactoryPurchase, HarborPurchase, Sail),
         Deed.SHIP: (Sail,), Deed.VISIT: (Sail,)}
LONGER = 0.4          # how much each further turn adds to what it costs or brings that somebody does not do something
LASTS = {Span.THIS: 0.6, Span.DELIVERY: 1.4, Span.END: 2.5}     # the same for the other kinds of time
PATIENT = (Span.READY, Span.END)      # there is time until it can be done
LATER = 0.8            # dollars that a promise costs which cannot be kept yet
UNNAMED = 0.8          # dollars that somebody will want who may name what they want
FAVOR = 1.5            # dollars from which naming a higher wish only spoils the deal
FOR_ALL = {Deed.YIELD, Deed.PASS, Deed.SHUN, Deed.RUSH, Deed.BID}         # what one may want from everybody at once
SHUNNED = 0.5          # dollars by which it is likelier to ask somebody whom others buy nothing from
FETCH = 0.8            # dollars that it is worth to spend an action on goods for somebody
WARNED = 5             # dollars behind the leader at which a warning about somebody is still believed


@dataclass(frozen=True)
class Judgement:
    """How a simple bot weighs a deal beyond the plain estimate. The numbers won against others over many games, as long as
    whoever talks to it can still make deals and count on them."""
    charge: Mapping[Deed, float] = field(default_factory=lambda: {
        Deed.SELL: 0.8, Deed.BUY: 0.5, Deed.LOWER: 0.3, Deed.SHUN: -0.5})      # dollars it wants on top for doing this
    gain: Mapping[Deed, float] = field(default_factory=lambda: {Deed.SHUN: 1.4})      # how much more this is worth to it
    lies: float = 0.09                     # how often somebody without any honesty says yes and forgets it


@dataclass
class Promise:
    term: Term
    turns: set                 # the own turns in which it was tried


class SmallTalker:
    def __init__(self, agent: HeuristicAgent, seat: int, persona, seed: int, feelings: Optional[Feelings] = None,
                 judgement: Judgement = Judgement()):
        self.agent, self.seat, self.persona = agent, seat, persona
        self.feelings = feelings or Feelings()
        self.judgement = judgement
        self.pricing = agent.pricing
        self.rng = random.Random(f"small talk {seed}")
        self.heard: dict[int, Message] = {}
        self.open: dict[int, Message] = {}      # offers to me without an answer
        self.word: list[Promise] = []
        self.asked: dict[tuple, int] = {}
        self.refused: set[int] = set()          # who turned down my last offer
        self.shunned: dict[int, int] = {}       # whom others have agreed to buy nothing from, and until about which turn
        self.warnings: dict[int, int] = {}      # who is said to be ahead, and by whom
        self.opened = -1
        self.wishes: list[Term] = []            # what it asked for last, of anybody
        self.deals: dict[int, Message] = {}     # the offers of my deals that still run
        self.over: set[int] = set()             # and those that do not

    # --- what it says --------------------------------------------------------------------------------
    def talk(self, obs) -> list[Message]:
        state = obs.state
        for message in obs.talk:
            self._hear(message, state)
        said = [self._answer(offer, state) for offer in self.open.values()]
        self.open.clear()
        pending = state.pending
        if pending is None or pending.actor != self.seat:
            return said
        if isinstance(pending, ChooseBid):
            return said + self._name_a_sum(state)
        if isinstance(pending, ChooseAction) and self.opened != state.turn:
            self.opened = state.turn
            if not said:
                said = self._open_a_talk(state)
        return said

    def _hear(self, message: Message, state: GameState) -> None:
        self.heard[message.number] = message
        if message.act in (Act.EXTEND, Act.CANCEL):
            self._changed(message)
            return
        self.open.pop(message.about, None)
        if message.to == self.seat and message.about is not None:
            (self.refused.add if message.act is Act.DECLINE else self.refused.discard)(message.speaker)
        if message.act is Act.OFFER and message.to == self.seat:
            self.open[message.number] = message
        elif message.act is Act.ACCEPT:
            offer = settled(self.heard[message.about], message.pick)
            for seat in (seat for term in offer.terms if term.deed is Deed.SHUN for seat in term.seats):
                self.shunned[seat] = message.turn + state.num_players * round(self._length(next(t for t in offer.terms if seat in t.seats)) + 1)
            if self.seat in (offer.speaker, offer.to) and offer.number not in self.over:
                self.deals[offer.number] = offer
            if message.to == self.seat:
                self._promise(offer.give, message.speaker)
        elif message.act is Act.CLAIM and message.give.deed is Deed.LEADS and message.speaker != self.seat:
            self.warnings[message.give.seat] = message.speaker

    def _changed(self, message: Message) -> None:
        """Somebody was quicker, and they say what becomes of our deal. If it stays, the goods are put on show once more."""
        offer = self.deals.get(message.about)
        mine = None if offer is None else offer.ask if offer.to == self.seat else offer.give
        goods, stays = mine is not None and mine.deed in (Deed.SELL, Deed.MAKE, Deed.BUY), message.act is Act.EXTEND
        if goods or not stays:
            self.word = [promise for promise in self.word if promise.term != mine]
        if goods and stays:
            self.word.append(Promise(mine, set()))

    def settled(self, pact: Pact) -> None:
        """A deal with me is over: whoever kept it is believed a little more, whoever broke it much less."""
        offer = pact.offer
        self.over.add(offer.number)
        self.deals.pop(offer.number, None)
        mine = offer.ask if offer.to == self.seat else offer.give
        done = next((promise for promise in self.word if promise.term == mine and promise.term.span is not Span.TURNS), None)
        if done is not None:
            self.word.remove(done)
        other, kept = (offer.speaker, pact.given) if offer.to == self.seat else (offer.to, pact.asked)
        if kept is not None:
            self.feelings.settled(other, kept)

    def _trust(self, seat: int) -> float:
        return min(1.0, max(0.1, self.persona.trusts + 0.4 * self.feelings[seat]))

    def _promise(self, term: Optional[Term], to: int) -> None:
        if term is not None and self.rng.random() < 0.6 + 0.4 * self.persona.honest + LOYAL * self.feelings[to]:
            self.word.append(Promise(term, set()))

    def _answer(self, offer: Message, state: GameState) -> Message:
        if offer.choices:                                     # the one that suits me best
            one = max((settled(offer, seat) for seat in offer.choices), key=lambda o: self._good(o, state))
            said = self._answer(one, state)
            return replace(said, pick=next(t for t in one.terms if t.deed is Deed.SHUN).seat) if said.act is Act.ACCEPT else said
        if offer.is_open:
            offer = in_stock(offer, state)
            named = next(filter(None, (self._name(one, state) for one in (offer, *shorter(offer)))), None)
            return named or Message(self.seat, Act.DECLINE, offer.speaker, about=offer.number)
        price = self._cost(offer.ask, state)
        gain = self._hope(offer, state)
        yes = Message(self.seat, Act.ACCEPT, offer.speaker, about=offer.number)
        if price is not None and gain - price + self.rng.uniform(-0.4, 0.4) >= 0:
            self._promise(offer.ask, offer.speaker)
            return yes
        if self.rng.random() < self.judgement.lies * (1 - self.persona.honest) * (1 - self.feelings[offer.speaker]):   # yes, and forgotten
            return yes
        if price is not None and offer.about is None:
            for one in (offer, *shorter(offer)):
                better = counter(one, state) or (filled(one) if one is not offer and one.give is not None else None)
                if better is None or self._agreed(better.ask, better.give, offer.speaker):
                    continue
                worse = self._cost(better.give, state)
                if worse is not None and self._gain(better.ask, offer.speaker, state) - worse >= -0.2:
                    return better
        return Message(self.seat, Act.DECLINE, offer.speaker, about=offer.number)

    def _hope(self, offer: Message, state: GameState) -> float:
        """What the other half brings, as far as they are believed."""
        return 0.0 if offer.give is None else self._trust(offer.speaker) * self._gain(offer.give, offer.speaker, state)

    def _good(self, offer: Message, state: GameState) -> float:
        """What an offer is worth to me. What it leaves open counts for nothing yet."""
        if offer.is_open:
            return (0.0 if offer.give is None or offer.give.is_open else self._hope(offer, state)) - (
                0.0 if offer.ask.is_open else self._cost(offer.ask, state) or 0.0)
        cost = self._cost(offer.ask, state)
        return self._hope(offer, state) - (99.0 if cost is None else cost)

    def _name(self, offer: Message, state: GameState) -> Optional[Message]:
        """An offer that leaves something to me, with what I want for it: good for me, but not too good to be taken."""
        usual, ways = counter(offer, state), []
        whole = Deed.OPEN in (offer.ask.deed, offer.give.deed)
        if whole:
            wants = offer.give.deed is Deed.OPEN
            halves = [half for idea in ideas(state, self.seat, offer.speaker, 99) if (half := idea.ask if wants else idea.give) is not None]
            ways = [filled(offer, term=half) for half in halves if not half.is_open]
        elif usual is not None:
            price = next((term.price for term in usual.terms if term.price is not None), None)
            count = next((term.count for term in usual.terms if term.count is not OPEN and term.count > 1), 1)
            ways = [filled(offer, p, count) for p in ([None] if price is None else range(max(1, price - 1), price + 2))]
        best = None
        for way in [usual, *ways]:
            if way is None or way.is_open or way.ask is None or way.give is None or way.ask.deed is way.give.deed and way.ask.deed not in REFRAINS:
                continue
            if self._agreed(way.ask, way.give, offer.speaker):
                continue
            mine = self._cost(way.give, state)
            if mine is None:
                continue
            value = self._trust(offer.speaker) * self._gain(way.ask, offer.speaker, state) - mine
            if value > 0 and (best is None or min(value, FAVOR) > best[0]):
                best = min(value, FAVOR) + self.rng.uniform(0, 0.2), way
        return best and best[1]

    def _open_a_talk(self, state: GameState) -> list[Message]:
        if self.rng.random() < REMARK:
            return [Message(self.seat, Act.CLAIM, give=self._remark(state))]
        if self.rng.random() >= OPENS * self.persona.chatty:
            return []
        found = []
        for to in state.opponents(self.seat):
            for idea in ideas(state, self.seat, to, 99):
                if idea.ask is None or state.turn - self.asked.get((to, idea.ask.deed), -99) < AGAIN * (1 + (to in self.refused)):
                    continue
                if self._agreed(idea.ask, idea.give, to):
                    continue
                mine = 0.0 if idea.give is None else self._cost(idea.give, state)
                if mine is not None:
                    pressed = SHUNNED * (idea.ask.deed is Deed.SELL and self.shunned.get(to, -1) >= state.turn)
                    found.append((self._gain(idea.ask, to, state) - mine + self.rng.random() + pressed - self._tired(idea.ask), to, idea))
        found = [f for f in found if f[0] >= WORTH_ASKING + 0.5]
        best = max(found, key=lambda f: f[0] + FRIENDS_FIRST * self.feelings[f[1]], default=None)
        if best is None:
            return []
        _, to, idea = best
        self.wishes = [*self.wishes[-2:], idea.ask]
        said_to = lambda f: [term and replace(term, seat=-1 if term.seat == f[1] else term.seat) for term in (f[2].ask, f[2].give)]
        everybody = [f for f in found if said_to(f) == said_to(best)] if idea.ask.deed in FOR_ALL else []
        said = ([f[2].message(self.seat, f[1]) for f in everybody] if len({f[1] for f in everybody}) > 1 else
                [self._loosened(idea, to, state)])
        for message in said:
            self.asked[message.to, message.ask.deed] = state.turn
        return said if len(said) == 1 else [replace(message, group=1) for message in said]

    def _tired(self, ask: Term) -> float:
        """Nobody listens to the same wish every round: it wants something else for a change, or says nothing."""
        return TIRED * sum((old.deed is ask.deed) + (old.deed is ask.deed and old.color == ask.color is not None) for old in self.wishes)

    def _agreed(self, ask: Optional[Term], give: Optional[Term], to: int) -> bool:
        """Whether that is already settled between us, and still to be done."""
        return any(agreed(offer, ask, give, self.seat) for offer in self.deals.values() if to in (offer.speaker, offer.to))

    def _loosened(self, idea, to: int, state: GameState) -> Message:
        """An offer about a sale with every colour that would do as well, and with an open price for whoever turned down the last one."""
        message, ask, give = idea.message(self.seat, to), idea.ask, idea.give
        if give is None or {ask.deed, give.deed} != {Deed.SELL, Deed.BUY} or ask.color != give.color:
            return message
        colors = [ask.color]
        for color in idea.colors:
            same = idea.rebuild(color, idea.price)
            if color not in colors and same is not None and (same.price, same.ask.count, same.ask.side, same.give.side) == (
                    idea.price, ask.count, ask.side, give.side):
                mine = self._cost(same.give, state)
                if mine is not None and self._gain(same.ask, to, state) - mine >= WORTH_ASKING:
                    colors.append(color)
        price = OPEN if to in self.refused else ask.price
        return replace(message, ask=replace(ask, color=tuple(colors), price=price), give=replace(give, color=tuple(colors), price=price))

    def _remark(self, state: GameState) -> Term:
        """A warning or a word about its card. Whoever is not honest means to mislead with it."""
        honest, card = self.rng.random() < self.persona.honest, state.players[self.seat].scoring_card
        order = sorted(state.opponents(self.seat), key=lambda seat: -standing(state, seat))
        if self.rng.random() < 0.5:
            return Term(Deed.LEADS, seat=order[0 if honest else 1])
        if self.rng.random() < 0.3:
            return Term(Deed.COLD, card[-1] if honest else card[0])
        return Term(Deed.LOVES, card[0] if honest else self.rng.choice(card[1:]))

    def _name_a_sum(self, state: GameState) -> list[Message]:
        """What it says it can pay for a cargo: about its bid, or a bluff from the range its character likes."""
        if self.rng.random() >= self.persona.names_bid / 2:
            return []
        cargo = total(state.players[state.delivery.deliverer].ship.cargo)
        amount = min(state.players[self.seat].cash, self._budget(state, state.delivery.deliverer))
        if self.rng.random() >= self.persona.honest:
            amount = self.rng.randint(*(cargo * dollars for dollars in self.persona.bluff))
        return [Message(self.seat, Act.CLAIM, give=Term(Deed.PURSE, price=max(0, amount)))]

    # --- what it is worth, in dollars ---------------------------------------------------------------
    def _budget(self, state: GameState, seller: int) -> int:
        worth = marginal_points((state.players[self.seat].scoring_card,), counts(state.island[self.seat]),
                                counts(state.players[seller].ship.cargo))
        return int(self.agent.params.bid_fraction * worth)

    def _cost(self, term: Term, state: GameState) -> Optional[float]:
        """What keeping this promise costs me, None if I cannot."""
        if term.deed is Deed.OPEN:
            return UNNAMED
        prices = [price for one in self._single(term) if (price := self._price(one, state)) is not None]
        extra = self.judgement.charge.get(term.deed, 0.0)
        if term.deed is Deed.SHUN:
            return sum(prices) * self._length(term) + extra
        if not prices:                                        # not now, but perhaps later
            return LATER * term.count if term.span in PATIENT and term.deed in (Deed.BUY, Deed.SELL, Deed.MAKE, Deed.SHIP) else None
        return min(prices) * self._length(term) + extra

    @staticmethod
    def _single(term: Term) -> list[Term]:
        """The same with one colour or one seat each."""
        return ([replace(term, color=color) for color in term.colors] if len(term.colors) > 1 else
                [replace(term, seat=seat) for seat in term.seats] if len(term.seats) > 1 else [term])

    @staticmethod
    def _length(term: Term) -> float:
        return LASTS.get(term.span, 1 + LONGER * (term.turns - 1)) if term.deed in REFRAINS else 1.0

    def _price(self, term: Term, state: GameState) -> Optional[float]:
        me, board = state.players[self.seat], state.players[self.seat].board
        match term.deed:
            case Deed.SELL:
                have = board.district(term.side).contents()[term.color] >= term.count
                makes = term.side is Side.FACTORY and term.color in board.factories and board.factory_space > 0
                if have or makes:
                    return term.count * max(0, USUAL[term.side] - term.price) - 0.6
                return self._fetching(term, state)
            case Deed.MAKE | Deed.RUSH:
                missing = max(1, term.count - board.factory_district.contents()[term.color])
                if term.color not in board.factories or min(board.factory_space, state.supply.containers[term.color]) < missing:
                    return None
                return 0.3 * missing if term.deed is Deed.MAKE else 0.3 - self._lead(state) / 8
            case Deed.BUY:
                side = Side.HARBOR if state.players[term.seat].board.harbor_district.contents()[term.color] else Side.FACTORY
                room = me.ship.space if side is Side.HARBOR else board.harbor_space
                there = me.ship.location is Location.OCEAN or me.ship.harbor_owner == term.seat
                if room < term.count or me.cash < term.count * term.price or side is Side.HARBOR and not there:
                    return None
                return term.count * (term.price - USUAL[side]) + 0.5
            case Deed.SHIP:
                return 0.3 if me.ship.cargo[term.color] else None
            case Deed.BID:
                return max(0, term.price - self._budget(state, term.seat)) if term.price <= me.cash + C.LOAN_AMOUNT else None
            case Deed.PASS:
                return 4.0 if any(a.bidder == self.seat for a in state.bank.auctions) else 1.0
            case Deed.SHUN:
                return 0.2 if self._ahead(term.seat, state) else 1.5
            case Deed.LOWER:
                less = self._less(term, self.seat, state)
                return 0.5 * sum(less) if board.district(term.side).stored() else None
            case Deed.VISIT:
                return 0.0 if me.ship.harbor_owner == term.seat else 0.6 if me.ship.space else 2.0
            case Deed.YIELD:
                return 1.0 if state.delivery is None else 2.0
        return None

    def _fetching(self, term: Term, state: GameState) -> Optional[float]:
        """What it costs to buy goods from the factories of others for somebody who wants them from my harbor store."""
        me = state.players[self.seat]
        if term.side is not Side.HARBOR or me.board.harbor_space < term.count:
            return None
        bills = [sum(sorted(price for price, lot in state.players[seat].board.district(Side.FACTORY).lots.items()
                            for _ in range(lot[term.color]))[:term.count]) for seat in state.opponents(self.seat)
                 if state.players[seat].board.district(Side.FACTORY).contents()[term.color] >= term.count]
        return None if not bills or min(bills) > me.cash else min(bills) - term.count * term.price + FETCH

    @staticmethod
    def _less(term: Term, seat: int, state: GameState) -> list[int]:
        """By how much the price of each container falls if a store asks no more than was agreed, the most first."""
        lots = state.players[seat].board.district(term.side).lots
        return sorted((price - term.price for price, lot in lots.items() if price > term.price for _ in range(total(lot))), reverse=True)

    def _gain(self, term: Term, doer: int, state: GameState) -> float:
        """What it is worth to me that somebody else does this. Of several colours they pick the one that suits them."""
        if idle(term, doer, state):
            return 0.0                                        # it would have been so without a word
        worth = [self._worth(one, doer, state) for one in self._single(term)]
        return (sum(worth) if term.deed is Deed.SHUN else min(worth)) * self._length(term) * self.judgement.gain.get(term.deed, 1.0)

    def _worth(self, term: Term, doer: int, state: GameState) -> float:
        spot = Spot(state, self.seat, doer)
        match term.deed:
            case Deed.SELL:
                return term.count * max(0, (spot.lowest(doer, term.side, term.color) or USUAL[term.side]) - term.price)
            case Deed.MAKE:
                return 0.8 * min(term.count, spot.mine.board.harbor_space)
            case Deed.BUY:
                return 0.6 * term.count * term.price
            case Deed.BID:
                return 0.3 * term.price
            case Deed.PASS:
                return 2.0 if any(a.bidder == self.seat and a.kind is LotKind.CONTAINER for a in state.bank.auctions) else 0.8
            case Deed.SHUN:
                return 0.0 if term.seat == self.seat else 1.2 if self._ahead(term.seat, state) else 0.3
            case Deed.RUSH:
                return self._lead(state) / 8
            case Deed.LOWER:
                room = spot.mine.ship.space if term.side is Side.HARBOR else spot.mine.board.harbor_space
                return 0.7 * sum(self._less(term, doer, state)[:min(2, room)])
            case Deed.VISIT:
                goods = spot.mine.board.harbor_district.stored() if term.seat == self.seat else 0
                return 0.6 * min(2, goods, spot.theirs.ship.space)
            case Deed.YIELD:
                return 1.5 if any(a.bidder == self.seat and a.kind is LotKind.CONTAINER for a in state.bank.auctions) else 0.7
        return 0.3

    def _leader(self, state: GameState) -> int:
        return max(range(state.num_players), key=lambda seat: standing(state, seat))

    def _ahead(self, seat: int, state: GameState) -> bool:
        """Whether it takes somebody for the leader, by the table or by the word of somebody it believes."""
        leader, by = self._leader(state), self.warnings.get(seat)
        return seat == leader or by is not None and self._trust(by) > 0.6 and standing(state, leader) - standing(state, seat) <= WARNED

    def _lead(self, state: GameState) -> int:
        return standing(state, self.seat) - max(standing(state, seat) for seat in state.opponents(self.seat))

    # --- how it keeps its word ------------------------------------------------------------------------
    def choose(self, view, moves) -> Move:
        if not self.word:
            return self.agent.choose(view, moves)
        state = view.state
        mine = [promise.term for promise in self.word]
        avoid = [term for term in mine if term.deed in REFRAINS]
        allowed = [move for move in moves if not any(breaks(term, self.seat, move, state) for term in avoid)] or moves
        choice = self.agent.choose(view, allowed)
        if choice not in allowed and any(breaks(term, self.seat, choice, state) for term in avoid):
            choice = allowed[0]
        if isinstance(view.pending, ChooseBid):
            return self._bid(view, moves, choice)
        if not isinstance(view.pending, ChooseAction):
            return choice
        for promise in list(self.word):
            promise.turns.add(state.turn)
            tries = 99 if promise.term.span in (Span.READY, Span.DELIVERY, Span.END) else max(WORD, patience(promise.term))
            if len(promise.turns) > (tries + 1 if promise.term.deed is Deed.BUY else tries):   # (goods take a turn to come)
                self.word.remove(promise)
                continue
            kept = self._keep(promise.term, view, allowed, choice)
            if kept is not None:
                if promise.term.deed not in SHOWN and self._shows(promise.term, view, kept):   # (what is on show has to stay so)
                    self.word.remove(promise)
                return kept
        return choice

    def _bid(self, view, moves, choice: Move) -> Move:
        promise = next((p for p in self.word if p.term.deed is Deed.BID and p.term.seat == view.state.delivery.deliverer), None)
        if promise is None:
            return choice
        self.word.remove(promise)
        enough = [move for move in moves if isinstance(move, Bid) and move.amount >= promise.term.price]
        return choice if not enough or choice.amount >= promise.term.price else min(enough, key=lambda m: (m.loans, m.amount))

    def _keep(self, term: Term, view, moves, choice: Move) -> Optional[Move]:
        """A move that does what was promised or leads there, None if there is none now."""
        if term.deed is Deed.MAKE:                            # one at a time
            term = replace(term, count=1)
        if term.deed in SHOWN:
            if self._shows(term, view, choice):               # nothing more to do for it
                return None
            ways = [self._priced(term, move, view.state) for move in (choice, None, *self._errands(term, moves))]
        else:
            ways = [move for move in moves if isinstance(move, MOVES.get(term.deed, ())) and self._fair(term, move)]
        world, kept = determinize(view, self.rng), []
        for move in filter(None, ways):
            try:
                if did(term, self.seat, self.seat, move, (), step(world, move)):
                    kept.append(move)
            except IllegalMove:
                continue
        if not kept and term.deed is Deed.VISIT and not view.state.turn_state.actions_used:       # first out to sea
            return next((move for move in ways if move.to is Location.OCEAN), None)
        return None if not kept else kept[0] if term.deed in SHOWN else self.agent.choose(view, kept) or kept[0]

    def _errands(self, term: Term, moves) -> list[Move]:
        """The purchases that bring what was promised from my harbor store, the cheapest first."""
        if term.side is not Side.HARBOR or term.deed is not Deed.SELL:
            return []
        bill = lambda move: sum(price * count for price, _, count in move.bought.items)  # noqa: E731
        return sorted((move for move in moves if isinstance(move, FactoryPurchase) and any(
            color in term.colors and price <= term.price + FETCH for price, color, _ in move.bought.items)), key=bill)[:12]

    def _shows(self, term: Term, view, move: Move) -> bool:
        """Whether the promised goods are for sale at their price after this move."""
        try:
            return bool(did(term, self.seat, self.seat, move, (), step(determinize(view, self.rng), move)))
        except IllegalMove:
            return False

    @staticmethod
    def _fair(term: Term, move: Move) -> bool:
        """Nobody has to pay more than was agreed, or to sail anywhere else."""
        if term.deed is Deed.SHIP:
            return move.to is Location.CONTAINER_ISLAND
        if term.deed is Deed.VISIT:
            return move.to is Location.OCEAN or move.owner == term.seat
        goods = getattr(getattr(move, "anchor", None) or move, "bought", None)
        return term.deed is not Deed.BUY or isinstance(goods, Lots) and all(
            price <= term.price and color in term.colors for price, color, _ in goods.items)

    def _priced(self, term: Term, move: Optional[Move], state: GameState) -> Optional[Move]:
        """The move with the promised goods at their price, or without one the store priced anew."""
        if isinstance(move, Produce) and term.side is Side.FACTORY:
            return Produce(self._cheaper(term, move.layout))
        if isinstance(move, FactoryPurchase) and term.side is Side.HARBOR:
            return FactoryPurchase(move.seller, move.bought, self._cheaper(term, move.harbor))
        if move is None:
            return Reprice(term.side, self._cheaper(term, state.players[self.seat].board.district(term.side).layout()))
        return None

    @staticmethod
    def _cheaper(term: Term, layout: Lots) -> Lots:
        lots = layout.by_price()
        if term.deed is Deed.LOWER:
            for price in [price for price in lots if price > term.price]:
                lots.setdefault(term.price, type(lots[price])()).update(lots.pop(price))
            return Lots.of(lots)
        needed = term.count - sum(lot[color] for price, lot in lots.items() if price <= term.price for color in term.colors)
        for price in sorted(price for price in lots if price > term.price):
            for color in term.colors:
                taken = min(needed, lots[price][color])
                if taken > 0:
                    lots[price][color] -= taken
                    lots.setdefault(term.price, type(lots[price])())[color] += taken
                    needed -= taken
        return Lots.of(lots)
