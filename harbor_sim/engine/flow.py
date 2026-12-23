"""The course of a turn, and the end of the game."""

from __future__ import annotations

from typing import Callable

from .. import components as C
from ..decisions import ChooseAction
from ..events import GameOver, TurnStarted
from ..state import GameState, Stage, TurnState
from . import ledger
from .bank import settle_interest, win_auction


def advance(state: GameState) -> None:
    """Runs the turn's automatic stages until someone has a decision to make or the game ends."""
    while state.pending is None and not state.game_over:
        STAGES[state.turn_state.stage](state)


def _pay_interest(state: GameState) -> None:
    state.turn_state.stage = Stage.AUCTION
    settle_interest(state)


def _collect_bank_auction(state: GameState) -> None:
    """A Bank auction still led by the active player at the start of their turn is won."""
    turn = state.turn_state
    won = next((a for a in state.bank.auctions if a.bidder == state.current), None)
    if won is None:
        turn.stage = Stage.ACTIONS
    else:
        turn.won_bank_auction = True
        win_auction(state, won)


def _take_actions(state: GameState) -> None:
    if turn_is_over(state):
        end_turn(state)
    else:
        state.pending = ChooseAction(state.current)


STAGES: dict[Stage, Callable[[GameState], None]] = {
    Stage.INTEREST: _pay_interest,
    Stage.AUCTION: _collect_bank_auction,
    Stage.ACTIONS: _take_actions,
}


def turn_is_over(state: GameState) -> bool:
    turn = state.turn_state
    out_of_actions = turn.actions_used >= C.ACTIONS_PER_TURN
    return turn.ended or (out_of_actions and not ledger.can_repay(state, state.current))


def end_turn(state: GameState) -> None:
    if state.end_triggered:
        finish_game(state)
        return
    state.current = (state.current + 1) % state.num_players
    state.turn += 1
    state.turn_state = TurnState()
    ledger.record(state, TurnStarted, state.current, state.turn)


def finish_game(state: GameState) -> None:
    for auction in list(state.bank.auctions):
        win_auction(state, auction, ask=False)
    state.game_over = True
    ledger.record(state, GameOver)
