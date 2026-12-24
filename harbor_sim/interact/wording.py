"""Offers and claims in plain words, for the menu of offers, the log and the characters' own lines.

A `Term` of parley.py has some plain forms: what is asked for ("Make blue"), what is promised in return ("I buy 2
at $2"), what somebody has to do now ("make blue") and a short name for the deal ("some blue"). A phrase is a tuple of
parts, so that the window can draw a colour as a crate and a price as a dial."""

from __future__ import annotations

from typing import Optional, Sequence, Union

from ..components import Color
from ..parley import BROKEN, KEPT, REFRAINS, Act, Deed, Message, Pact, Term, on_offer, possible
from ..state import GameState, Side

PRICE = "{price}"
COLOR = "{color}"
Part = Union[str, Color, int]        # words, a colour, or a sum of dollars

# {n} is the count with a space, but nothing for one container. {who} is a company, {where} a store.
ASK = {Deed.SELL: "Sell me {n}{color} at {price} from your {where}", Deed.MAKE: "Make {n}{color}",
       Deed.BUY: "Buy my {n}{color} at {price}", Deed.SHIP: "Bring {color} to the island",
       Deed.BID: "Bid {price} on my cargo", Deed.PASS: "Stay out of the Bank", Deed.SHUN: "Buy nothing from {who}",
       Deed.RUSH: "Make {color} to use up the supply", Deed.LOWER: "Ask {price} or less in your {where}", Deed.VISIT: "Visit my harbor",
       Deed.YIELD: "Do not outbid me"}
GIVE = {Deed.SELL: "I sell you {n}{color} at {price}", Deed.MAKE: "I make {n}{color}", Deed.BUY: "I buy {n}{color} at {price}",
        Deed.SHIP: "I bring {color} to the island", Deed.BID: "I bid {price} on yours", Deed.PASS: "I stay out of the Bank",
        Deed.SHUN: "I buy nothing from {who}", Deed.RUSH: "I make {color} to use up the supply",
        Deed.LOWER: "I ask {price} or less in my {where}", Deed.VISIT: "I visit your harbor", Deed.YIELD: "I do not outbid you",
        Deed.LOVES: "I love {color}", Deed.HATES: "I hate {color}", Deed.PURSE: "I can pay {price}",
        Deed.LEADS: "{who} is winning"}
DEAL = {Deed.SELL: "{n}{color} at {price}", Deed.MAKE: "some {color}", Deed.BUY: "a purchase of {n}{color} at {price}",
        Deed.SHIP: "a trip with {color}", Deed.BID: "a bid of {price}", Deed.PASS: "a quiet Bank",
        Deed.SHUN: "a boycott of {who}", Deed.RUSH: "an end to {color}",
        Deed.LOWER: "prices up to {price}", Deed.VISIT: "a visit", Deed.YIELD: "no outbidding"}
WILL = {Deed.SELL: "offer {n}{color} at {price}", Deed.MAKE: "make {n}{color}", Deed.BUY: "buy {n}{color} at {price}",
        Deed.SHIP: "bring {color} to the island", Deed.BID: "bid {price}", Deed.PASS: "stay out of the Bank",
        Deed.SHUN: "buy nothing from {who}", Deed.RUSH: "make {color} to use it up",
        Deed.LOWER: "ask {price} or less in the {where}", Deed.VISIT: "visit {who}'s harbor",
        Deed.YIELD: "not outbid {who}"}         # what somebody has to do now
PART = {**WILL, Deed.SELL: "put {n}{color} at {price} or less in your {where} store", Deed.BUY: "buy {n}{color} at {price} or less",
        Deed.BID: "bid {price} or more when {who} delivers", Deed.PASS: "make no bid at the Bank",
        Deed.LOWER: "ask {price} or less for all in your {where} store", Deed.VISIT: "sail to {who}'s harbor",
        Deed.YIELD: "never bid more than {who}"}      # the same as an instruction to the one who has to do it
BOTH = "Let's both "                   # the same thing asked and promised


def facts(term: Term, companies: Sequence[str]) -> dict[str, str]:
    return {"n": f"{term.count} " if term.count > 1 else "",
            "color": term.color.value if term.color else "", "price": f"${term.price}", "amount": f"${term.price}",
            "who": companies[term.seat] if term.seat is not None else "", "where": term.side.value if term.side else ""}


def parts(pattern: str, term: Term, companies: Sequence[str]) -> list[Part]:
    """The phrase with its colour and its price left as values."""
    said = facts(term, companies)
    found: list[Part] = []
    for k, piece in enumerate(pattern.replace(PRICE, "|$|").replace(COLOR, "|#|").split("|")):
        if piece == "$":
            found.append(term.price)
        elif piece == "#":
            found.append(term.color)
        elif piece:
            found.append(piece.format_map(said))
    return found


