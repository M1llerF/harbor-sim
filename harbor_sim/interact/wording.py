"""Offers and claims in plain words, for the menu of offers, the log and the characters' own lines.

A `Term` of parley.py has some plain forms: what is asked for ("Make blue"), what is promised in return ("I buy 2
at $2"), what somebody has to do now ("make blue") and a short name for the deal ("some blue"). A phrase is a tuple of
parts, so that the window can draw a colour as a crate and a price as a dial. Several colours are one part, a tuple.

The words for time (`timing`) always say whose turns count and from when. Only the usual time, the next turn of whoever
does it, goes without saying in a phrase. `part` says it all once there is a deal."""

from __future__ import annotations

from typing import Mapping, Optional, Sequence, Union

from ..components import COLORS, Color
from ..parley import (AWAITED, BROKEN, EXPIRED, KEPT, OPEN, REFRAINS, Act, Deed, Duty, Message, Pact, Span, Term, at_once, held, on_offer,
                      possible, settled, shades)
from ..state import GameState, Side

PRICE = "{price}"
COLOR = "{color}"
Part = Union[str, Color, tuple, int]        # words, a colour, several colours that will all do, or a sum of dollars

# {n} is the count with a space, but nothing for one container. {who} is a company, {where} a store.
ASK = {Deed.SELL: "Sell me {n}{color} at {price} from your {where}", Deed.MAKE: "Make {n}{color}",
       Deed.BUY: "Buy {n}{color} from me at {price}", Deed.SHIP: "Bring {color} to the island",
       Deed.BID: "Bid {price} on my cargo", Deed.PASS: "Stay out of the Bank", Deed.SHUN: "Buy nothing from {who}",
       Deed.RUSH: "Make {color} to use up the supply", Deed.LOWER: "Ask {price} or less in your {where}", Deed.VISIT: "Visit my harbor",
       Deed.YIELD: "Do not outbid me", Deed.OPEN: "What do you give me for it?"}
GIVE = {Deed.SELL: "I sell you {n}{color} at {price}", Deed.MAKE: "I make {n}{color}", Deed.BUY: "I buy {n}{color} at {price}",
        Deed.SHIP: "I bring {color} to the island", Deed.BID: "I bid {price} on yours", Deed.PASS: "I stay out of the Bank",
        Deed.SHUN: "I buy nothing from {who}", Deed.RUSH: "I make {color} to use up the supply",
        Deed.LOWER: "I ask {price} or less in my {where}", Deed.VISIT: "I visit your harbor", Deed.YIELD: "I do not outbid you",
        Deed.OPEN: "What do you want for it?",
        Deed.LOVES: "I love {color}", Deed.HATES: "I hate {color}", Deed.COLD: "I have no use for {color}",
        Deed.PURSE: "I can pay {price}", Deed.POOR: "I am low on money", Deed.ENDS: "I want to end the game soon",
        Deed.LEADS: "{who} is winning"}
ABOUT = {Deed.LOVES: "{who} loves {color}", Deed.HATES: "{who} hates {color}", Deed.COLD: "{who} has no use for {color}",
         Deed.POOR: "{who} is low on money", Deed.ENDS: "{who} wants to end the game soon", Deed.LEADS: "{who} is winning"}
# Without a price, for the other one to name. All others only lose the words for it.
UNPRICED = {ASK[Deed.BID]: "Bid on my cargo", GIVE[Deed.BID]: "I bid on yours",
            ASK[Deed.LOWER]: "Lower the prices in your {where}", GIVE[Deed.LOWER]: "I lower the prices in my {where}"}
PICK_ONE = ", you pick which one"
NAME_IT = {Deed.BID: ", you say how much", Deed.LOWER: ", you say how low"}      # and otherwise the price
DEAL = {Deed.SELL: "{n}{color} at {price}", Deed.MAKE: "some {color}", Deed.BUY: "a purchase of {n}{color} at {price}",
        Deed.SHIP: "a trip with {color}", Deed.BID: "a bid of {price}", Deed.PASS: "a quiet Bank",
        Deed.SHUN: "a boycott of {who}", Deed.RUSH: "an end to {color}",
        Deed.LOWER: "prices up to {price}", Deed.VISIT: "a visit", Deed.YIELD: "no bid over yours", Deed.OPEN: "an offer of mine"}
WILL = {Deed.SELL: "offer {n}{color} at {price}", Deed.MAKE: "make {n}{color}", Deed.BUY: "buy {n}{color} at {price}",
        Deed.SHIP: "bring {color} to the island", Deed.BID: "bid {price}", Deed.PASS: "stay out of the Bank",
        Deed.SHUN: "buy nothing from {who}", Deed.RUSH: "make {color} to use it up",
        Deed.LOWER: "ask {price} or less in the {where}", Deed.VISIT: "visit {who}'s harbor",
        Deed.YIELD: "not outbid {who}", Deed.OPEN: "do whatever is wanted"}         # what somebody has to do now
