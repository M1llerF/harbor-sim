from __future__ import annotations

from collections import Counter

from .. import components as C
from ..decisions import ChooseBid, ChooseDeliveryOutcome, ChooseRunoffBid
from ..moves import AcceptBid, Bid, BuyOut
from ..state import DeliveryAuction, GameState, Player
from .bank import can_take_loans, pay_bank_cash, take_loans
from .dispatch import handle
from .errors import require


def start_delivery(state: GameState, deliverer: int) -> None:
    bidders = state.opponents(deliverer)
    state.delivery = DeliveryAuction(deliverer, bids={b: 0 for b in bidders},
                                     waiting=list(bidders), candidates=tuple(bidders))
    _ask_next(state)


def top_bid(auction: DeliveryAuction) -> int:
    return max(auction.bids[b] for b in auction.candidates)


def _ask_next(state: GameState) -> None:
    auction = state.delivery
    if auction.waiting:
        ask = ChooseRunoffBid if auction.runoff else ChooseBid
        state.pending = ask(auction.waiting[0])
        return
    auction.sealed.clear()
    leaders = tuple(b for b in auction.candidates if auction.bids[b] == top_bid(auction))
    auction.candidates = leaders
    if len(leaders) > 1 and not auction.runoff:
        auction.runoff = True
        auction.waiting = list(leaders)
        _ask_next(state)
    else:
        state.pending = ChooseDeliveryOutcome(auction.deliverer, leaders)


def _fund(state: GameState, player: Player, amount: int, loans: int) -> None:
    require(amount >= 0, "bid cannot be negative")
    require(can_take_loans(state, player, loans), "those loans are not available")
    require(amount <= player.cash + C.LOAN_AMOUNT * loans, "not enough cash")


@handle.register
def _bid(move: Bid, state: GameState, decision) -> None:
    bidder = state.players[decision.actor]
    _fund(state, bidder, move.amount, move.loans)
    take_loans(state, bidder, move.loans)
    bidder.cash -= move.amount
    state.delivery.bids[bidder.index] += move.amount
    state.delivery.sealed[bidder.index] = move
    state.delivery.waiting.pop(0)
    _ask_next(state)


def _settle(state: GameState, recipient: int, refunded: list[int]) -> None:
    auction = state.delivery
    for bidder in refunded:
        state.players[bidder].cash += auction.bids[bidder]
    ship = state.players[auction.deliverer].ship
    state.island[recipient] += ship.cargo
    ship.cargo = Counter()
    state.delivery = None
    state.turn_state.ended = True


@handle.register
def _accept(move: AcceptBid, state: GameState, decision: ChooseDeliveryOutcome) -> None:
    require(move.winner in decision.candidates, "that player does not hold the highest bid")
    auction = state.delivery
    state.players[auction.deliverer].cash += 2 * auction.bids[move.winner]
    _settle(state, move.winner, [b for b in auction.bids if b != move.winner])


@handle.register
def _buy_out(move: BuyOut, state: GameState, decision: ChooseDeliveryOutcome) -> None:
    auction = state.delivery
    deliverer = state.players[auction.deliverer]
    price = top_bid(auction)
    _fund(state, deliverer, price, move.loans)
    take_loans(state, deliverer, move.loans)
    deliverer.cash -= price
    pay_bank_cash(state, price)
    _settle(state, deliverer.index, list(auction.bids))
