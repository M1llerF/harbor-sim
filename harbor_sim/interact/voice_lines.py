"""The characters' lines: one JSON file per character in voices/, {kind: [lines]}, and what each kind needs.

`python -m harbor_sim.interact.voice_lines [character ...]` checks the files. Adding a line is adding it to
the JSON. Adding a kind is adding it to KINDS, to every character's file and to what `moments` in
table_talk.py finds.

THE STYLE: a player who reads a line must know at once what just happened and how much was involved.
- Say what happened first, in short plain words, with the facts of its placeholders. Then add a few words of
  character: a boast, a complaint, a joke. The joke never replaces the facts.
- Nothing that needs a story, a person or a thing the player cannot see on the table.
- Whatever is about the Bank says so.
- Say what a number is: "I bid $5", "I'll go up to $5", "$5 for 2 red crates".
- Companies go by their color, as everywhere in the window. The human is one of them.
- Any company, amount or cargo must fit: {goods} may be one crate, so no "are", "they" or "them" that depends on it.
- Original lines only, and never mean. Letters, digits and . , ! ? ' : $ only, and a hyphen inside a word.
Each character does this in their own way, and you still know who is talking with the name covered: Rosa is
loud and boasts, the Duchess is polite and proud, Finn wastes no words, Pip is new and excited, and Mr. Crane
talks like a ledger."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Mapping, NamedTuple

FOLDER = Path(__file__).resolve().parent / "voices"
CHARACTERS = ("rosa", "duchess", "finn", "pip", "crane")
MAX_LENGTH = 105                # with every placeholder at its longest
LONGEST = {                     # the placeholders and the longest words each may stand for
    "company": "Orange",        # the speaker's own company
    "other": "Orange",          # the company spoken to or about
    "goods": "2 yellow and 3 white crates",
    "cargo": "Orange's 2 yellow and 3 white crates",       # what a delivery's bids were for
    "thing": "2 yellow and 3 white crates",      # a lot at the Bank, or a building
    "amount": "$10", "bid": "$10", "total": "$20", "cash": "$10",
    "mine": "3 crates", "offer": "4 crates", "price": "3 crates",       # at the Bank: dollars, or crates for cash
    "color": "yellow",
    "place": "Container Island",
    "crates": "2 yellow", "where": "factory", "deal": "a purchase of 2 yellow at $2",      # in deals
    "do": "ask $2 or less in the factory",       # what somebody had promised to do
}


class Kind(NamedTuple):
    count: int                  # at least this many lines
    needs: frozenset            # placeholders every line must contain
    may_use: frozenset          # placeholders its lines may contain
    when: str
    room: int = MAX_LENGTH      # letters at most. An offer and its return share one bubble with its buttons


def _kind(count: int, needs: str, when: str, may: str = "", room: int = MAX_LENGTH) -> Kind:
    return Kind(count, frozenset(needs.split()), frozenset((needs + " " + may).split()), when, room)


ASK, GIVE, ANSWER, OWN_UP = 52, 32, 62, 90  # letters


KINDS: dict[str, Kind] = {
    "hello": _kind(3, "company", "The game begins. You say who you are and which company is yours."),
    "claim": _kind(4, "amount other goods", "You are placing a sealed bid on {other}'s cargo and say what it is (maybe a lie)."),
    "out": _kind(3, "other goods", "You are placing a sealed bid on {other}'s cargo and say it is nothing (maybe a lie).", "amount"),
    "bluffed": _kind(4, "amount bid cargo", "The bids for {cargo} are open: you had named {amount} but bid {bid}, which may be more or less.", "other"),
    "honest": _kind(3, "amount cargo", "The bids for {cargo} are open: you bid exactly the {amount} you had named.", "bid"),
    "called": _kind(4, "other amount bid cargo", "The bids for {cargo} are open: {other} had named {amount} but bid {bid}. You point it out."),
    "pitch": _kind(4, "goods amount", "Your ship reaches the island with {goods}. You ask for bids and hope for {amount}."),
    "threat": _kind(4, "thing amount", "You just bid for {thing} at the Bank and say you would go up to {amount}."),
    "bid_won": _kind(5, "other goods amount", "Your sealed bid of {amount} won {other}'s cargo."),
    "bid_lost": _kind(4, "other goods amount mine", "{other} won {goods} with {amount}. You had bid {mine}."),
    "sold_rich": _kind(4, "other amount total", "{other} bought your cargo for a good {amount}. The Bank pays you as "
                                                "much again, {total} in all.", "goods"),
    "sold_poor": _kind(4, "other amount goods", "{other} bought your cargo for a miserable {amount} (0 to 3 dollars).", "total"),
    "kept": _kind(4, "goods amount", "The best bid for your cargo was {amount}. You pay that to the Bank and keep the cargo."),
    "outbid": _kind(5, "other offer mine", "{other} bid {offer} at the Bank for {thing}, over your {mine}.", "thing"),
    "bank_won": _kind(5, "thing price", "You won {thing} at the Bank with a bid of {price}."),
    "customer": _kind(6, "other goods amount", "{other} just bought {goods} from you for {amount}."),
    "built": _kind(4, "thing amount", "You built {thing} for {amount}."),
    "loan": _kind(3, "amount", "You took a loan of {amount}."),
    "waiting": _kind(4, "", "You ended your turn without doing anything.", "cash"),
    "suspect": _kind(4, "other color goods", "{other} just got {goods}. You say that {color} must be worth the most to them."),
    "suspected": _kind(4, "other color", "{other} just said that {color} is worth the most to you. You dodge, joke or "
                                         "deny. Never settle it.", "goods"),
    "dock_open": _kind(2, "other place", "Your ship lies beside {other}'s at {place}, and nothing else is going on."),
    "dock_reply": _kind(2, "other", "{other} just spoke to you about lying side by side.", "place"),
    # Deals. You speak to one player: ask_ is what you want from them, give_ what you promise in return, right after it.
    "ask_sell": _kind(2, "crates amount where", "They should have {crates} for sale at {amount} in their {where} store.", room=ASK),
    "ask_make": _kind(2, "color", "They should make {color}.", room=ASK),
    "ask_buy": _kind(2, "crates amount", "They should buy {crates} from you at {amount} each.", room=ASK),
    "ask_ship": _kind(2, "color", "They should take {color} to Container Island.", room=ASK),
    "ask_bid": _kind(2, "amount", "They should bid {amount} or more on your cargo.", room=ASK),
    "ask_pass": _kind(2, "", "They should place no bids at the Bank.", room=ASK),
    "ask_shun": _kind(2, "other", "They should buy nothing from {other}.", room=ASK),
    "ask_rush": _kind(2, "color", "They should use up the {color}, to end the game.", room=ASK),
    "ask_lower": _kind(2, "amount where", "They should ask {amount} or less for everything in their {where} store.", room=ASK),
    "ask_visit": _kind(2, "", "They should come to your harbor with their ship.", room=ASK),
    "ask_yield": _kind(2, "", "They should never bid more than you, at the Bank or for a cargo.", room=ASK),
    "give_lower": _kind(1, "amount where", "You ask {amount} or less for everything in your {where} store.", room=GIVE),
    "give_visit": _kind(1, "", "You sail to their harbor.", room=GIVE),
    "give_yield": _kind(1, "", "You never bid more than they do.", room=GIVE),
    "give_sell": _kind(1, "crates amount", "You sell them {crates} at {amount}.", room=GIVE),
    "give_make": _kind(1, "color", "You make {color}.", room=GIVE),
    "give_buy": _kind(1, "crates amount", "You buy {crates} at {amount} each.", room=GIVE),
    "give_ship": _kind(1, "color", "You take {color} to Container Island.", room=GIVE),
    "give_bid": _kind(1, "amount", "You bid {amount} or more on their cargo.", room=GIVE),
    "give_pass": _kind(1, "", "You place no bids at the Bank.", room=GIVE),
    "give_shun": _kind(1, "other", "You buy nothing from {other}.", room=GIVE),
    "give_rush": _kind(1, "color", "You use up {color}.", room=GIVE),
    "ask_open": _kind(2, "", "You have just said what you would do. They should offer you something for it.", room=ASK),
    "give_open": _kind(2, "", "You have just asked for something. They should say what they want for it.", room=ASK),
    # Claims, about yourself or as hearsay about {other}. All of them may be lies.
    "loves": _kind(2, "color", "You say that {color} is worth the most to you (maybe a lie)."),
    "hates": _kind(2, "color", "You say that {color} is worth the least to you (maybe a lie)."),
    "purse": _kind(2, "amount", "You say that you can spend {amount} (maybe a lie)."),
    "leads": _kind(2, "other", "You say that {other} is winning."),
    "cold": _kind(1, "color", "You say that you have no use for {color} now."),
    "poor": _kind(1, "", "You say that you are low on money."),
    "ends": _kind(1, "", "You say that you want to end the game soon."),
    "their_loves": _kind(1, "other color", "You say that {color} is worth the most to {other}."),
    "their_hates": _kind(1, "other color", "You say that {color} is worth the least to {other}."),
    "their_cold": _kind(1, "other color", "You say that {other} has no use for {color} now."),
    "their_poor": _kind(1, "other", "You say that {other} is low on money."),
    "their_ends": _kind(1, "other", "You say that {other} wants to end the game soon."),
    "accept": _kind(3, "do", "You agree, and will {do}. Nobody may take it for a new offer: say yes or deal.", room=ANSWER + 14),
    "decline": _kind(3, "deal", "You refuse {deal}.", room=ANSWER + 4),
    "decline_open": _kind(3, "", "They told you what they would do and asked what you give for it. You offer nothing.", room=ANSWER + 4),
    "decline_yield": _kind(3, "", "You refuse to stay below their bids.", room=ANSWER + 4),
    "counter": _kind(2, "", "You want something else. Your own offer follows at once.", room=18),
    "word_kept": _kind(2, "deal", "You have just done what you had promised: {deal}.", room=ANSWER + 10),
    "word_broke": _kind(5, "do", "You had promised to {do} and decided not to. Own up to it: it was no accident, and never "
                                 "say why more than in general.", room=OWN_UP),
    "word_lapsed": _kind(2, "do", "You had promised to {do}, but it could not be done any more. Nobody is to blame.", room=OWN_UP),
    "wronged": _kind(2, "other do", "{other} had promised you to {do} and did not.", room=OWN_UP),
    "taken": _kind(2, "other crates", "{other} has bought the {crates} that somebody was to buy in a deal of yours. "
                                      "That is allowed, and no promise is broken.", room=ANSWER + 10),
    "noticed": _kind(2, "crates other", "The person at the controls has just bought the {crates} that {other} had promised to you. It is "
                                        "allowed. You say to them that you have noticed, without a threat.", room=OWN_UP),
}


def load(character: str) -> dict[str, tuple[str, ...]]:
    return {kind: tuple(lines) for kind, lines in json.loads((FOLDER / f"{character}.json").read_text("utf-8")).items()}


def fill(line: str, facts: Mapping[str, str]) -> str:
    """The line with its facts, each sentence starting with a capital."""
    return re.sub(r"(^|[.!?] )([a-z])", lambda found: found[1] + found[2].upper(), line.format_map(facts))


def problems(character: str) -> list[str]:
    try:
        lines = load(character)
    except (OSError, ValueError) as error:
        return [f"{character}: {error}"]
    found = [f"{character}: unknown kind {kind!r}" for kind in lines if kind not in KINDS]
    seen: dict[str, str] = {}
    for name, kind in KINDS.items():
        given = lines.get(name, ())
        if len(given) < kind.count:
            found.append(f"{character}.{name}: {len(given)} lines, needs {kind.count}")
        for line in given:
            used = set(re.findall(r"\{(\w*)\}", line))
            where = f"{character}.{name}: {line!r}"
            if used - kind.may_use:
                found.append(f"{where} may not use {sorted(used - kind.may_use)}")
            elif len(fill(line, LONGEST)) > kind.room:
                found.append(f"{where} may grow to {len(fill(line, LONGEST))} characters, at most {kind.room}")
            if kind.needs - used:
                found.append(f"{where} must use {sorted(kind.needs - used)}")
            if not re.fullmatch(r"([A-Za-z0-9 .,!?':$]|\b-\b)+", re.sub(r"\{\w*\}", "x", line)) or line != line.strip():
                found.append(f"{where} may hold only letters, digits, . , ! ? ' : $ and hyphens inside words")
            if line in seen:
                found.append(f"{where} is also in {seen[line]}")
            seen[line] = name
    return found


if __name__ == "__main__":
    bad = [problem for who in sys.argv[1:] or CHARACTERS for problem in problems(who)]
    print("\n".join(bad) or "all good")
    sys.exit(bool(bad))
