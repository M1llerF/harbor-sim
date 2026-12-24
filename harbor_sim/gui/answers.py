"""The panel that shows several answers and proposals at once: what everybody said to an offer of yours to several, and
the offers to you that wait, each with its own Yes, No and Other terms."""

from __future__ import annotations

from ..interact import wording
from ..parley import Act, Message
from .deal_rows import Reply
from .panels import Button, Panel, Row, Words
from .tools.pixel.art import deal_marks as marks


def chain(messages: list[Message], offer: Message) -> list[Message]:
    """An offer and what was said to it, one after the other."""
    said = [offer]
    while (answer := next((m for m in messages[said[-1].number + 1:] if m.about == said[-1].number), None)) is not None:
        said.append(answer)
    return said


def answers_panel(app, place) -> Panel:
    """It follows the game while it is open. `app.asked` has your last offer to several."""
    session, companies = app.session, app.session.companies

    def colour_of(seat: int) -> str:
        return session.committed.players[seat].color.value

    def reply(offer: Message) -> Reply:
        """Where the talk with one of them stands."""
        me, seat, last = session.human, offer.to, chain(session.bargains.parley.messages, offer)[-1]
        mine = last.speaker == me
        if last.act is Act.OFFER and not mine and last in session.offers():
            return waiting(last)
        later = session.bargains.parley.instead_of(last) if last.act is Act.OFFER else None
        if later is not None:
            return Reply(seat, f"{'Heard' if mine else 'Has made'} a later offer instead: \"{wording.sentence(later.ask, later.give, companies)}\"", (), colour_of, marks.REFUSED, "grey2")
        if last.act is Act.OFFER:
            return Reply(seat, "Has not answered yet." if mine else f"\"{wording.sentence(last.ask, last.give, companies)}\" (too late now)",
                         (), colour_of, marks.WAITING, "grey2")
        if last.act is Act.DECLINE:
            return Reply(seat, "You said no." if mine else session.talk.speech_of(last.number).text, (), colour_of, marks.REFUSED, "grey2")
        pact = next((pact for pact in session.bargains.between(me, seat) if pact.offer.number == last.about), None)
        part = session.bargains.part(pact, me, session.committed) if pact is not None else ""
        return Reply(seat, "Deal." + (f" Your part: {part}" if part else ""), (), colour_of, marks.RUNNING)

    def waiting(offer: Message) -> Reply:
        return app.reply_row(offer)

    def rows() -> list[Row]:
        found: list[Row] = []
        asked = session.bargains.parley.group(app.asked[session.human]) if session.human in app.asked else []
        if asked:
            ask, give = asked[0].ask, asked[0].give
            found = [Words(f"You said: \"{wording.sentence(ask, give, companies)}\"", "yellow", gap=1), *map(reply, asked)]
            if app.not_asked.get(session.human):
                found.append(Words(f"Not asked: {app.not_asked[session.human]}.", "orange"))
        shown = {chain(session.bargains.parley.messages, offer)[-1].number for offer in asked}
        others = [offer for offer in reversed(session.offers()) if offer.number not in shown]
        if others:
            found += [Words("These offers wait for you", "yellow", gap=3), *map(waiting, others)]
        return found or [Words("No offer waits for you now.", "grey1")]
    panel = Panel("Answers", rows, lambda: [Button("Close", panel.close, "Esc")], modal=False, popup=True, place=place, room=250,
                  passes=frozenset({"t", "d", "question"}))
    return panel
