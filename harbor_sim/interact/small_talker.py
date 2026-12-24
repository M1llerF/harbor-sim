"""Table talk for the simple bots: a few lines of judgement round a bot that has none.

`SmallTalker` answers offers, now and then makes one (from the same list as the menu, suggest.py) and names a sum
before it bids. It weighs an offer in dollars, roughly, from the open position and its own card. How often it means
what it says is its character's: a promise made in good faith is kept if there is a way, one made in bad faith is
forgotten at once. Apart from that the bot plays as it always did."""

from __future__ import annotations

import random
from dataclasses import dataclass, replace
from typing import Optional

from .. import components as C
from ..agents.heuristic import HeuristicAgent, counts, marginal_points
from ..containers import Lots
from ..decisions import ChooseAction, ChooseBid
from ..engine import IllegalMove, step
from ..feelings import Feelings
from ..moves import (Bid, BuildFactory, FactoryPurchase, HarborPurchase, Move, Produce, Reprice, Sail)
from ..parley import REFRAINS, SHOWN, Act, Deed, Message, Pact, Term, breaks, did, patience
from ..state import GameState, Location, LotKind, Side, total
from ..view import determinize
from .suggest import USUAL, Spot, counter, ideas, standing

OPENS = 0.6           # how often a chatty character opens a talk at the start of a turn
AGAIN = 12             # turns before the same thing is asked of the same player again
WORTH_ASKING = 0.7     # dollars from which an offer is worth making
LOYAL = 0.3            # how much likelier a promise to a friend is meant
FRIENDS_FIRST = 1.0    # dollars by which a friend is asked before others
REMARK = 0.04          # chance of a remark about a colour or a leader instead
WORD = 2               # own turns in which a promise is tried
MOVES = {Deed.MAKE: (Produce, BuildFactory), Deed.RUSH: (Produce,), Deed.BUY: (FactoryPurchase, HarborPurchase, Sail),
         Deed.SHIP: (Sail,), Deed.VISIT: (Sail,)}
LONGER = 0.4          # how much each further turn adds to what it costs or brings that somebody does not do something


@dataclass
class Promise:
    term: Term
    turns: set                 # the own turns in which it was tried