def mirrored(ask: Optional[Term], give: Optional[Term]) -> bool:
    """Whether both sides of an offer are one sale, so that saying one of them says it all."""
    return (ask is not None and give is not None and {ask.deed, give.deed} == {Deed.SELL, Deed.BUY}
            and (ask.color, ask.price, ask.count) == (give.color, give.price, give.count))


def phrase(ask: Optional[Term], give: Optional[Term], companies: Sequence[str]) -> list[Part]:
    """An offer or a claim as parts."""
    if ask is None:
        return parts(GIVE[give.deed], give, companies)
    said, (first, last) = parts(ASK[ask.deed], ask, companies), spans(ask, give)
    if give is None or mirrored(ask, give):
        return [*said, *last]
    if give == ask:
        return [BOTH, *parts(WILL[ask.deed], ask, companies), *last]
    return [*said, *first, ", ", *parts(GIVE[give.deed], give, companies), *last]


def spans(ask: Term, give: Optional[Term]) -> tuple[list[str], list[str]]:
    """How long each half of an offer runs, where that is more than one turn. If it is the same for both, the end says it."""
    first, last = ([] if term is None or term.turns < 2 else [f" {'for' if term.deed in REFRAINS else 'within'} {term.turns} turns"]
                   for term in (ask, give))
    return ([], first) if give is None or mirrored(ask, give) or first == last else (first, last)


def words(found: Sequence[Part]) -> str:
    return "".join(part.value if isinstance(part, Color) else f"${part}" if isinstance(part, int) else part for part in found)


def deal(term: Term, companies: Sequence[str]) -> str:
    return DEAL[term.deed].format_map(facts(term, companies))


def will(term: Term, companies: Sequence[str]) -> str:
    return WILL[term.deed].format_map(facts(term, companies))


def store(term: Term, owner: int, state: GameState) -> Side:
    """In which store of the owner the goods of a purchase lie: where they have the price, else where there are any."""
    held = {side: state.players[owner].board.district(side).contents()[term.color] for side in Side}
    sides = sorted(Side, key=lambda side: (on_offer(state, owner, side, term) >= term.count, held[side] >= term.count, side is Side.FACTORY))
    return sides[-1]


def in_store(term: Term, owner: int, side: Side, state: GameState) -> bool:
    return state.players[owner].board.district(side).contents()[term.color] >= term.count


def wares(message: Message, state: GameState) -> Optional[Term]:
    """What the speaker of an offer wants to sell, and in which store, or None. (To make it as well says enough by itself.)"""
    ask, give = message.ask, message.give
    if give is not None and give.deed is Deed.SELL:
        return give
    if ask is None or ask.deed is not Deed.BUY or give is not None and give.deed is Deed.MAKE and give.color is ask.color:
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
    term, left = next(((term, left) for term, who, left in pact.open if who == seat), (None, None))
    if term is None:
        return ""
    what = PART[term.deed].replace("your", whose).format_map(facts(term, companies))
    if term.deed is Deed.BUY:
        side = store(term, term.seat, state)
        what += f" from {companies[term.seat]}'s {f'harbor store, with {whose} ship there' if side is Side.HARBOR else 'factory store'}"
        if left is not None and not in_store(term, term.seat, side, state):
            what += f", once {term.count if term.count > 1 else 'it'} {'are' if term.count > 1 else 'is'} there"
    if left is None:
        other = companies[pact.offer.speaker if seat == pact.offer.to else pact.offer.to]
        return f"once {other} has done its part, {what}."
    if term.deed is Deed.BID:
        return f"{what}."
    keeps = term.deed in REFRAINS
    if left > 1:
        when = f"{'for' if keeps else 'within'} {whose} next {left} turns"
    else:
        this = state.current == seat and state.turn > pact.since
        when = f"{'until' if keeps else 'before'} the end of {'this' if this else f'{whose} next'} turn"
    return f"{what}, {when}."


def fate(doer: str, other: str, term: Term, kind: str, why: str, companies: Sequence[str]) -> str:
    """What became of a promise, as a fact for the log. `why` it came to nothing, if nobody broke it."""
    what = will(term, companies)
    if kind == KEPT:
        return f"{doer} kept a promise to {other}: {what}."
    return f"{doer} did not keep a promise to {other}: {what}." if kind == BROKEN else f"A deal of {doer} and {other} lapsed: {what}, but {why}."


def record(kept: int, broken: int) -> str:
    """How somebody has kept their word so far, or "" before the first promise is due."""
    return ", ".join(f"{n} {what}" for n, what in ((kept, "kept"), (broken, "broken")) if n)


def plain(message: Message, offer: Optional[Message], companies: Sequence[str]) -> str:
    """What a person says at the click of a button. `offer`: the one that an answer is about."""
    if message.act in (Act.ACCEPT, Act.DECLINE):
        return f"Deal, I will {will(offer.ask, companies)}." if message.act is Act.ACCEPT else "No deal."
    return words(phrase(message.ask, message.give, companies)) + "."
