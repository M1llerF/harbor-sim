"""The panel that puts an offer together (interact/own_offer.py): to whom, what they should do and what you do for it.

Of the two halves one is open, with its deeds and only the parts that its deed has. The other is one line, which a click
or the keyboard opens. What takes several values has boxes to tick (choices.py). The sentence at the end always says the
whole offer. By keyboard a line is one place (choices.py): Up and Down go from line to line, Enter makes the offer."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

from ..components import COLORS
from ..interact import wording
from ..interact.own_offer import ALL_OF, CHOICES, ONE_OF, Half, OwnOffer
from ..interact.recap import Who
from ..parley import OPEN, Deed, Pact, Span
from ..state import Side
from .choices import WIDTH, Choose, Fold, InLine, Picture
from .panels import Button, Panel, Row, Words
from .tools.pixel.art.deal_marks import ANY_CRATE, EVERYONE

ANY, ALL = Picture.of(ANY_CRATE), Picture.of(EVERYONE)
SIDES = {Side.FACTORY: "factory", Side.HARBOR: "harbor"}
LABELS = {"count": "How many", "either": "Which", "color": "Colour", "price": "Price", "side": "Store", "seat": "Company", "time": "Time"}
LABEL_W = 48
WHICH = {ONE_OF: "one, they pick", ALL_OF: "all of them"}
OPENS = {"count": "you choose", "price": "name your price"}


@dataclass
class View:
    """What the panel remembers between two paintings: the half that is open, and where the keyboard is among the boxes."""
    open: str = "ask"
    cursor: dict = field(default_factory=dict)
    why: str = ""                                  # why the last choice could not be made
    chosen: set = field(default_factory=set)       # the halves whose deed was chosen by hand


def _times(offer: OwnOffer, them: str) -> str:
    """Whose turns count, from when and until when, for each half that has a time. Whoever comes first is first, and the
    one who has to wait for that says so."""
    found = []
    for duty in Pact(offer.messages()[0], 0).open:
        who, whose = (them, "its") if duty.side == "asked" else ("You", "your")
        time = wording.timing(duty.term, whose, usual=True) if duty.term.deed is not Deed.OPEN else ""
        if time:
            start = "" if time.startswith("once") else "after that, " if found and duty.left is None else "from the deal on, " if duty.term.span in (Span.DELIVERY, Span.END) else ""
            doer = f"{who} {'stay' if who == 'You' else 'stays'} away" if duty.term.deed is Deed.SHUN else who      # (a boycott is easily said the wrong way round)
            found.append(f"{doer}: {start}{time}.")
    return " ".join(found)


def offer_panel(app, offer: OwnOffer, send: Callable[[], object], back: Callable[[], object], place) -> Panel:
    """The panel for one offer. It is painted anew from `offer` after every choice."""
    session, companies = app.session, app.session.companies
    view = View("give" if offer.about is not None and offer.about.ask.is_open else "ask")      # what they left to you
    halves = {"ask": offer.ask, "give": offer.give}
    top = int(offer.about is None)                 # the keyboard's places above the two halves

    def colour_of(seat: int) -> str:
        return session.committed.players[seat].color.value

    def refuse(why: str) -> None:
        view.why = why

    def put(half: Half, part: str, value: Any, several: bool = False) -> None:
        view.why = ""
        (offer.toggle if several else offer.set)(half, part, value)

    def choose(half: Half, deed) -> None:
        view.why = ""
        view.chosen.add("ask" if half is offer.ask else "give")
        offer.choose(half, deed)

    def unfold(name: str) -> None:
        view.why = ""
        view.open, panel.focus = name, top + (name == "give")

    def label(name: str) -> str:
        return "In return I" if name == "give" else f"I want {'them' if len(offer.to) > 1 else companies[offer.to[0]]} to"

    def face(part: str, value) -> Any:
        if value is OPEN:
            return OPENS[part]
        return WHICH[value] if part == "either" else SIDES[value] if part == "side" else (Who(value), companies[value]) if part == "seat" else value if part == "color" else str(value)

    def choice(half: Half, part: str) -> list[Choose]:
        """The faces of one part. What is several has an extra one for all, a price one for leaving it open."""
        options, value, key = offer.options(half, part), half.values[part], f"{view.open} {part}"
        if offer.several(half, part):
            whole = tuple(options)
            faces = [(v, face(part, v)) for v in options] + ([(whole, (ANY, "any"))] if part == "color" else [])
            chosen = value if isinstance(value, tuple) else (value,)
            every = part == "color" and len(chosen) == len(whole)
            return [Choose(key, faces, chosen, lambda v: put(half, part, v, not isinstance(v, tuple)),
                           several=True, cursor=view.cursor, fresh=part == "color" and part not in half.own, lit=lambda v: every if isinstance(v, tuple) else v in chosen and not every)]
        if part == "price":
            sums = [v for v in options if v is not OPEN]
            found = [Choose(key, [(v, str(v)) for v in sums], value, lambda v: put(half, part, v), dial=True, cursor=view.cursor)]
            return found + ([Choose(f"{key} open", [(OPEN, OPENS[part])], value, lambda v: put(half, part, v))] if OPEN in options else [])
        if part == "time":                         # a dial for more than one turn, between the others
            change = lambda v: put(half, part, v)  # noqa: E731
            more = [(v, "") for v in options if v[0] is Span.TURNS and v[1] > 1]
            soon, late = ([(v, wording.time_name(*v)) for v in options if v[1] == 1 and (v[0] in (Span.THIS, Span.TURNS)) == first] for first in (True, False))
            return [Choose(f"{key} soon", soon, value, change)] * bool(soon) + [
                Choose(f"{key} turns", more, value, change, dial=True, cursor=view.cursor, say=lambda v: wording.time_name(*v))] + [
                Choose(f"{key} late", late, value, change)] * bool(late)
        return [Choose(key, [(v, face(part, v)) for v in options], value, lambda v: put(half, part, v))]

    def details(half: Half) -> list[Row]:
        return [InLine(choice(half, part), colour_of, LABELS[part], LABEL_W) for part in half.parts if offer.options(half, part)]

    def opened(name: str) -> list[Row]:
        half = halves[name]
        faces = [(c.deed, getattr(c, name)) for c in CHOICES] + ([(None, "give nothing")] if name == "give" else [])
        deeds = Choose(name, faces, half.deed, lambda deed: choose(half, deed), closed=offer.closed(half), refuse=refuse,
                       fresh=name not in view.chosen)
        same = name == "give" and offer.one_sale
        return [InLine([deeds], colour_of, label(name), over=True), *([Words("The same containers at the same price.", "grey2")] if same else details(half))]

    def folded(name: str) -> Row:
        half = halves[name]
        words = "give nothing" if half.deed is None else getattr(next(c for c in CHOICES if c.deed is half.deed), name)
        found: list = [words]
        for part in half.parts:
            value = half.values[part]
            if part == "color":
                colors = value if isinstance(value, tuple) else (value,)
                found += [ANY] if len(colors) == len(COLORS) else colors
            elif part == "seat":
                whom = [Who(seat) for seat in value] or ["?"]
                found += [piece for seat in whom for piece in ("or", seat)][1:] if half.values["either"] and len(whom) > 1 else whom
            elif part == "price" or part == "count" and value != 1:
                found.append("?" if value is OPEN else f"${value}" if part == "price" else str(value))
        return Fold(label(name), tuple(found), lambda: unfold(name), colour_of)

    def address(value) -> None:
        view.why = ""
        if value is not None:
            offer.address(value)
        elif len(offer.to) == len(offer.rivals):
            offer.only(offer.first)
        else:
            offer.address_all()

    def head() -> list[Row]:
        if offer.about is not None:
            return [Words(f"{companies[offer.to[0]]} said: \"{wording.sentence(offer.about.ask, offer.about.give, companies)}\"", "grey1")]
        faces = [(seat, (Who(seat), companies[seat])) for seat in offer.rivals] + [(None, (ALL, "everyone"))]
        shut = {seat: f"{companies[seat]} cannot be asked now: {why}." for seat, why in offer.busy.items()}
        return [InLine([Choose("to", faces, offer.to, address, several=True, cursor=view.cursor, closed=shut, refuse=refuse,
                               lit=lambda v: len(offer.to) == len(offer.rivals) if v is None else v in offer.to)], colour_of, "To", 16)]

    def rows() -> list[Row]:
        said = wording.sentence(*offer.terms, companies)
        when = _times(offer, "Each" if len(offer.to) > 1 else companies[offer.to[0]])
        wrong = view.why or offer.problem
        return [*head(), *(row for name in halves for row in (opened(name) if view.open == name else [folded(name)])),
                Words(f"\"{said}\"", "yellow", gap=3), *([Words(when, "grey1")] if when else []),
                *([Words(wrong, "orange")] if wrong else [Words(note, "grey2")] if (note := _note()) else [])]

    def _note() -> str:
        """The one thing that matters most before it is sent: who will not hear it, what it replaces, or how the keys work."""
        if offer.unchanged:
            return "This is just what they offer. Change it, or say Yes."
        new = offer.about is None
        if new and offer.busy:
            return " ".join(f"{companies[seat]} will not hear it: {why}." for seat, why in offer.busy.items())
        old = [companies[waiting.to] for waiting in session.bargains.parley.open(session.committed)
               if waiting.speaker == session.human and waiting.to in offer.to and waiting.about is None] if new else []
        if old:
            return f"It replaces your last offer to {' and '.join(old)}."
        if offer.missing:
            return offer.missing
        if new and session.bargains.parley.offers_left(session.human, session.committed) == 1:
            return "This is your last offer in this turn."
        return "Arrows: choose. + and -: the number. Space: tick." if panel.typed else ""
    title = f"Your answer to {companies[offer.to[0]]}" if offer.about is not None else "Your own offer"
    panel = Panel(title, rows, [Button("Offer", send, "Enter", go=True), Button("Back", back, "Esc")],
                  modal=False, popup=True, escape=back, place=place, room=WIDTH)
    panel.focus, panel.typed, panel.passes = top + (view.open == "give"), not app.keys.mouse, frozenset()
    return panel