PART = {**WILL, Deed.SELL: "put {n}{color} at {price} or less in your {where} store", Deed.BUY: "buy {n}{color} at {price} or less",
        Deed.BID: "bid {price} or more when {who} delivers", Deed.PASS: "make no bid at the Bank",
        Deed.LOWER: "ask {price} or less for all in your {where} store", Deed.VISIT: "sail to {who}'s harbor",
        Deed.YIELD: "never bid more than {who}"}      # the same as an instruction to the one who has to do it
SPOKEN = {"you's": "your", "me's": "my", "you delivers": "you deliver", "me delivers": "I deliver"}
DONE = {"you": "you have done your", "me": "I have done my"}
CALLED_OFF = "called it off"
BOTH = "Let's both "                   # the same thing asked and promised
CAN = {"your": "you", "my": "I"}       # who can, by whose turns count
TIME_NAMES = {Span.THIS: "this turn", Span.READY: "once possible", Span.DELIVERY: "until next cargo", Span.END: "until the end"}


def facts(term: Term, companies: Sequence[str]) -> dict[str, str]:
    any_color = len(term.colors) == len(COLORS)
    price = "an open price" if term.price is OPEN else f"${term.price}"
    return {"n": "" if term.count is OPEN or term.count < 2 else f"{term.count} of " if any_color else f"{term.count} ",
            "color": shades(term.colors) if term.colors else "", "price": price, "amount": price,
            "who": "(nobody yet)" if term.seat == () else (" or " if term.either else " and ").join(companies[seat] for seat in term.seats), "where": term.side.value if term.side else ""}


def parts(pattern: str, term: Term, companies: Sequence[str]) -> list[Part]:
    """The phrase with its colours and its price left as values. What the other one is to name is said at the end."""
    if term.price is OPEN:
        pattern = UNPRICED.get(pattern, pattern.replace(f" at {PRICE}", ""))
    said = facts(term, companies)
    found: list[Part] = []
    for piece in pattern.replace(PRICE, "|$|").replace(COLOR, "|#|").split("|"):
        if piece == "$":
            found.append(term.price)
        elif piece == "#":
            found.append(term.color)
        elif piece and (text := piece.format_map(said)):
            found.append(text)
    if term.count is OPEN:
        found.append(", you say how many" + " and at what price" * (term.price is OPEN))
    elif term.price is OPEN:
        found.append(NAME_IT.get(term.deed, ", name your price"))
    elif term.either:
        found.append(PICK_ONE)
    return found


def mirrored(ask: Optional[Term], give: Optional[Term]) -> bool:
    """Whether both sides of an offer are one sale, so that saying one of them says it all."""
    return (ask is not None and give is not None and {ask.deed, give.deed} == {Deed.SELL, Deed.BUY}
            and (ask.color, ask.price, ask.count) == (give.color, give.price, give.count))


def phrase(ask: Optional[Term], give: Optional[Term], companies: Sequence[str]) -> list[Part]:
    """An offer or a claim as parts, without a mark at its end unless that is a question."""
    if ask is None:
        return parts((GIVE if give.seat is None else ABOUT)[give.deed], give, companies)
    first, last = spans(ask, give)
    if ask.deed is Deed.OPEN:
        return _joined(_timed(give, parts(GIVE[give.deed], give, companies), last), ". ", ASK[Deed.OPEN])
    said = parts(ASK[ask.deed], ask, companies)
    if give is None or mirrored(ask, give):
        return _joined(_timed(ask, said, last))
    if give.deed is Deed.OPEN:
        return _joined(_timed(ask, said, first), ". ", GIVE[Deed.OPEN])
    if give == ask:
        return _joined([BOTH], _timed(ask, parts(WILL[ask.deed], ask, companies), last))
    return _joined(_timed(ask, said, first), ", and " if at_once(ask, give) else ", then ", _timed(give, parts(GIVE[give.deed], give, companies), last))


def _timed(term: Term, said: list[Part], time: str) -> list[Part]:
    """A phrase with its time, which comes before what the other one is to name."""
    return [*said[:-1], time, said[-1]] if term.is_open or term.either else [*said, time]


def _joined(*pieces) -> list[Part]:
    return [part for piece in pieces for part in ([piece] if isinstance(piece, str) else piece) if part != ""]


def sentence(ask: Optional[Term], give: Optional[Term], companies: Sequence[str]) -> str:
    """The same in words, with a mark at its end."""
    said = words(phrase(ask, give, companies))
    return said if said.endswith("?") else f"{said}."


def time_name(span: Span, turns: int) -> str:
    """The short name of a time, for something to choose."""
    return TIME_NAMES.get(span) or ("next turn" if turns == 1 else f"next {turns} turns")


