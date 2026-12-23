"""What the control strip shows: the session's current view, told to a StripPainter block by block."""

from __future__ import annotations

from dataclasses import dataclass

from .. import components as C
from ..decisions import ChooseAction
from ..interact.flow_run import Choose
from ..interact.recap import Who
from ..state import GameState, Stage
from .aid import menu_label
from .strip_painter import BLOCKS, CONTEXT, FLOW_TITLE, FLOW_X, TOOLBAR, A, StripPainter, fits_width
from .tools.pixel.art.offshore_bank import raised

STAGE_STEP = {Stage.INTEREST: 1, Stage.AUCTION: 2, Stage.ACTIONS: 3}


@dataclass(frozen=True)
class _Note:
    """A line of the recap that is no step of its own (yet)."""
    seat: int
    parts: tuple


def show(p: StripPainter, app, state: GameState, log_open: bool) -> None:
    """Paints the strip for the session's current view."""
    session = app.session
    human = session.human
    current = state.players[state.current] if state.players else None
    stage = state.turn_state.stage
    actions_left = C.ACTIONS_PER_TURN - state.turn_state.actions_used if stage is Stage.ACTIONS else C.ACTIONS_PER_TURN
    recap = app.recap
    if recap is not None:
        p.rival(state.players[recap.seat].color.value, recap.turn)
    else:
        p.turn(current.color.value if current else "orange", state.turn, STAGE_STEP.get(stage, 3), actions_left)
    _middle(p, app, state)
    supply = state.supply
    p.supply(supply.containers, supply.factories, supply.warehouses, supply.loan_cards)
    if human is not None and state.players[human].scoring_card:
        p.score([c.value for c in state.players[human].scoring_card])
    else:
        x0, x1 = BLOCKS["score"]
        raised(p.cv, x0, 2, x1, 24, 26, "asphalt", "ink")
    open_turn = session.turn is not None or session.flow is not None
    can_end = (session.human_to_move and not session.pending_commit and session.flow is None
               and isinstance(session.state.pending, ChooseAction))
    if app.watching:
        p.next(ready=app.holding)
    else:
        p.end(can_undo=open_turn and not session.pending_commit, can_end=can_end)
    p.menu(log_open)


def _middle(p: StripPainter, app, state: GameState) -> None:
    """The toolbar (and context), the flow bar, or what others are doing."""
    session = app.session
    if state.game_over or session.over:
        p.status(None, *game_over_lines(session))
        return
    if session.pending_commit:
        p.status(None, "Confirm your turn in the dialog.", "Enter confirms; Esc undoes the last action.",
                 colour="yellow")
        return
    if app.watching:
        recap = app.recap
        steps, name = list(recap.steps), state.players[recap.seat].color.value.title()
        sealed = set(session.sealed_bidders())
        if state.delivery is not None and sealed and not app.holding:
            steps.append(_Note(state.current, ("sealed bids:", *(Who(seat) for seat in sorted(sealed)))))
        p.recap(steps, state.players, f"{name} does nothing this turn." if app.holding else f"{name} is thinking...",
                fresh=app.fresh if app.holding else max(0, len(recap.steps) - 1))
        return
    flow = session.flow
    catalog = session.catalog()
    if flow is not None:
        _flow_bar(p, app, flow)
        return
    if not isinstance(session.state.pending, ChooseAction):
        entries = catalog.entries()
        buttons = [(menu_label(e), "on", "entry", e, True, menu_label(e)) for e in entries]
        prompt = session.status()
        if not fits_width(p.measure, [b[0] for b in buttons], FLOW_X[1] - FLOW_X[0] - 40):
            buttons = [("CHOOSE", "go", "entries", entries, False, "Choose an answer")]
        p.flow("price", "YOU", prompt, buttons)
        return
    by_action = catalog.by_action()
    states, reasons = {}, {}
    for action, _, _ in TOOLBAR:
        found = by_action.get(action)
        states[action] = "on" if found is not None and found.available else "off"
        reasons[action] = found.reason if found is not None else "not possible now"
    p.toolbar(states, reasons)
    chips = [(action, label, colour, None) for action, label, colour in CONTEXT
             if by_action.get(action) is not None and by_action[action].available]
    if len(chips) > 2:                       # LOAN and REPAY share a chip, its menu offers both
        chips = [(A.TAKE_LOAN, "LOAN", "yellow", (A.TAKE_LOAN, A.REPAY_LOAN)), chips[-1]]
    p.context(chips)


