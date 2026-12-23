"""What one seat can see. Agents get a PlayerView, never the real GameState.

Hidden from the viewer: opponents' scoring cards, and opponents' delivery bids
(normal or runoff) that are sealed but not yet revealed. Bluff cards only
disguise sealed bids. The engine never spends them, so hiding the sealed bids,
with the cash and loans that paid for them, hides their use too."""

from __future__ import annotations

import random
from dataclasses import dataclass

from . import components as C
from .decisions import Decision
from .events import Event
from .state import GameState, Player

HIDDEN_CARD: tuple[C.Color, ...] = ()


@dataclass(frozen=True)
class PlayerView:
    """`state` is a private, redacted copy: opponents' cards are HIDDEN_CARD, and opponents'
    sealed bids are withdrawn, so they look as if they have not bid yet. Changing it changes
    nothing in the real game. Use determinize() for a complete state to search on.

    `events` holds the journal's events this seat may see (empty when the journal is off)."""

    viewer: int
    state: GameState
    sealed_bidders: tuple[int, ...] = ()
    events: tuple[Event, ...] = ()

    @property
    def me(self) -> Player:
        return self.state.players[self.viewer]

    @property
    def pending(self) -> Decision | None:
        return self.state.pending

    @property
    def scoring_card(self) -> tuple[C.Color, ...]:
        return self.me.scoring_card

    def unseen_cards(self) -> list[tuple[C.Color, ...]]:
        return [card for card in C.SCORING_CARDS if card != self.scoring_card]


def observe(state: GameState, player: int) -> PlayerView:
    seen = state.clone()
    for other in seen.players:
        if other.index != player:
            other.scoring_card = HIDDEN_CARD
    events = () if state.journal is None else tuple(e for e in state.journal if e.visible(player))
    return PlayerView(player, seen, _withdraw_sealed_bids(seen, player), events)


def _withdraw_sealed_bids(state: GameState, viewer: int) -> tuple[int, ...]:
    auction = state.delivery
    if auction is None:
        return ()
    withdrawn = tuple(bidder for bidder in auction.sealed if bidder != viewer)
    for bidder in withdrawn:
        bid = auction.sealed.pop(bidder)
        player = state.players[bidder]
        player.cash += bid.amount - C.LOAN_AMOUNT * bid.loans
        player.loans -= bid.loans
        state.supply.loan_cards += bid.loans
        auction.bids[bidder] -= bid.amount
        auction.waiting.append(bidder)
    return withdrawn


def determinize(view: PlayerView, rng: random.Random) -> GameState:
    """A full state consistent with the view: opponents get random cards the viewer doesn't hold."""
    state = view.state.clone()
    opponents = state.opponents(view.viewer)
    for seat, card in zip(opponents, rng.sample(view.unseen_cards(), len(opponents))):
        state.players[seat].scoring_card = card
    return state
