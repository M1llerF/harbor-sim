"""The characters' lines: one JSON file per character in voices/, {kind: [lines]}, and what each kind needs.

`python -m harbor_sim.interact.voice_lines [character ...]` checks the files. Adding a line is adding it to
the JSON; adding a kind is adding it to KINDS (and to every character's file).

Placeholders: {amount} dollars without the sign (write "${amount}"), {other} the character spoken to,
{third} somebody else at the table, {color} a cargo colour (white, green, red, blue or yellow). A human
player is called "captain", so {other} and {third} must also read well as "captain".

THE STYLE: a 1990s video game, written at 2 a.m. by developers having the time of their lives. Corny, cringe,
and completely sincere: nobody at this table knows they are being funny.
- Shipping puns that should be illegal. Commit to them ("You just got CONTAINED!", "Ship happens.").
- One-liners fit for a bad action hero, villain speeches about small amounts of money, heroic vows over a box.
- SUDDEN emphasis on one word. Now and then an exclamation too many. Dramatic pauses... like this.
- Boasts, catchphrases, nicknames, laughs written out ("Mwa ha ha!"), narrating yourself, wild overreaction.
- A wink at being in a game now and then ("Press any key to weep."), never at real games, films or brands.
- Original lines only: no quotes from anything that exists. Never mean, never dated slang as the only joke.
Each character does this in their own way; you must still know who is talking with the name covered."""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import NamedTuple

FOLDER = Path(__file__).resolve().parent / "voices"
CHARACTERS = ("rosa", "duchess", "finn", "pip", "crane")
TOPICS = {
    "sea": "the weather, the tide, the harbor, gulls",
    "money": "being rich, being broke, prices these days",
    "bank": "the Offshore Bank and its auctions",
    "food": "lunch, coffee, what is cooking in the galley",
    "island": "their own islands and what they pile up there",
    "past": "old times, old voyages, old grudges",
    "dock": "lying moored side by side at the same dock right now",
}
NEIGHBOURS = "dock"             # the topic kept for ships at the same dock
MAX_LENGTH = 72


class Kind(NamedTuple):
    count: int                  # at least this many lines
    may_use: frozenset          # placeholders its lines may contain
    needs: frozenset            # placeholders every line must contain
    when: str


def _kind(count: int, when: str, may: str = "", needs: str = "") -> Kind:
    return Kind(count, frozenset(may.split()) | frozenset(needs.split()), frozenset(needs.split()), when)


KINDS: dict[str, Kind] = {
    "hello": _kind(3, "The game begins."),
    "claim": _kind(8, "You just placed a sealed bid and say out loud what it is (maybe a lie). Most lines name ${amount}, "
                      "one or two are vague instead.", "amount"),
    "out": _kind(4, "You just placed a sealed bid and say that you bid nothing (maybe a lie)."),
    "bluffed": _kind(5, "The bids are open and yours is not the ${amount} you had named.", "amount"),
    "honest": _kind(4, "The bids are open and yours is exactly the ${amount} you had named.", "amount"),
    "called": _kind(5, "The bids are open: {other} had named ${amount}, and it was a lie. You point it out.", "amount", "other"),
    "pitch": _kind(5, "Your ship reaches the island and you invite bids for your cargo; ${amount} is what you hope for.", "amount"),
    "threat": _kind(5, "You just bid in a Bank auction and say how high you would go: ${amount}.", "amount"),
    "bid_won": _kind(6, "Your sealed bid of ${amount} won the cargo.", "amount"),
    "bid_lost": _kind(6, "Somebody else won the cargo, for ${amount}.", "amount"),
    "sold_rich": _kind(5, "You sold your cargo for a very good ${amount}.", "amount"),
    "sold_poor": _kind(5, "You sold your cargo for a miserable ${amount} (0 to 3 dollars).", "amount"),
    "kept": _kind(4, "The bids for your cargo were too low, so you keep it on your own island."),
    "outbid": _kind(8, "Somebody outbid you at the Bank."),
    "bank_won": _kind(6, "You won an auction at the Bank."),
    "customer": _kind(6, "{other} just bought containers from you.", "other"),
    "built": _kind(4, "You built a factory or a warehouse."),
    "loan": _kind(4, "You had to take out a loan."),
    "waiting": _kind(6, "You ended your turn without doing anything."),
    "suspect": _kind(6, "You tell {other} which cargo colour you suspect is worth the most to them: {color}.", "", "other color"),
    "suspected": _kind(6, "{other} just said they suspect {color} is worth the most to you. You dodge, joke, deny or play "
                          "along. Never settle it.", "other color"),
    "teased": _kind(5, "{other} just teased you by name and you answer. You do not know what was said.", "other"),
    **{f"to_{who}": _kind(3, f"You tease or needle {who} (any time, nothing special has happened). Use the name.")
       for who in CHARACTERS},
    **{f"{topic}_{part}": _kind(count, f"Small talk about {about}: {what}", "other third")
       for topic, about in TOPICS.items()
       for part, count, what in (("open", 2, "you start it, speaking to {other}."),
                                 ("reply", 3, "{other} just brought it up and you answer. You do not know the exact words, "
                                              "so it must fit any opening on this topic."),
                                 ("close", 2, "you started it, {other} answered, and you have the last word. It must fit "
                                              "any answer."))},
}


def kinds_for(character: str) -> dict[str, Kind]:
    return {name: kind for name, kind in KINDS.items() if name != f"to_{character}"}


def load(character: str) -> dict[str, tuple[str, ...]]:
    return {kind: tuple(lines) for kind, lines in json.loads((FOLDER / f"{character}.json").read_text("utf-8")).items()}


def problems(character: str) -> list[str]:
    try:
        lines = load(character)
    except (OSError, ValueError) as error:
        return [f"{character}: {error}"]
    found, wanted = [], kinds_for(character)
    found += [f"{character}: unknown kind {kind!r}" for kind in lines if kind not in wanted]
    seen: dict[str, str] = {}
    for name, kind in wanted.items():
        given = lines.get(name, ())
        if len(given) < kind.count:
            found.append(f"{character}.{name}: {len(given)} lines, needs {kind.count}")
        for line in given:
            used = set(re.findall(r"\{(\w*)\}", line))
            where = f"{character}.{name}: {line!r}"
            if len(line) > MAX_LENGTH:
                found.append(f"{where} has {len(line)} characters, at most {MAX_LENGTH}")
            if not line.isascii() or line != line.strip() or not line:
                found.append(f"{where} must be plain ASCII without spaces around it")
            if used - kind.may_use:
                found.append(f"{where} may not use {sorted(used - kind.may_use)}")
            if kind.needs - used:
                found.append(f"{where} must use {sorted(kind.needs - used)}")
            if "amount" in used and "${amount}" not in line:
                found.append(f"{where}: write ${{amount}}")
            if line in seen:
                found.append(f"{where} is also in {seen[line]}")
            seen[line] = name
    return found


if __name__ == "__main__":
    bad = [problem for who in sys.argv[1:] or CHARACTERS for problem in problems(who)]
    print("\n".join(bad) or "all good")
    sys.exit(bool(bad))