def _flow_bar(p: StripPainter, app, flow) -> None:
    keys = app.keys
    title, icon = FLOW_TITLE.get(flow.flow.action, (flow.flow.action.value.upper()[:5], "price"))
    cost = f"  (cost ${flow.draft.cost})" if flow.draft.cost else ""
    picked = app.picked_text()
    prompt = f"{flow.describe_step()}{cost}" + (f"  ·  {picked}" if picked else "")
    bids = revealed_bids(flow.view.state, set(app.session.sealed_bidders()))
    if bids:
        prompt += "  ·  " + bids
    step = flow.step
    buttons = []
    fixed = ["BACK", "CANCEL"] + (["DONE"] if not isinstance(step, Choose) or step.default else [])
    room = FLOW_X[1] - FLOW_X[0] - 36 - sum(len(label) * 6 + 10 for label in fixed)
    if isinstance(step, Choose):
        options = flow.options()
        if isinstance(options, range):
            value = int(keys.amount) if keys.amount else options[0]
            buttons += [("-", "on", "amount", -1, False, "Less (Down)"),
                        (f"${value}", "go", "choose", value, False, f"Set ${value} (Enter)"),
                        ("+", "on", "amount", 1, False, "More (Up)")]
        else:
            options = list(options)
            cursor = min(keys.option, len(options) - 1) if options else 0
            labels = [step.text(flow, v) for v in options]
            if fits_width(p.measure, labels, room):
                buttons += [(label, "hot" if k == cursor else "on", "choose", value, True, f"{k + 1}: {label}")
                            for k, (label, value) in enumerate(zip(labels, options))]
            else:
                buttons.append(("CHOOSE", "go", "options", None, False, "All the options (or 1-9, arrows, Enter)"))
    if not isinstance(step, Choose) or step.default:
        buttons.append(("DONE", "go" if not isinstance(step, Choose) else "on", "done", None, False,
                        "Done (Enter)"))
    buttons += [("BACK", "on", "back", None, False, "Back a step (Backspace)"),
                ("CANCEL", "on", "cancel", None, False, "Cancel the action (Esc)")]
    p.flow(icon, title, prompt, buttons)


def game_over_lines(session) -> tuple[str, str]:
    """The strip's lines once the game is over: who won, then everyone's total, best first."""
    names = session.names
    if session.stalled:
        return "Game stopped: it stalled, so nobody wins.", "Final scores are in the menu."
    winners = session.winners()
    line = "Game over. Winner: " + " and ".join(names[w] for w in winners) + "."
    totals = sorted(session.scores(), key=lambda s: -s.total)
    return line, "Totals: " + ",  ".join(f"{names[s.player]} ${s.total}" for s in totals) + "  (Final scores in the menu)"


def revealed_bids(state: GameState, sealed: set) -> str:
    """A delivery's bids as far as they are shown: "bids: Pink $15, Teal $12, Purple sealed"."""
    delivery = state.delivery
    if delivery is None:
        return ""
    shown = []
    for bidder in sorted(delivery.bids, key=lambda b: -delivery.bids[b]):
        name = state.players[bidder].color.value.title()
        if bidder not in delivery.waiting:
            shown.append(f"{name} ${delivery.bids[bidder]}")
        elif bidder in sealed:
            shown.append(f"{name} sealed")
    return "bids: " + ", ".join(shown) if shown else ""
