"""The panels behind the company names: an offer of your own, several answers at once, and the pages of a company."""

from harbor_sim.components import Color
from harbor_sim.interact.session import GameConfig
from harbor_sim.moves import EndTurn
from harbor_sim.parley import OPEN, Act, Deed, Message, Span, Term
from harbor_sim.state import Side
from harbor_sim.tests.test_bargains import offer
from harbor_sim.tests.test_gui import Pointer, window     # noqa: F401 (the fixture)
from harbor_sim.zones import purse


def _quiet(app, seed=4):
    """A new game in which the rivals say nothing by themselves."""
    app.start(GameConfig(players=4, human_seat=0, bots=["heuristic"] * 4, seed=seed))
    app._cancel_tick()
    for agent in app.session.agents:
        if agent is not None:
            agent.talk = lambda observation: []
    return app.session


def test_an_offer_to_everyone_by_keys_and_their_answers_in_one_panel(window):              # noqa: F811
    session, key = _quiet(window), lambda name: window.panels.top.key(name)
    window.next_partner()
    for name in ("0", "n", "Up", "e", "Return"):                     # own offer, not outbid me, everyone, offer
        key(name)
    said, talk = session.bargains.parley.messages, session.bargains
    assert [m.to for m in said] == [1, 2, 3] and {m.ask.deed for m in said} == {Deed.YIELD} and {m.give.deed for m in said} == {Deed.OPEN}
    assert window.answers_open
    for seat, number in ((1, 0), (2, 1)):
        talk.say(Message(seat, Act.OFFER, 0, Term(Deed.SELL, Color.RED, Side.FACTORY, 2), Term(Deed.YIELD, seat=0), number), session.committed, 0)
    talk.say(Message(3, Act.DECLINE, 0, about=2), session.committed, 0)
    window.refresh()
    assert window.bubbles.offer is None and len(session.offers()) == 2     # they are in the panel, not over the table as well
    window.panels.top.focus = 0
    key("y")
    assert (said[-1].act, said[-1].to) == (Act.ACCEPT, 1) and window.answers_open
    key("o")                                                          # other terms for the second one, then back to the answers
    assert window.panels.top.title == "Your answer to Teal"
    key("Return")
    assert window.panels.top.title == "Your answer to Teal"           # that was just what Teal had offered
    for name in ("Down", "Down", "Down", "Down", "plus", "Return"):
        key(name)
    assert said[-1].act is Act.OFFER and said[-1].about == 4 and said[-1].give.price == 3 and window.answers_open and not session.offers()


def test_everything_waits_until_an_offer_has_its_answer(window):              # noqa: F811
    """In your own turn no click or key does anything else, and in a rival's turn nobody plays on."""
    session = _quiet(window)
    pointer, key = Pointer(window), lambda name: window._key(type("Event", (), {"keysym": name, "state": 0}))
    session.bargains.say(offer(1, 0), session.committed, 0)
    window.refresh()
    state = session.state
    for name in ("e", "m", "b", "f", "s", "c", "plus", "BackSpace", "space", "Return", "Right"):
        key(name)
    for hot in window.chrome.painter.hot:
        if hot.command not in ("log", "menu", "card"):
            pointer.click(hot.rect.center)
    assert session.state is state and session.turn is None and session.flow is None and "Purple's offer" in window.unanswered
    assert not window.panels.stack and not any(hot.enabled for hot in window.chrome.painter.hot if hot.action is not None)
    key("n")
    assert not window.unanswered and any(hot.enabled for hot in window.chrome.painter.hot if hot.action is not None)

    session.play(EndTurn())
    session.bargains.say(offer(1, 0), session.committed, len(session.log))
    window.refresh()
    window.holding, moves = False, session.moves_played
    for _ in range(5):                                                # neither the clock nor Next goes on
        window._tick()
        window.next()
    assert session.moves_played == moves and window.bubbles.offer is not None and window.after_id is not None
    key("n")
    window._tick()
    assert session.moves_played > moves
    window.own_deals()                                                # it waits for an open panel too
    window.holding, moves = False, session.moves_played
    window._tick()
    assert session.moves_played == moves


def test_common_offers_can_be_made_with_the_keyboard_alone_and_the_table_stays_as_it_is(window):              # noqa: F811
    session = _quiet(window)
    before, said = session.committed.players[0].cash, session.bargains.parley.messages

    def press(names):
        for name in names.split():
            window._key(type("Event", (), {"keysym": name, "state": 0}))
        assert session.committed.players[0].cash == before and session.turn is None and session.flow is None
    for seat in (1, 2):                                               # two red, name your price. Then a boycott of the two others
        window.bargain(seat)
        press("0 s Down 2 Down r Down plus Right Return" if seat == 1 else "0 b b b b Down p p Return")
        assert not window.panels.stack
    red, boycott = said
    assert (red.ask.deed, red.ask.count, red.ask.color, red.ask.price) == (Deed.SELL, 2, Color.RED, OPEN)
    assert boycott.ask.deed is Deed.SHUN and boycott.ask.seats == (1, 3) and boycott.ask.span is Span.TURNS
    window.bargain(3)
    press("plus e space")                                             # nothing on the table behind a panel
    assert session.human_to_move and session.committed.turn == red.turn and len(said) == 2


