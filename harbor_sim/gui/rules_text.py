"""The words of the rules in the window, page by page. How they are drawn is in rules_page.py.

A line is a sentence or two, or a pair: a short name and what there is to say about it. `pictures` names
pictures of rules_page.PICTURES. Every number comes from the constants that the engine plays by."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Union

from .. import components as C
from ..zones import ZoneKind, leftover_value

Line = Union[str, tuple[str, str]]


@dataclass(frozen=True)
class Page:
    tab: str
    title: str
    pictures: tuple[str, ...]
    lines: tuple[Line, ...]


def dollars(amounts) -> str:
    """$4, $5 and $6"""
    *most, last = [f"${amount}" for amount in amounts]
    return f"{', '.join(most)} and {last}" if most else last


FACTORY, HARBOR = C.FACTORY_LOT_PRICES, C.HARBOR_LOT_PRICES
FIRST, _, *REST = C.SCORING_ROW_VALUES
EITHER = f"${C.TWO_VALUE_FULL} or ${C.TWO_VALUE_PARTIAL}"
AT_SEA, IN_HARBOR = leftover_value(ZoneKind.SHIP), leftover_value(ZoneKind.HARBOR_LOT)

PAGES = (
    Page("Goal", "What it is about", ("island", "quay"), (
        "You run a harbor, and so does everyone else at the table. Your factories make containers. A rival buys them "
        "for their harbor, and another one ships them to Container Island and sells them to whoever bids the most.",
        "You can never buy your own goods, so you live on what the others need.",
        ("To win", "Have the most money when the game ends. The containers on your part of the island count as money "
                   "too, and only you know what each colour is worth to you."),
        ("You start", f"With ${C.STARTING_CASH}, one factory with one container for sale, one warehouse, a ship at sea "
                      "and a secret scoring card. The first player is drawn at random."))),
    Page("Turn", "Your turn", ("actions",), (
        ("1 Interest", f"Pay ${C.LOAN_INTEREST} for each loan you have."),
        ("2 Auction", "If you have the highest bid at the Bank, you win that auction now."),
        ("3 Actions", f"Do {C.ACTIONS_PER_TURN} of these: build, make containers, buy from a factory, buy from a "
                      "harbor, sail, change prices, or call the Bank."),
        ("Twice", "You may do the same thing twice. Only making containers and calling the Bank are once a turn."),
        ("Free", "Taking a loan and paying one back do not count as actions."),
        ("Undo", "You can take back what you did until you confirm it."))),
    Page("Make", "Factories and warehouses", ("factories", "lots", "sheds"), (
        ("Factory", f"Each factory makes one colour, and you can have a colour only once. After your first, they cost "
                    f"{dollars(C.FACTORY_TRACK_COSTS[1:])}."),
        ("Warehouse", f"Each warehouse gives your harbor room for {C.HARBOR_STORAGE_PER_WAREHOUSE} more container. "
                      f"After your first, they cost {dollars(C.WAREHOUSE_TRACK_COSTS[1:])}."),
        ("Make", f"Once a turn all your factories work: each makes one container of its colour. You pay "
                 f"${C.UNION_WAGE} in wages to the player on your right."),
        ("Room", f"Your factory store holds {C.FACTORY_STORAGE_PER_FACTORY} containers for each factory you have. If "
                 "there is not enough room, you make only as many as fit."))),
    Page("Trade", "Stores and prices", ("stores",), (
        ("Factory", f"What you make is for sale here, from ${FACTORY[0]} to ${FACTORY[-1]}. Rivals buy it for their "
                    "harbors."),
        ("Harbor", f"What you buy from rivals' factories goes here, for sale from ${HARBOR[0]} to ${HARBOR[-1]}. "
                   "Rivals come by ship to buy it."),
        ("Buy", "In one action, buy as many containers from one rival as you can pay for and have room for. The money "
                "goes to that rival."),
        ("Prices", "You choose the price of every container. When you make or buy some, you may change all the prices in "
                   "the store they go to. At any other time that is an action."))),
    Page("Ships", "Sailing", ("moored",), (
        ("Sail", "Your ship is at sea or at one place. From one place to another takes two actions: out to sea, then "
                 "in again."),
        ("Harbor", f"Arrive at a rival's harbor and you can buy there in the same action. Your ship holds "
                   f"{C.SHIP_CAPACITY} containers."),
        ("Bank", "Arrive at the Bank and you can load what you won there in the same action."),
        ("Island", "Arrive at Container Island with cargo and you sell it. That ends your turn. An empty ship cannot "
                   "go there."),
        ("Stay", "While your ship lies at a harbor or at the Bank, you can buy or load again. That is an action."))),
    Page("Bids", "Selling on the island", ("cargo", "pads"), (
        "When a ship brings its cargo, everyone else makes one secret bid for all of it. You may take loans to "
        "bid more. Then all the bids are shown.",
        ("A tie", "Those who tied for the highest bid can each add to it once, in secret again. If they still tie, the "
                  "seller picks one of them."),
        ("Sell it", "The seller gets the highest bid, and the Bank pays the same again. The cargo goes to the buyer's "
                    "part of the island."),
        ("Keep it", "Or the seller pays the highest bid to the Bank, and the cargo goes to the seller's own part of "
                    "the island."),
        ("The others", "Whoever does not get the cargo gets their bid back."))),
    Page("Bank", "The Off-Shore Bank", ("exchange", "bays"), (
        f"The Bank auctions {C.BANK_LOT_COUNT} lots of containers and {C.BANK_LOT_COUNT} lots of money.",
        ("Call it", "Choose a lot and make a bid. You bid money for containers, and containers from your stores for "
                    "money."),
        ("Outbid", "On their turns, rivals can call the Bank with a higher bid. Then you get yours back."),
        ("Win", "If your bid is still the highest when your next turn starts, the lot is yours. You cannot call the "
                "Bank in that turn."),
        ("Load", "Containers you win wait at the Bank for your ship. Money is yours at once."),
        ("Refill", "Interest and winning bids go into the Bank's lots, and so does what a seller pays to keep a "
                   "cargo."))),
    Page("Loans", "Loans", ("panel",), (
        ("Borrow", f"A loan gives you ${C.LOAN_AMOUNT}. Take one during your turn, or when you bid for a cargo or keep "
                   f"your own. You can have {C.MAX_LOANS}, and there are {C.LOAN_CARDS} for the whole table."),
        ("Interest", f"Each loan costs ${C.LOAN_INTEREST} at the start of each of your turns."),
        ("Pay back", f"Pay ${C.LOAN_AMOUNT} during your turn and the loan is gone."),
        ("No money", "If you cannot pay the interest, you get another loan. If there is none for you, the Bank takes "
                     "one of your containers for each payment you miss, from the island first. The player on your right "
                     "chooses which."),
        ("At the end", f"Each loan you still have costs you ${C.LOAN_END_PENALTY}."))),
    Page("Deals", "Deals with your rivals", ("panel",), (
        ("Talk", "Click a rival's name, or press T. Pick a line, or make your own offer: to one rival, to some or to all."),
        ("Leave open", "You can name several colours, let the others name a price, or ask what they want for it. Then they "
                       "answer with an offer, and you say yes or no."),
        ("Time", "Turns are those of whoever does it, and the first one that counts is their next. A deal can also last until the "
                 "next cargo is sold, or until the game ends."),
        ("Only talk", "Nobody has to keep a deal, and what is said may be a lie. Everybody hears all of it."),
        ("Broken", "A promise is broken if it could be kept and was not. If the time ran out before it was possible, it is nobody's "
                   "fault."),
        ("Look back", "Your own name, or D, shows your deals and all that was said. A rival's name shows theirs."))),
    Page("Score", "The end and the score", ("card", "pad"), (
        ("The end", "When two colours of containers have run out, the game ends after that turn. The highest bids at "
                    "the Bank win."),
        ("Your card", f"It gives each colour on your part of the island a value: ${FIRST} for the first, {EITHER} for "
                      f"the second, then {dollars(REST)}. The second is worth ${C.TWO_VALUE_FULL} only if you have all {len(C.COLORS)} colours there."),
        ("But", f"The colour you have most of there is worth nothing. If some tie for most, that is the {EITHER} colour "
                "if it is one of them, and the cheapest of them if not."),
        ("Leftovers", f"${AT_SEA} for each container on your ship or waiting for you at the Bank, ${IN_HARBOR} for each "
                      "in your harbor store, nothing for those in your factory store."),
        ("Total", "Your cash, the island and the leftovers, less your loans. If the totals tie, the most containers "
                  "in the factory store win."))),
)
