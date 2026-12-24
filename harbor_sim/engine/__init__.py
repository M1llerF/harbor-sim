"""The rules. apply() plays a move or raises IllegalMove and leaves the state untouched."""

from __future__ import annotations

from .. import components as C
from ..decisions import (ChooseAction, ChooseBankPlacement, ChooseBid, ChooseDeliveryOutcome,
                         ChooseReshelving, ChooseRunoffBid, ChooseSeizure)
from ..moves import (ACTIONS, FREE_MOVES, AcceptBid, Bid, BuyOut, Move, PlaceInBank, Reshelve,
                     Seize)
from ..events import Event
from ..state import GameState
from . import actions, bank, delivery  # noqa: F401  (registers move handlers)
from .dispatch import handle
from .errors import IllegalMove, require
from .flow import advance
from .scoring import Score, final_scores, winners

ANSWERS = {
    ChooseAction: ACTIONS + FREE_MOVES,
    ChooseBid: (Bid,),
    ChooseRunoffBid: (Bid,),
    ChooseDeliveryOutcome: (AcceptBid, BuyOut),
    ChooseReshelving: (Reshelve,),
    ChooseBankPlacement: (PlaceInBank,),
    ChooseSeizure: (Seize,),
}


def apply(state: GameState, move: Move) -> GameState:
    """Plays the move, recording its events in `state.journal` if the journal is on."""
    decision = state.pending
    require(not state.game_over and decision is not None, "the game is over")
    require(isinstance(move, ANSWERS[type(decision)]),
            f"{type(move).__name__} does not answer {type(decision).__name__}")
    is_action = isinstance(move, ACTIONS)
    if is_action:
        require(state.turn_state.actions_used < C.ACTIONS_PER_TURN, "both actions are used, end your turn")

    state.pending = None
    try:
        handle(move, state, decision)
    except IllegalMove:
        state.pending = decision
        raise
    if is_action:
        state.turn_state.actions_used += 1
    advance(state)
    return state


def step(state: GameState, move: Move) -> GameState:
    return apply(state.clone(), move)


def apply_events(state: GameState, move: Move) -> list[Event]:
    """Like apply, but returns the move's events, whether or not the journal is on."""
    journal = state.journal
    state.journal = [] if journal is None else journal
    start = len(state.journal)
    try:
        apply(state, move)
        return state.journal[start:]
    finally:
        state.journal = journal


__all__ = ["apply", "apply_events", "step", "IllegalMove", "Score", "final_scores", "winners"]
