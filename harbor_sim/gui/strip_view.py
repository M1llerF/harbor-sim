"""What the control strip shows: the session's current view, told to a StripPainter block by block."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional

from .. import components as C
from ..decisions import ChooseAction
from ..interact.describe import money
from ..interact.flow_run import Choose
from ..interact.recap import Goods, Who
from ..state import GameState, Location, Stage
from .offers import menu_label
from .room import adds
from .strip_painter import BLOCKS, BUTTON_GAP, CONTEXT, FLOW_TITLE, FLOW_X, TOOLBAR, A, StripPainter, fits

FLOW_ROOM = FLOW_X[1] - FLOW_X[0] - 36            # the flow bar's room for buttons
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
    ahead = session.ahead()                      # a purchase under way counts as the action it will be
    turn = (state if ahead is None else ahead).turn_state
    stage = state.turn_state.stage
    actions_left = C.ACTIONS_PER_TURN - turn.actions_used if stage is Stage.ACTIONS else C.ACTIONS_PER_TURN
    if ahead is not None and ahead.turn != state.turn:
        actions_left = 0
    recap = app.recap
    if session.pending_commit:                   # still the turn that is to be confirmed, not the next one
        done = session.turn.checkpoint
        p.turn(done.players[session.human].color.value, done.turn, STAGE_STEP[Stage.ACTIONS], 0, named=session.shared)
    elif recap is not None:
        p.rival(state.players[recap.seat].color.value, f"turn {recap.turn}")
    elif session.shared and not session.over and human != state.current:         # an answer in somebody else's turn
        p.rival(state.players[human].color.value, "answers")
    else:
        p.turn(current.color.value if current else "orange", state.turn, STAGE_STEP.get(stage, 3), actions_left,
               named=session.shared)
    _middle(p, app, state)
    supply = state.supply
    p.supply(supply.containers, supply.factories, supply.warehouses, supply.loan_cards)
    if session.card_covered:
        p.covered_card(state.players[human].color.value)
    elif human is not None:
        p.score([c.value for c in session.state.players[human].scoring_card], turns=session.shared and not session.over)
    else:
        x0, x1 = BLOCKS["score"]
        p.raised(x0, 2, x1, 26, "asphalt", "ink")
    open_turn = (session.turn is not None or session.flow is not None) and not app.must_answer
    can_end = (session.human_to_move and not session.pending_commit and (session.flow is None or ahead is not None)
               and isinstance(session.state.pending, ChooseAction) and app.beginning is None)
    waits = app.unanswered
    if app.watching:
        p.next(ready=app.holding and not app.unanswered)
    else:
        p.end(can_undo=open_turn and not session.pending_commit and not waits, can_end=can_end and not waits,
              why=waits or "Your turn has just begun." if app.beginning is not None else
              "Finish what you have begun first, or press Cancel." if session.flow is not None else "Your turn is over.")
    p.menu(log_open)
    if app.keys.tool is not None:
        p.focus(app.keys.tool)


def _middle(p: StripPainter, app, state: GameState) -> None:
    """The toolbar (and context), the flow bar, or what others are doing."""
    session = app.session
    if session.pending_commit:                    # (also when it ends the game: no totals before it is final)
        p.status("Is this right? Confirm your turn above.", colour="yellow")
        return
    if session.over:
        p.status(*game_over_lines(session))
        return
    if app.watching:
        recap = app.recap
        steps, name = list(recap.steps), state.players[recap.seat].color.value.title()
        sealed = set(session.sealed_bidders())
        if state.delivery is not None and sealed and not app.holding:
            steps.append(_Note(state.current, ("sealed bids:", *(Who(seat) for seat in sorted(sealed)))))
        elif state.delivery is not None and state.delivery.runoff and not app.holding:
            steps.append(_Note(state.current, (*(Who(seat) for seat in state.delivery.candidates), "tied and add to their bids")))
        p.recap(steps, state.players, f"{name} does nothing this turn." if app.holding else "The game waits for your answer." if app.unanswered else f"{name} is thinking...",
                fresh=app.fresh if app.holding else max(0, len(recap.steps) - 1))
        return
    if session.handing is not None:
        p.status(f"{session.names[session.handing]}, take the controls.", colour="yellow")
        return
    flow = session.flow
    if flow is not None and not app.buying_on:
        _flow_bar(p, app, flow)
        return
    if not isinstance(session.state.pending, ChooseAction):
        entries = session.catalog().entries()
        buttons = [(menu_label(e), "on", "entry", e, menu_label(e)) for e in entries]
        if not fits([b[0] for b in buttons], FLOW_ROOM):
            buttons = [("Choose", "go", "entries", entries, "Choose an answer")]
        p.flow("price", "YOU", session.status(), (), state.players, buttons)
        return
    by_action = session.catalog_ahead().by_action()
    states, reasons = {}, {}
    for action, _, _ in TOOLBAR:
        found = by_action.get(action)
        states[action] = "on" if found is not None and found.available and not app.unanswered else "off"
        reasons[action] = app.unanswered or found.reason if found is not None else "You cannot do that now."
    if states[A.SAIL] == "on" and session.state.players[session.human].ship.location is not Location.OCEAN:
        reasons[A.SAIL] = "Sail out to the open sea (S). A harbor, the Bank or Container Island takes a second sail."
    p.toolbar(states, reasons, going_on=flow.flow.action if flow is not None else None)
    chips = [(action, label, colour, None) for action, label, colour in CONTEXT
             if by_action.get(action) is not None and by_action[action].available and not app.unanswered]
    if len(chips) > 2:                       # LOAN and REPAY share a chip, its menu offers both
        chips = [(A.TAKE_LOAN, "LOAN", "yellow", (A.TAKE_LOAN, A.REPAY_LOAN)), chips[-1]]
    p.context(chips)


def _flow_bar(p: StripPainter, app, flow) -> None:
    title, icon = FLOW_TITLE.get(flow.flow.action, (flow.flow.action.value.upper()[:5], "price"))
    extra = list(revealed_bids(flow.view.state, set(app.session.sealed_bidders())))
    picked = app.picked_text()
    if app.bidding_containers:
        extra += app.bid_words()
    elif picked:
        extra.append(picked)
    elif flow.draft.cost:
        extra.append(f"cost ${flow.draft.cost}")
    step = flow.step
    if flow.flow.action is A.BUILD and isinstance(step, Choose) and (values := list(flow.options())):
        extra.append(adds(values[min(app.keys.option, len(values) - 1)]))
    buttons = []
    done = app.done_words
    fixed = ([done] if not isinstance(step, Choose) else []) + (["Back"] if flow._history else []) + ["Cancel"]
    if isinstance(step, Choose):
        buttons += _choices(p, app, flow, FLOW_ROOM - sum(p.button_width(label) + BUTTON_GAP for label in fixed))
    if done in fixed:
        buttons.append((done, "go", "done", None, f"{done} (Enter)"))
    if "Back" in fixed:
        buttons.append(("Back", "on", "back", None, "Back a step (Backspace or Esc)"))
    if app.must_answer:
        buttons.append(("Cancel", "off", "cancel", None, "This needs your answer first."))
    else:
        buttons.append(("Cancel", "on", "cancel", None, "Drop the whole action. Esc goes back a step"))
    if isinstance(step, Choose) and step.field == "sealed":       # last, and not where the amount was set: a second click seals nothing
        buttons = [button for button in buttons if button[2] == "back"] + [button for button in buttons if button[2] == "choose"]
    prompt = flow.describe_step()
    if flow.bid_on:                               # the cargo in pictures
        prompt = flow.prompt
        whose = [Who(flow.view.state.delivery.deliverer)] if flow.view.state.delivery is not None else []
        extra[:0] = [*whose, Goods(tuple(c.value for c in flow.bid_on.elements())), *app.money_words()]
    p.flow(icon, title, prompt, extra, app.drawn_state.players, buttons, app.keys.digits_text())


def _choices(p: StripPainter, app, flow, room: int) -> list[tuple]:
    """The step's options as buttons, in full or in short, or one button for a menu of them."""
    keys, step, options = app.keys, flow.step, flow.options()
    if isinstance(options, range):
        value = int(keys.amount) if keys.amount else options[0]
        less = [("-5", "on", "amount", -5, "5 less (Left)"), ("-", "on", "amount", -1, "Less (Down)")]
        more = [("+", "on", "amount", 1, "More (Up)"), ("+5", "on", "amount", 5, "5 more (Right)")]
        return [*less, (flow.amount_text(value), "go", "choose", value, "Set it (Enter)"), *more]
    options = list(options)
    cursor = min(keys.option, len(options) - 1) if options else 0
    missing = [(word, "off", "missing", why, why) for word, why in flow.missing()]
    room -= sum(p.button_width(word) + BUTTON_GAP for word, *_ in missing)
    lit = cursor if keys.missed is None else None
    full = [step.text(flow, value) for value in options]
    for labels in ([text[:1].upper() + text[1:] for text in full], [flow.short(value) for value in options]):
        if fits(labels, room):
            return [_option(k, labels[k], options[k], full[k], lit) for k in range(len(options))] + missing
    everything = f"All {len(options)}"
    page = page_of(cursor, len(options), lambda a, b: fits([*labels[a:b], everything], room))
    return [*(_option(k, labels[k], options[k], full[k], lit) for k in page),
            (everything, "on", "options", None, "All the options (arrows go on to them)"), *missing]