class SmallTalker:
    def __init__(self, agent: HeuristicAgent, seat: int, persona, seed: int, feelings: Optional[Feelings] = None):
        self.agent, self.seat, self.persona = agent, seat, persona
        self.feelings = feelings or Feelings()
        self.pricing = agent.pricing
        self.rng = random.Random(f"small talk {seed}")
        self.heard: dict[int, Message] = {}
        self.open: dict[int, Message] = {}      # offers to me without an answer
        self.word: list[Promise] = []
        self.asked: dict[tuple, int] = {}
        self.opened = -1

    # --- what it says --------------------------------------------------------------------------------
    def talk(self, obs) -> list[Message]:
        state = obs.state
        for message in obs.talk:
            self._hear(message)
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

    def _hear(self, message: Message) -> None:
        self.heard[message.number] = message
        self.open.pop(message.about, None)
        if message.act is Act.OFFER and message.to == self.seat:
            self.open[message.number] = message
        elif message.act is Act.ACCEPT and message.to == self.seat and self.heard[message.about].simple:
            self._promise(self.heard[message.about].give, message.speaker)

    def settled(self, pact: Pact) -> None:
        """A deal with me is over: whoever kept it is believed a little more, whoever broke it much less."""
        offer = pact.offer
        other, kept = (offer.speaker, pact.given) if offer.to == self.seat else (offer.to, pact.asked)
        if kept is not None:
            self.feelings.settled(other, kept)

    def _trust(self, seat: int) -> float:
        return min(1.0, max(0.1, self.persona.trusts + 0.4 * self.feelings[seat]))

    def _promise(self, term: Optional[Term], to: int) -> None:
        if term is not None and self.rng.random() < 0.6 + 0.4 * self.persona.honest + LOYAL * self.feelings[to]:
            self.word.append(Promise(term, set()))

    def _answer(self, offer: Message, state: GameState) -> Message:
        if not offer.simple:
            return Message(self.seat, Act.DECLINE, offer.speaker, about=offer.number)
        price = self._cost(offer.ask, state)
        gain = 0.0 if offer.give is None else self._trust(offer.speaker) * self._gain(offer.give, offer.speaker, state)
        yes = Message(self.seat, Act.ACCEPT, offer.speaker, about=offer.number)
        if price is not None and gain - price + self.rng.uniform(-0.4, 0.4) >= 0:
            self._promise(offer.ask, offer.speaker)
            return yes
        if self.rng.random() < 0.3 * (1 - self.persona.honest) * (1 - self.feelings[offer.speaker]):   # yes, and forgotten
            return yes
        depth, back = 0, offer
        while back.about is not None:
            depth, back = depth + 1, self.heard[back.about]
        better = counter(offer, state) if price is not None and depth == 0 else None
        if better is not None:
            worse = self._cost(better.give, state)
            if worse is not None and self._gain(better.ask, offer.speaker, state) - worse >= -0.2:
                return better
        return Message(self.seat, Act.DECLINE, offer.speaker, about=offer.number)

    def _open_a_talk(self, state: GameState) -> list[Message]:
        if self.rng.random() < REMARK:
            return [Message(self.seat, Act.CLAIM, give=self._remark(state))]
        if self.rng.random() >= OPENS * self.persona.chatty:
            return []
        found = []
        for to in state.opponents(self.seat):
            for idea in ideas(state, self.seat, to, 99):
                if idea.ask is None or state.turn - self.asked.get((to, idea.ask.deed), -AGAIN) < AGAIN:
                    continue
                mine = 0.0 if idea.give is None else self._cost(idea.give, state)
                if mine is not None:
                    found.append((self._gain(idea.ask, to, state) - mine + self.rng.random(), to, idea))
        found = [f for f in found if f[0] >= WORTH_ASKING + 0.5]
        best = max(found, key=lambda f: f[0] + FRIENDS_FIRST * self.feelings[f[1]], default=None)
        if best is None:
            return []
        _, to, idea = best
        self.asked[to, idea.ask.deed] = state.turn
        return [idea.message(self.seat, to)]

    def _remark(self, state: GameState) -> Term:
        leader = max(state.opponents(self.seat), key=lambda seat: standing(state, seat))
        if self.rng.random() < 0.5:
            return Term(Deed.LEADS, seat=leader)
        card = state.players[self.seat].scoring_card
        honest = self.rng.random() < self.persona.honest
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
        cost = self._price(term, state)
        return cost * self._length(term) if cost is not None and term.deed in REFRAINS else cost

    @staticmethod
    def _length(term: Term) -> float:
        return 1 + LONGER * (term.turns - 1) if term.deed in REFRAINS else 1.0

    def _price(self, term: Term, state: GameState) -> Optional[float]:
        me, board = state.players[self.seat], state.players[self.seat].board
        match term.deed:
            case Deed.SELL:
                have = board.district(term.side).contents()[term.color] >= term.count
                makes = term.side is Side.FACTORY and term.color in board.factories and board.factory_space > 0
                return term.count * max(0, USUAL[term.side] - term.price) - 0.6 if have or makes else None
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
                return 0.2 if term.seat == self._leader(state) else 1.5
            case Deed.LOWER:
                less = self._less(term, self.seat, state)
                return 0.5 * sum(less) if board.district(term.side).stored() else None
            case Deed.VISIT:
                return 0.0 if me.ship.harbor_owner == term.seat else 0.6 if me.ship.space else 2.0
            case Deed.YIELD:
                return 1.0 if state.delivery is None else 2.0
        return None

    @staticmethod
    def _less(term: Term, seat: int, state: GameState) -> list[int]:
        """By how much the price of each container falls if a store asks no more than was agreed, the most first."""
        lots = state.players[seat].board.district(term.side).lots
        return sorted((price - term.price for price, lot in lots.items() if price > term.price for _ in range(total(lot))), reverse=True)

    def _gain(self, term: Term, doer: int, state: GameState) -> float:
        """What it is worth to me that somebody else does this."""
        return self._worth(term, doer, state) * self._length(term)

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
                return 1.2 if term.seat == self._leader(state) else 0.3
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
            tries = max(WORD, patience(promise.term))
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
            ways = [self._priced(term, move, view.state) for move in (choice, None)]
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
            price <= term.price and color is term.color for price, color, _ in goods.items)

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
        needed = term.count - sum(lot[term.color] for price, lot in lots.items() if price <= term.price)
        for price in sorted(price for price in lots if price > term.price):
            taken = min(needed, lots[price][term.color])
            if taken > 0:
                lots[price][term.color] -= taken
                lots.setdefault(term.price, type(lots[price])())[term.color] += taken
                needed -= taken
        return Lots.of(lots)
