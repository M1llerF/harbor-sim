"""What a seat seems to be up to, summed up from the public record and the open position (the Who's who panel)."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Sequence

from ..events import BidsRevealed
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, FactoryPurchase, HarborPurchase, LoadFromBank,
                     Produce, RaiseBankBid, Reprice, Sail, StartBankAuction)
from ..state import GameState, LotKind, total

RECENT = 3          # turns that `read_rival` looks back
IDLE_CASH = 12      # cash from which sitting still looks like saving up


@dataclass(frozen=True)
class Reading:
    """What a seat seems to be up to: `now` in a few words, `why` from its open position and recent turns,
    `habits` over the whole game."""
    now: str
    why: str
    habits: str


KINDS = {Produce: "make", BuildFactory: "build", BuildWarehouse: "build", FactoryPurchase: "stock", HarborPurchase: "ship",
         Sail: "ship", LoadFromBank: "ship", StartBankAuction: "bank", RaiseBankBid: "bank", Reprice: "price"}
LEANS = {"make": ("Making goods", "produced lately"), "build": ("Expanding", "has been building"),
         "stock": ("Stocking up to resell", "buying from rivals' factories"), "ship": ("Out trading", "sailing around the harbors"),
         "bank": ("Working the Bank", "keeps bidding there"), "price": ("Adjusting prices", "hoping someone buys")}


def read_rival(state: GameState, entries: Sequence, seat: int) -> Reading:
    """`entries` is the public log's; `state` any view of the position."""
    player = state.players[seat]
    turns: dict[int, list] = {}
    bids, won, paid, sold = [], 0, 0, 0
    for entry in entries:
        for event in entry.events:
            if isinstance(event, BidsRevealed) and not event.runoff:
                bids += [amount for who, amount, _ in event.bids if who == seat]
        if isinstance(entry.move, AcceptBid):
            won += entry.move.winner == seat
            sold += entry.actor == seat
        if entry.actor == seat and not isinstance(entry.move, (Bid, AcceptBid, BuyOut)):
            turns.setdefault(entry.turn, []).append(entry.move)
    recent = [move for turn in sorted(turns)[-RECENT:] for move in turns[turn]]
    leans = Counter(KINDS[type(move)] for move in recent if type(move) in KINDS)
    cargo, leading = total(player.ship.cargo), [a for a in state.bank.auctions if a.bidder == seat]
    if cargo:
        now, why = "Carrying cargo", f"{cargo} container{'s' if cargo > 1 else ''} aboard"
        why += f", and {LEANS[leans.most_common(1)[0][0]][1]}" if leans else ", and in no hurry"
    elif leading:
        lot = leading[0]
        now, why = "Fighting for a Bank lot", ("offering $" + str(lot.cash_bid) if lot.kind is LotKind.CONTAINER
                                               else "offering containers for cash")
    elif leans:
        now, why = LEANS[leans.most_common(1)[0][0]]
    elif not turns:
        now, why = "Not started yet", "no turn so far"
    elif player.cash >= IDLE_CASH:
        now, why = "Saving up", f"sitting on ${player.cash}"
    else:
        now, why = "Waiting", f"only ${player.cash} in hand"
    habits = f"Average bid ${sum(bids) / len(bids):.0f}, highest ${max(bids)}; " if bids else "No delivery bids yet; "
    habits += f"won {won} deliver{'y' if won == 1 else 'ies'}, sold {sold}"
    if player.loans:
        habits += f"; {player.loans} loan{'s' if player.loans > 1 else ''}"
    return Reading(now, why, habits + ".")