def _option(k: int, label: str, value, text: str, cursor: Optional[int]) -> tuple:
    chosen = k == cursor
    return label, "go" if chosen else "on", "choose", value, f"{k + 1}: {text}" + (" (Enter)" if chosen else "")


def page_of(cursor: int, count: int, fit: Callable[[int, int], bool]) -> range:
    """The options shown together with the highlighted one, where they do not all fit: page after page of as
    many as `fit` allows."""
    first = 0
    while True:
        last = first + 1
        while last < count and fit(first, last + 1):
            last += 1
        if cursor < last:
            return range(first, last)
        first = last


def game_over_lines(session) -> tuple[str, str]:
    """The strip's lines once the game is over: who won, then everyone's total, best first."""
    names = session.names
    if session.stalled:
        return "Game stopped: it stalled, so nobody wins.", "The final scores are in the menu."
    line = "Game over. Winner: " + " and ".join(names[w] for w in session.winners()) + "."
    totals = sorted(session.scores(), key=lambda s: -s.total)
    return line, "  ".join(f"{names[s.player].split()[0]} {money(s.total)}" for s in totals)


def revealed_bids(state: GameState, sealed: set) -> tuple:
    """A delivery's bids as far as they are shown, highest first, as a recap's parts."""
    delivery = state.delivery
    if delivery is None:
        return ()
    shown: list = []
    for bidder in sorted(delivery.bids, key=lambda b: -delivery.bids[b]):
        if bidder not in delivery.waiting:
            shown += [Who(bidder), f"${delivery.bids[bidder]}"]
        elif bidder in sealed:
            shown += [Who(bidder), "sealed"]
    return tuple(shown)
