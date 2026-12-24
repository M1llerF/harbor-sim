"""The pages behind the company panels: talk, deals and profile of a rival, and your own deals by what became of them.

What they show comes from the one public history (interact/history.py), so everybody at the table can read the same.
`pages` names the pages of a seat and `rows` fills one. The page Talk is bargaining.py's."""

from __future__ import annotations

from ..interact.history import LET_DOWN, REFUSED, REPLACED, RUNNING, UNANSWERED, WAITING, History, Thread
from ..interact import wording
from ..parley import BROKEN, EXPIRED, KEPT, LAPSED, Act, Deed
from .deal_rows import Entry, Line, Marked
from .panels import Row, Table, Words
from .tools.pixel.art import deal_marks as marks

SIGNS = {WAITING: marks.WAITING, RUNNING: marks.RUNNING, KEPT: marks.KEPT, BROKEN: marks.BROKEN, LET_DOWN: marks.BROKEN,
         EXPIRED: marks.EXPIRED, LAPSED: marks.LAPSED, REFUSED: marks.REFUSED, UNANSWERED: marks.REFUSED,
         REPLACED: marks.REFUSED}
NOW, ENDED, NO_DEAL = (WAITING, RUNNING), (KEPT, BROKEN, LET_DOWN, EXPIRED, LAPSED), (REFUSED, UNANSWERED, REPLACED)
INKS = {KEPT: "green", BROKEN: "orange"}
OWN_LISTS = {"now": NOW, "ended": ENDED, "none": NO_DEAL}
TALL = 210                                        # rows of pixels that a page takes before it scrolls


def heading(status: str, who: str) -> str:
    """The words over all negotiations with this status. `who`: "you", or the company whose panel it is."""
    return {WAITING: "Waits for an answer", RUNNING: "Agreed, still to do", KEPT: f"Kept by {who}", BROKEN: f"Broken by {who}",
            LET_DOWN: "Broken by the other company", EXPIRED: "Time ran out, nobody's fault",
            LAPSED: "It never became possible, nobody's fault", REFUSED: "Turned down", UNANSWERED: "Never answered",
            REPLACED: "Replaced by a later offer"}[status]


# What each side made of its promise. None: it was the other one's turn first, and that never came.
SIDES = {KEPT: "kept {its} promise", BROKEN: "did not keep {its} promise", EXPIRED: "ran out of time", LAPSED: "could not do {its} part",
         None: "had nothing to do any more"}


def verdict(app, thread: Thread) -> str:
    """Who kept a deal that is over and who did not, the same words on every page."""
    me, companies = app.session.human, app.session.companies
    if len(set(thread.fates.values())) < 2 and set(thread.fates) == {*thread.seats} or thread.status == RUNNING:
        return ""
    return ", ".join(f"{'you' if seat == me else companies[seat]} {SIDES[thread.fates.get(seat)].format(its='your' if seat == me else 'its')}"
                     for seat in sorted(thread.seats, key=lambda seat: seat == me)) + "."


def pages(app, seat: int, past: History) -> list[tuple[str, str]]:
    """The pages of a seat, with how many there are to see."""
    def count(name: str, *statuses: str) -> str:
        n = sum(thread.of(seat) in statuses for thread in past.of(seat))
        return f"{name} {n}" if n else name
    claims = len(past.claims_about(seat))
    profile = ("profile", f"Profile {claims}" if claims else "Profile")
    if seat != app.session.human:
        return [("talk", "Talk"), ("deals", count("Deals", *NOW)), profile]
    return [("now", count("Now", *NOW)), ("ended", count("Ended", *ENDED)), ("none", count("No deal", *NO_DEAL)), ("said", "Said"),
            profile]


def rows(app, seat: int, page: str, past: History) -> list[Row]:
    if page == "profile":
        return _profile(app, seat, past)
    if page == "said":
        return said(app, past)
    mine = seat == app.session.human
    lists = OWN_LISTS[page] if mine else NOW + ENDED + NO_DEAL
    found: list[Row] = []
    for status in lists:
        threads = [thread for thread in reversed(past.of(seat)) if thread.of(seat) == status]
        if threads:
            found.append(Words(f"{heading(status, 'you' if mine else app.session.companies[seat])}: {len(threads)}", "yellow", gap=3 if found else 0))
            found += [_entry(app, thread, seat) for thread in threads]
    nothing = {"now": "Nothing is waiting or agreed now. Click a rival's name, or press T, to make an offer.",
               "ended": "No deal of yours has ended yet.", "none": "Nobody has turned anything down yet."}
    return found or [Words(nothing.get(page, "They have not made or heard an offer yet."), "grey1")]


def _colour_of(app):
    return lambda seat: app.session.committed.players[seat].color.value


def _entry(app, thread: Thread, seat: int) -> Row:
    """A negotiation. One that waits for you has its buttons, any other opens to show what was said."""
    session, companies = app.session, app.session.companies
    me = session.human
    if thread.waits_for == me and seat == me and thread.offer in session.offers():
        return app.reply_row(thread.offer)

    def toggle() -> None:
        app.unfolded ^= {thread.number}
    lines = [(f"Turn {line.turn}", line.seat, line.words, INKS.get(line.act, "grey1")) for line in thread.lines]
    if thread.status == UNANSWERED:
        lines.append(("", None, f"{companies[thread.offer.to]} never answered.", "grey2"))
    pact = next((pact for pact in session.bargains.pacts if pact.offer.number == thread.offer.number), None)
    notes = [(f"You: {session.bargains.part(pact, me, session.committed)}", "yellow") if who == me else (f"{companies[who]}: {part}", "grey1")
             for who, part in thread.parts]
    if thread.agreed and (told := verdict(app, thread)):
        notes.append((f"{told[:1].upper()}{told[1:]}", "grey1"))
    if thread.waits_for is not None:
        notes.append((f"{'You have' if thread.waits_for == me else companies[thread.waits_for] + ' has'} to answer.", "grey1"))
    return Entry(SIGNS[thread.of(seat)], (thread.offer.speaker, thread.offer.to), thread.terms, f"{'since ' if thread.of(seat) in NOW else ''}turn {thread.turn}", thread.number in app.unfolded, toggle, lines,
                 _colour_of(app), notes=notes)


