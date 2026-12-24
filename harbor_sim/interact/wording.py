"""Offers and claims in plain words, for the menu of offers, the log and the characters' own lines.

A `Term` of parley.py has some plain forms: what is asked for ("Make blue"), what is promised in return ("I buy 2
at $2"), what somebody has to do now ("make blue") and a short name for the deal ("some blue"). A phrase is a tuple of
parts, so that the window can draw a colour as a crate and a price as a dial."""

from __future__ import annotations

from typing import Optional, Sequence, Union

from ..components import Color
from ..parley import Act, Deed, Message, Term

PRICE = "{price}"
COLOR = "{color}"
Part = Union[str, Color, int]        # words, a colour, or a sum of dollars

# {n} is the count with a space, but nothing for one container. {who} is a company, {where} a store.
ASK = {Deed.SELL: "Sell me {n}{color} at {price} from your {where}", Deed.MAKE: "Make {color}",
       Deed.BUY: "Buy my {n}{color} at {price}", Deed.SHIP: "Bring {color} to the island",
       Deed.BID: "Bid {price} on my cargo", Deed.PASS: "Stay out of the Bank", Deed.SHUN: "Buy nothing from {who}",
       Deed.RUSH: "Use up the {color}"}
GIVE = {Deed.SELL: "I sell you {n}{color} at {price}", Deed.MAKE: "I make {color}", Deed.BUY: "I buy {count} at {price}",
        Deed.SHIP: "I ship {color}", Deed.BID: "I bid {price} on yours", Deed.PASS: "I stay out of the Bank",
        Deed.SHUN: "I buy nothing from {who}", Deed.RUSH: "I use up {color}",
        Deed.LOVES: "I love {color}", Deed.HATES: "I hate {color}", Deed.PURSE: "I can pay {price}",
        Deed.LEADS: "{who} is winning"}
DEAL = {Deed.SELL: "{n}{color} at {price}", Deed.MAKE: "some {color}", Deed.BUY: "a sale of {n}{color} at {price}",
        Deed.SHIP: "a trip with {color}", Deed.BID: "a bid of {price}", Deed.PASS: "a quiet Bank",
        Deed.SHUN: "a boycott of {who}", Deed.RUSH: "an end to {color}"}
WILL = {Deed.SELL: "price {n}{color} at {price}", Deed.MAKE: "make {color}", Deed.BUY: "buy {n}{color} at {price}",
        Deed.SHIP: "ship {color} to the island", Deed.BID: "bid {price}", Deed.PASS: "stay out of the Bank",
        Deed.SHUN: "buy nothing from {who}", Deed.RUSH: "use up {color}"}      # what somebody has to do now
BOTH = "Let's both "                   # the same thing asked and promised


def facts(term: Term, companies: Sequence[str]) -> dict[str, str]:
    return {"n": f"{term.count} " if term.count > 1 else "", "count": str(term.count),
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
    said = parts(ASK[ask.deed], ask, companies)
    if give is None or mirrored(ask, give):
        return said
    if give == ask:
        return [BOTH, *parts(WILL[ask.deed], ask, companies)]
    return [*said, ", ", *parts(GIVE[give.deed], give, companies)]


def words(found: Sequence[Part]) -> str:
    return "".join(part.value if isinstance(part, Color) else f"${part}" if isinstance(part, int) else part for part in found)


def deal(term: Term, companies: Sequence[str]) -> str:
    return DEAL[term.deed].format_map(facts(term, companies))


def will(term: Term, companies: Sequence[str]) -> str:
    return WILL[term.deed].format_map(facts(term, companies))


def plain(message: Message, offer: Optional[Message], companies: Sequence[str]) -> str:
    """What a person says at the click of a button. `offer`: the one that an answer is about."""
    if message.act in (Act.ACCEPT, Act.DECLINE):
        return f"Deal, I will {will(offer.ask, companies)}." if message.act is Act.ACCEPT else "No deal."
    return words(phrase(message.ask, message.give, companies)) + "."