def timing(term: Term, whose: str, usual: bool = False) -> str:
    """How long a term runs or may take, in words. `whose`: "your", "my" or "its". That something is to be done in the next turn
    is only said if `usual`, but always how long somebody has to stay away from something."""
    keeps, them = term.deed in REFRAINS, CAN.get(whose, "it")
    if term.span is Span.THIS:
        return "this turn"
    if term.span is Span.DELIVERY:
        return f"{'until' if keeps else 'before'} the next cargo is sold"
    if term.span is Span.END:
        return f"{'until' if keeps else 'before'} the game ends"
    if term.deed is Deed.BID:                      # (the turns of whoever has the cargo)
        return "whenever it comes, until the game ends" if term.span is Span.READY else (
            f"within {'your' if whose == 'its' else 'its'} next {AWAITED} turns" if usual else "")
    if term.span is Span.READY:
        start = f"once {'they are' if term.count is OPEN or term.count > 1 else 'it is'} there" if term.deed is Deed.BUY else f"as soon as {them} can"
        return start + (f", within {whose} next {term.turns} turns from then" if term.turns > 1 else "")
    if term.turns > 1:
        return f"{'for' if keeps else 'within'} {whose} next {term.turns} turns"
    return f"until {whose} next turn ends" if keeps else f"in {whose} next turn" if usual else ""


def spans(ask: Term, give: Optional[Term]) -> tuple[str, str]:
    """The time of each half of an offer, with a space before it. If it is the same for both, the end says it."""
    first, last = (f" {time}" if time else "" for time in (timing(ask, "your"), timing(give, "my") if give is not None else ""))
    if give is None or mirrored(ask, give):
        return "", first
    if ask.span is give.span is Span.TURNS and ask.turns == give.turns == 1 and ask.deed in REFRAINS and give.deed in REFRAINS:
        return "", " until the end of our next turns"
    if ask.span is give.span is Span.TURNS and ask.turns == give.turns > 1 and (ask.deed in REFRAINS) == (give.deed in REFRAINS):
        return "", f" {'for' if ask.deed in REFRAINS else 'within'} {ask.turns} turns each"
    return ("" if first == last else first), last


def words(found: Sequence[Part]) -> str:
    return "".join(shades(part) if isinstance(part, tuple) else part.value if isinstance(part, Color) else f"${part}" if isinstance(part, int)
                   else part for part in found)


def deal(term: Term, companies: Sequence[str]) -> str:
    return DEAL[term.deed].format_map(facts(term, companies))


def will(term: Term, companies: Sequence[str]) -> str:
    return WILL[term.deed].format_map(facts(term, companies))


def store(term: Term, owner: int, state: GameState) -> Side:
    """In which store of the owner the goods of a purchase lie: where they have the price, else where there are any."""
    sides = sorted(Side, key=lambda side: (on_offer(state, owner, side, term) >= term.least, in_store(term, owner, side, state), side is Side.FACTORY))
    return sides[-1]


def in_store(term: Term, owner: int, side: Side, state: GameState) -> bool:
    return held(term, state.players[owner].board.district(side)) >= term.least


def wares(message: Message, state: GameState) -> Optional[Term]:
    """What the speaker of an offer wants to sell, and in which store, or None. (To make it as well says enough by itself.)"""
    ask, give = message.ask, message.give
    if give is not None and give.deed is Deed.SELL:
        return give
    if ask is None or ask.deed is not Deed.BUY or give is not None and give.deed is Deed.MAKE and set(give.colors) & set(ask.colors):
        return None
    return Term(Deed.SELL, ask.color, store(ask, message.speaker, state), ask.price, count=ask.count)


def empty_handed(message: Message, state: GameState) -> bool:
    """Whether an offer sells what its speaker neither has nor can make in one turn."""
    sold = wares(message, state)
    return sold is not None and not in_store(sold, message.speaker, sold.side, state) and (
        sold.side is Side.HARBOR or not possible(sold, message.speaker, state))


def whence(message: Message, state: GameState) -> str:
    """Where the goods are that an offer wants to sell, or "" if it sells none."""
    sold = wares(message, state)
    if sold is None:
        return ""
    if not in_store(sold, message.speaker, sold.side, state):
        return "I do not have it yet."
    return "From my harbor store, so bring your ship." if sold.side is Side.HARBOR else "From my factory store."


def part(pact: Pact, seat: int, state: GameState, companies: Sequence[str], whose: str = "your") -> str:
    """What a player still has to do in a deal, where and until when, or "" if nothing. `whose`: "its" for a rival."""
    duty = next((duty for duty in pact.open if duty.who == seat), None)
    return "".join(_job(pact, duty, state, companies, {seat: whose})) if duty is not None else ""


