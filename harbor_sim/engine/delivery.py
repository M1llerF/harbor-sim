"""Deliveries to Container Island: sealed bids, a runoff for ties, then sale or buy-out."""

from __future__ import annotations

from .. import components as C
from ..decisions import ChooseBid, ChooseDeliveryOutcome, ChooseRunoffBid
from ..events import BidSealed, BidsRevealed
from ..moves import AcceptBid, Bid, BuyOut
from ..state import DeliveryAuction, GameState, Player
from ..zones import SUPPLY, delivery_bid, island, purse, ship
from . import ledger
from .bank import pay_bank_cash
from .dispatch import handle
from .errors import require
from .ledger import can_take_loans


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
    revealed = tuple((bidder, bid.amount, bid.loans) for bidder, bid in auction.sealed.items())
    ledger.record(state, BidsRevealed, revealed, auction.runoff)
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
    require(amount >= 0, "a bid cannot be less than $0")
    require(can_take_loans(state, player.index, loans), "you cannot take that many loans")
    require(amount <= player.cash + C.LOAN_AMOUNT * loans, "you do not have that much money")


@handle.register
def _bid(move: Bid, state: GameState, decision) -> None:
    bidder = decision.actor
    _fund(state, state.players[bidder], move.amount, move.loans)
    sealed_from = ledger.journal_mark(state)
    ledger.borrow(state, bidder, move.loans)
    ledger.pay(state, purse(bidder), delivery_bid(bidder), move.amount)
    ledger.seal_since(state, sealed_from, bidder)
    ledger.record(state, BidSealed, bidder, state.delivery.runoff)
    state.delivery.sealed[bidder] = move
    state.delivery.waiting.pop(0)
    _ask_next(state)


def _settle(state: GameState, recipient: int, refunded: list[int]) -> None:
    auction = state.delivery
    for bidder in refunded:
        ledger.pay(state, delivery_bid(bidder), purse(bidder), auction.bids[bidder])
    ledger.transfer_all(state, ship(auction.deliverer), island(recipient))
    state.delivery = None
    state.turn_state.ended = True


@handle.register
def _accept(move: AcceptBid, state: GameState, decision: ChooseDeliveryOutcome) -> None:
    require(move.winner in decision.candidates, "they did not make the highest bid")
    auction = state.delivery
    winning_bid = auction.bids[move.winner]
    # The deliverer gets the winning bid and the same again from the Bank.
    ledger.pay(state, delivery_bid(move.winner), purse(auction.deliverer), winning_bid)
    ledger.pay(state, SUPPLY, purse(auction.deliverer), winning_bid)
    _settle(state, move.winner, [b for b in auction.bids if b != move.winner])


@handle.register
def _buy_out(move: BuyOut, state: GameState, decision: ChooseDeliveryOutcome) -> None:
    auction = state.delivery
    deliverer = state.players[auction.deliverer]
    price = top_bid(auction)
    _fund(state, deliverer, price, move.loans)
    ledger.borrow(state, deliverer.index, move.loans)
    pay_bank_cash(state, purse(deliverer.index), price)
    _settle(state, deliverer.index, list(auction.bids))