# --- everything that was said ------------------------------------------------------------------------
def last_turn(session) -> int:
    """The last turn that whoever is at the controls has finished, or the one that runs now for them."""
    state, players = session.committed, session.config.players
    ago = (state.current - session.human) % players
    return state.turn - (ago or players)


def spoken(app, past: History, since: int = 0, leave_out=lambda thread: False) -> list[tuple[int, int, str, str, tuple]]:
    """What was said and what became of it after a turn, in order: (turn, seat, words, colour, sign). An offer to several is
    one. A claim has the sign that it has on the profile."""
    companies, found, seen, messages = app.session.companies, [], set(), app.session.bargains.parley.messages
    for thread in past.threads:
        if leave_out(thread):
            continue
        for k, line in enumerate(thread.lines):
            if k == 0 and thread.group is not None:
                if thread.group in seen:
                    continue
                seen.add(thread.group)
                to = " and ".join(companies[other.seats[1]] for other in past.threads if other.group == thread.group)
                to = "everyone" if to.count(" and ") == len(companies) - 2 else to
            else:
                to = companies[next(iter({*thread.seats} - {line.seat}))]
            words = line.words if line.number < 0 else f"To {to}: {line.words}"
            if line.act in (Act.ACCEPT.value, Act.DECLINE.value):           # (a yes or a no says to what)
                asked = messages[messages[line.number].about]
                words = f"{words[:-1]}, to: {wording.sentence(asked.ask if asked.ask.deed is not Deed.OPEN else asked.give, None, companies)}"
            found.append((line.turn, line.number if line.number >= 0 else 10 ** 6, line.seat, words, INKS.get(line.act, "white"), ()))
    found += [(claim.turn, 10 ** 5, claim.speaker, claim.words, "white", marks.OWN_WORD if claim.own else marks.HEARSAY) for claim in past.claims]
    return [(turn, *rest) for turn, _, *rest in sorted(found, key=lambda line: line[:2]) if turn > since]


def among_others(app, past: History) -> list[Row]:
    """What was said since the last turn of the one at the controls, without them."""
    session = app.session
    return [Line(turn, seat, words, colour, _colour_of(app), art) for turn, seat, words, colour, art in spoken(
        app, past, last_turn(session), lambda thread: session.human in thread.seats)]


def said(app, past: History) -> list[Row]:
    """All that was said, the latest last, with a line where the last turn of the one at the controls ended."""
    last, found, marked = last_turn(app.session), [], False
    for turn, seat, words, colour, art in spoken(app, past):
        if turn > last and not marked and found:
            found.append(Words("Since your last turn", "yellow", gap=3))
        marked = marked or turn > last
        found.append(Line(turn, seat, words, colour, _colour_of(app), art))
    return found or [Words("Nobody has made an offer or a claim yet.", "grey1")]


# --- what is known about a company -------------------------------------------------------------------
def _profile(app, seat: int, past: History) -> list[Row]:
    companies, counts = app.session.companies, past.counts(seat)
    left = (("Offers made", counts.proposed), ("Said yes", counts.accepted), ("Said no", counts.refused), ("Deals made", counts.made),
            ("Still to do", counts.outstanding))
    right = (("Kept", counts.kept), ("Broken", counts.broken), ("Broken by the other one", counts.let_down), ("Time ran out", counts.expired),
             ("Could not be done", counts.lapsed))
    found: list[Row] = [Words("What everybody could see", "yellow"), Table(
        [[(name, "grey1"), str(n), (other, "grey1"), str(m)] for (name, n), (other, m) in zip(left, right)], space=11)]
    trades = past.trades(seat)
    if trades:
        found += [Words("", gap=-6), Table([[companies[other], str(t.bought), f"${t.paid}", str(t.sold), f"${t.earned}"] for other, t in trades.items()],
                                           ("Trade with", "bought", "for", "sold", "for"))]
    broken = [(line.turn, line.words) for thread in past.of(seat) for line in thread.lines if line.act == BROKEN and line.seat == seat]
    found += [Marked(f"Turn {turn}: {words}", "white", gap=2, art=marks.BROKEN) for turn, words in broken]
    claims = past.claims_about(seat)
    mine = seat == app.session.human
    found.append(Words(f"What was said about {'you' if mine else companies[seat]}", "yellow", gap=5))
    for claim in claims:
        who = "about itself" if claim.own else "hearsay"
        found.append(Marked(f"Turn {claim.turn}, {companies[claim.speaker]} ({who}): \"{claim.words}\"", "white", gap=2,
                            art=marks.OWN_WORD if claim.own else marks.HEARSAY))
        found += [Words(f"For it: {fact}", "grey1", indent=14) for fact in claim.speaks_for]
        found += [Words(f"Against it: {fact}", "grey1", indent=14) for fact in claim.against]
    found.append(Words("Anybody may lie or be wrong." if claims else "Nothing yet.", "grey2", gap=1))
    return found
