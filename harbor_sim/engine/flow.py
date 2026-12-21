from __future__ import annotations

from .. import components as C
from ..decisions import ChooseAction
from ..state import GameState, Stage, TurnState
from .bank import can_repay, settle_interest, win_auction


def advance(state: GameState) -> None:
    while state.pending is None and not state.game_over:
        turn = state.turn_state
        if turn.stage is Stage.INTEREST:
            turn.stage = Stage.AUCTION
            settle_interest(state)
        elif turn.stage is Stage.AUCTION:
            won = next((a for a in state.bank.auctions if a.bidder == state.current), None)
            if won is None:
                turn.stage = Stage.ACTIONS
            else:
                turn.won_bank_auction = True
                win_auction(state, won)
        elif turn_is_over(state):
            end_turn(state)
        else:
            state.pending = ChooseAction(state.current)


def turn_is_over(state: GameState) -> bool:
    turn = state.turn_state
    out_of_actions = turn.actions_used >= C.ACTIONS_PER_TURN
    return turn.ended or (out_of_actions and not can_repay(state.active_player))


def end_turn(state: GameState) -> None:
    if state.end_triggered:
        finish_game(state)
        return
    state.current = (state.current + 1) % state.num_players
    state.turn += 1
    state.turn_state = TurnState()


def finish_game(state: GameState) -> None:
    for auction in list(state.bank.auctions):
        win_auction(state, auction, ask=False)
    state.game_over = True