def test_the_builder_takes_several_values_and_leaves_others_open(window):              # noqa: F811
    session = _quiet(window)
    window.bargain(1)
    window.own_offer()
    panel = window.panels.top

    def click(row, k):
        """The k-th face of a line, by its name."""
        spots = [hot for hot in panel.hot if hot.name == row]
        panel.click(*spots[k].rect.center)
    click("ask", 1)                                                   # sell me
    click("ask count", 1)
    click("ask color", 2)
    click("ask color", 3)
    click("ask price open", 0)
    panel.key("Return")
    ask = session.bargains.parley.messages[-1].ask
    assert ask.count == 2 and set(ask.colors) == {Color.RED, Color.BLUE} and ask.price is OPEN and not window.panels.stack
    window.bargain(2)
    window.own_offer()
    panel = window.panels.top
    click("ask", 0)                                                   # make me an offer
    click("In return I", 0)
    click("give", 9)                                                  # boycott
    click("give seat", 0)
    click("give seat", 1)
    assert not any(hot.name == "give time" for hot in panel.hot)      # there is only one
    panel.key("Return")
    give = session.bargains.parley.messages[-1].give
    assert give.deed is Deed.SHUN and give.seats == (1, 3) and give.span is Span.TURNS


def test_the_pages_of_a_company_show_deals_numbers_and_what_was_said(window):              # noqa: F811
    session, pointer = _quiet(window), Pointer(window)
    talk = session.bargains
    talk.say(offer(0, 1), session.committed, 0)
    talk.say(Message(1, Act.ACCEPT, 0, about=0), session.committed, 0)
    talk.say(Message(2, Act.CLAIM, give=Term(Deed.LOVES, Color.RED, seat=1)), session.committed, 0)
    window.refresh()

    def words() -> str:
        rows = window.panels.top.shown
        return " ".join(str(getattr(row, name, "")) for row in rows for name in ("text", "words", "notes", "lines", "rows"))
    pointer.click(window.scene.rect_of(purse(0), window.drawn_state).center)
    panel = window.panels.top
    assert panel.tab == "now" and "Agreed, still to do" in words() and "You: once Purple has done its part, buy red at $2" in words()
    panel.key("Tab")
    assert "No deal of yours has ended yet" in words()
    panel.open_page("said")
    panel.refresh()
    assert "To Orange: Yes, to: Sell me red" in words() and "Purple loves red" in words()
    window.keys.key(type("Event", (), {"keysym": "d", "state": 0}))       # closes it again
    assert window.panels.top is None
    window.bargain(1)
    window.panels.top.open_page("profile")
    window.panels.top.refresh()
    assert "hearsay" in words() and "Deals made" in words()


def test_whoever_is_asked_can_pick_the_company_of_a_boycott(window):              # noqa: F811
    session = _quiet(window)
    talk, said = session.bargains, session.bargains.parley.messages
    window.bargain(2)
    window.own_offer()
    panel = window.panels.top

    def click(row, k):
        panel.click(*[hot for hot in panel.hot if hot.name == row][k].rect.center)
    click("ask", 9)
    click("ask seat", 0)
    assert not [hot for hot in panel.hot if hot.name == "ask either"]     # with one company there is nothing to pick
    click("ask seat", 1)
    click("ask either", 1)
    click("In return I", 0)
    click("give", 8)                                                  # not outbid you
    panel.key("Return")
    assert said[-1].ask.either and said[-1].ask.seats == (1, 3)
    talk.say(Message(2, Act.ACCEPT, 0, about=0, pick=3), session.committed, 0)
    assert talk.running[-1].offer.ask == Term(Deed.SHUN, seat=3)
    talk.say(Message(1, Act.OFFER, 0, Term(Deed.SHUN, seat=(2, 3), either=True), Term(Deed.YIELD, seat=0)), session.committed, 0)
    window.refresh()
    assert [key for _, key, _ in window.answers(said[-1])] == ["Y", "U", "N", "O"]
    window.keys.key(type("Event", (), {"keysym": "u", "state": 0}))
    assert (said[-1].act, said[-1].pick) == (Act.ACCEPT, 3) and talk.running[-1].offer.ask.seat == 3
    assert "Yes, " in session.past.threads[-1].lines[1].words