def expected(offer: Message, me: int, state: GameState, companies: Sequence[str], spoken: bool = False) -> list[str]:
    """What an offer would have each side do and until when, whoever goes first first. `me` is "you", and the other one "I" if
    they are its words (`spoken`). Nothing for a half that is still open."""
    pact, found = Pact(offer, state.turn, state), []
    them = offer.to if offer.speaker == me else offer.speaker
    names = ["you" if seat == me else "me" if spoken and seat == them else name for seat, name in enumerate(companies)]
    for duty in pact.open:
        if not duty.term.is_open and not duty.term.either:
            start, what, when = _job(pact, duty, state, names, {me: "your", them: "my" if spoken else "its"})
            who = "You " if duty.who == me else "I " if spoken else f"{names[them]}: "
            said = who + start + what if who.endswith(": ") else start + (who[0].lower() + who[1:] if start and who != "I " else who) + what
            found.append(said[:1].upper() + said[1:] + when)
    return found


def _job(pact: Pact, duty: Duty, state: GameState, names: Sequence[str], whose: Mapping[int, str]) -> tuple[str, str, str]:
    """What a player has to do, in three pieces: what has to come first, the deed itself, and until when.
    `names` may say "you" and "me", and `whose` says "your", "my" or "its" for the two in the deal."""
    term, mine, start = duty.term, whose.get(duty.who, "its"), ""
    turns = whose.get(term.seat, "its") if term.deed is Deed.BID else mine                 # (a bid waits for a delivery)
    what = PART[term.deed].replace("your", mine).format_map(facts(term, names))
    if term.deed is Deed.BUY:
        side = store(term, term.seat, state)
        what += f" from {names[term.seat]}'s {f'harbor store, with {mine} ship there' if side is Side.HARBOR else 'factory store'}"
        if duty.left is not None and not duty.waits and not in_store(term, term.seat, side, state):
            what += f", once {term.count if term.count > 1 else 'it'} {'are' if term.count > 1 else 'is'} there"
    for wrong, right in SPOKEN.items():
        what = what.replace(wrong, right)
    if duty.left is None:
        other = names[pact.offer.speaker if duty.who == pact.offer.to else pact.offer.to]
        start = f"once {DONE.get(other, f'{other} has done its')} part, "
        when = f"within {turns} next {AWAITED} turns" if term.deed is Deed.BID and term.span is Span.TURNS else timing(term, turns, usual=True)
    else:
        when = _until(duty, turns, state)
    return start, what, f", {when}." if when else "."


def _until(duty: Duty, whose: str, state: GameState) -> str:
    """Until when somebody has to do what is due now, or keep away from something."""
    term, keeps = duty.term, duty.term.deed in REFRAINS
    if term.span is Span.THIS:
        return f"{'until' if keeps else 'before'} this turn ends"
    if not duty.counts or duty.waits:
        return timing(term, whose)
    who = term.seat if term.deed is Deed.BID else duty.who
    if duty.left > 1:
        return f"{'for' if keeps else 'within'} {whose} next {duty.left} turns"
    this = state.current == who and state.turn > duty.since
    now = "from now on " if keeps and state.current == who and not this else ""       # (the rest of a running turn is part of it)
    return f"{now}{'until' if keeps else 'before'} the end of {'this' if this else f'{whose} next'} turn"


def fate(doer: str, other: str, term: Term, kind: str, why: str, companies: Sequence[str]) -> str:
    """What became of a promise, as a fact for the log. `why` it came to nothing, if nobody broke it."""
    what = will(term, companies)
    if why.endswith(CALLED_OFF):
        return f"The deal of {doer} and {other} is off: {what}. {why}."
    if kind == KEPT:
        return f"{doer} kept a promise to {other}: {what}."
    if kind == BROKEN:
        return f"{doer} did not keep a promise to {other}: {what}."
    return f"A deal of {doer} and {other} {'ran out' if kind == EXPIRED else 'could not be kept'}: {what}, but {why}."


def record(kept: int, broken: int) -> str:
    """How somebody has kept their word so far, or "" before the first promise is due."""
    return ", ".join(f"{n} {what}" for n, what in ((kept, "kept"), (broken, "broken")) if n)


def plain(message: Message, offer: Optional[Message], companies: Sequence[str]) -> str:
    """What a person says at the click of a button. `offer`: the one that an answer is about."""
    if message.act in (Act.EXTEND, Act.CANCEL):
        return "Our deal stays, for one more turn." if message.act is Act.EXTEND else "Our deal is off."
    if message.act in (Act.ACCEPT, Act.DECLINE):
        offer = settled(offer, message.pick)
        until = timing(offer.ask, "my")
        return f"Deal, I will {will(offer.ask, companies)}{until and ' ' + until}." if message.act is Act.ACCEPT else "No deal."
    return sentence(message.ask, message.give, companies)
