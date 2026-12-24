"""The tutorial's game: a prepared table, two rivals who follow a plan, and the steps that the player is asked to take.

It is a real game on the real session. `Lesson` sets the table and makes the rivals. `STEPS` is the whole script:
the current step is the first one of the turn on show that fits and is not done, read from the state alone, so a step
that is undone comes back. While a step is on, the session refuses what it does not ask for (`refuses`, `objects`).
How a step looks is gui/tutorial.py's."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Callable, Optional, Union

from ..components import Color, PlayerColor, SCORING_CARDS
from ..decisions import ChooseBid, ChooseDeliveryOutcome
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, EndTurn, FactoryPurchase, HarborPurchase, Move,
                     Produce, Sail)
from ..parley import Act, Message
from ..state import District, GameState, Location, total
from ..zones import ZoneId, ZoneKind, purse
from .flow_run import CardAction

A = CardAction
YOU, PIP, FINN = 0, 1, 2
COLOURS = (PlayerColor.ORANGE, PlayerColor.PINK, PlayerColor.TEAL)
NOTHING: frozenset = frozenset()


# --- the table -----------------------------------------------------------------------------------------
def prepare(state: GameState) -> None:
    """Sets the table of the lesson. White has run out already, and few red ones are left, so that the end comes soon."""
    C = Color
    for seat, (factory, warehouses, harbor, cargo) in enumerate((
            (C.RED, 1, {}, ()), (C.GREEN, 3, {}, (C.YELLOW,)), (C.BLUE, 2, {3: C.YELLOW, 4: C.WHITE}, ()))):
        player = state.players[seat]
        board, player.ship.cargo = player.board, Counter(cargo)
        board.factories, board.warehouses = [factory], warehouses
        for district in (board.factory_district, board.harbor_district):
            fresh = District.empty(district.lots)
            district.lots = fresh.lots
        board.factory_district.lots[2][factory] += 1
        for price, color in harbor.items():
            board.harbor_district.lots[price][color] += 1
    first = next(card for card in SCORING_CARDS if card[0] is C.BLUE)
    others = [card for card in SCORING_CARDS if card is not first]
    for player, card in zip(state.players, (first, *others)):
        player.scoring_card = card
    state.bank.container_lots = [Counter((C.WHITE, C.YELLOW)), Counter((C.GREEN,)), Counter()]
    state.supply.containers = Counter({C.WHITE: 0, C.GREEN: 6, C.RED: 2, C.BLUE: 6, C.YELLOW: 5})
    state.supply.factories = Counter({C.WHITE: 0, C.GREEN: 1, C.RED: 1, C.BLUE: 1, C.YELLOW: 2})
    everywhere = state.containers_everywhere()
    state.container_total = {color: everywhere[color] for color in C}
    state.check_invariants()


# --- the rivals ----------------------------------------------------------------------------------------
def _most(kind: type, seller: Optional[int] = None) -> Callable:
    """The biggest purchase of a kind (from a seller) on offer."""
    def pick(moves: list[Move]) -> Optional[Move]:
        found = [move for move in moves if isinstance(move, kind) and (seller is None or getattr(move, "seller", None) == seller)]
        return max(found, key=lambda move: len(move.bought), default=None)
    return pick


def _to(place: Location, owner: Optional[int] = None) -> Callable:
    """Sails there, and buys all it can."""
    def pick(moves: list[Move]) -> Optional[Move]:
        found = [move for move in moves if isinstance(move, Sail) and move.to is place and move.owner == owner]
        return max(found, key=lambda move: len(move.anchor.bought) if isinstance(move.anchor, HarborPurchase) else 0, default=None)
    return pick


def _make(moves: list[Move]) -> Optional[Move]:
    return next((move for move in moves if isinstance(move, Produce)), None)


PLANS = {2: (_most(FactoryPurchase, YOU),), 3: (_make,), 5: (_to(Location.HARBOR, YOU), _to(Location.OCEAN)), 6: (_make,),
         8: (_to(Location.CONTAINER_ISLAND),)}              # by turn: what the rival does with each action
BIDS = {(YOU, PIP): 4, (YOU, FINN): 6, (PIP, FINN): 1}      # by (whose cargo, bidder)


class Rival:
    """Plays its plan, bids what the lesson needs, and says yes to every offer."""

    def __init__(self, seat: int):
        self.seat = seat
        self.answered: set[int] = set()

    def choose(self, view, moves: list[Move]) -> Move:
        state = view.state
        if isinstance(state.pending, ChooseBid):
            return Bid(min(BIDS.get((state.delivery.deliverer, self.seat), 0), view.me.cash))
        if state.delivery is not None:
            accepting = [move for move in moves if isinstance(move, AcceptBid)]
            return accepting[0] if accepting else Bid(0) if any(isinstance(move, Bid) for move in moves) else moves[0]
        plan, step = PLANS.get(state.turn, ()), state.turn_state.actions_used
        move = plan[step](moves) if step < len(plan) else None
        return move or next((move for move in moves if isinstance(move, EndTurn)), moves[0])

    def talk(self, observation) -> list[Message]:
        offers = [m for m in observation.talk if m.act is Act.OFFER and m.to == self.seat and m.number not in self.answered]
        self.answered |= {offer.number for offer in offers}
        return [Message(self.seat, Act.ACCEPT, offer.speaker, about=offer.number) for offer in offers[-1:]]


# --- the script ----------------------------------------------------------------------------------------
@dataclass(frozen=True)
class Step:
    """`done` ends it. Without one it stands for as long as it fits, or with `reading` until the player goes on.
    `points` names what it is about: an action, a block of the strip, or a function from the state to places."""
    turn: Optional[int]                                     # None: once the game is over
    words: Union[str, Callable]
    done: Optional[Callable] = None
    when: Callable = lambda session: True
    points: Union[CardAction, str, Callable, None] = None
    allows: frozenset = NOTHING
    objects: Callable = lambda move: ""                     # why the step does not want this very move
    reading: bool = False
    confirms: bool = False                                  # it is about the panel that confirms the turn


def _now(session) -> GameState:
    """The state with an open purchase counted as it stands."""
    return session.ahead() or session.state


def _me(session):
    return _now(session).players[YOU]


def _doing(session, *actions: CardAction) -> bool:
    return session.flow is not None and session.flow.flow.action in actions


def _chose(session, field: str) -> bool:
    """Whether that step of the running action is behind the player."""
    return session.flow is not None and field in session.flow.choices


def _lots(kind: ZoneKind, owner: int, prices) -> Callable:
    return lambda state: [ZoneId(kind, owner, price) for price in prices]


def _dock(place: Location, owner: Optional[int] = None) -> Callable:
    return lambda state: [ZoneId(ZoneKind.DOCK, owner, place)]


def _confirm(turn: int, words: str) -> Step:
    return Step(turn, words, confirms=True)


def _build(what: type, no: str) -> Callable:
    return lambda move: "" if isinstance(move, what) else no


def _partner(session) -> Optional[int]:
    """The rival who got your first offer."""
    return next((message.to for message in session.bargains.parley.messages if message.speaker == YOU), None)


def _agreed(seat: int, name: str) -> Step:
    return Step(4, f"{name} said yes. But a deal is only words. Nobody has to keep it, and some rivals lie.",
                when=lambda session: _partner(session) == seat, points=lambda state: [purse(seat)], reading=True)


def _buy(seat: int, what: str, key: int, prices) -> Step:
    """The purchase from the rival who was chosen. Finn's also stands while none is."""
    take = f"Take {what}. Mouse: drag it to a price in your harbor, up to $6. Keys: {key}, then Enter."
    return Step(4, lambda s: take if _chose(s, "seller") else "Whose goods? Click Teal, which is Finn, or press 2.",
                lambda s: total(_harbor(s)) > 0, when=lambda s: seat == FINN or _chose(s, "seller") and s.flow.choices["seller"] == seat,
                points=_lots(ZoneKind.FACTORY_LOT, seat, prices), allows=frozenset({A.FACTORY_PURCHASE}))


def _load(seat: int, take: str, prices) -> Step:
    """The trip to the harbor that was chosen. Finn's also stands while none is."""
    def there(s) -> bool:
        return _doing(s, A.SAIL) and _chose(s, "to")
    return Step(7, lambda s: "Now your ship. Press S, or click SAIL." if not _doing(s, A.SAIL) else take if there(s) else
                "To Finn's harbor: click the water at Teal's quay, or press 3.",
                lambda s: s.state.players[YOU].ship.location is Location.HARBOR and total(s.state.players[YOU].ship.cargo) > 0,
                when=lambda s: seat == FINN or there(s) and s.flow.choices["to"].owner == seat,
                points=_lots(ZoneKind.HARBOR_LOT, seat, prices), allows=frozenset({A.SAIL, A.HARBOR_PURCHASE}),
                objects=lambda move: "" if not isinstance(move, Sail) or move.anchor is not None else
                "Buy at least one container here." if move.to is Location.HARBOR else "Go to a harbor this time, to Finn's at Teal's quay.")


STEPS = (
    Step(1, "Welcome to your harbor, the orange one. Whoever has the most money at the end wins. This short game shows you how.",
         points=lambda state: [purse(YOU)], reading=True),
    Step(1, "How a container makes money: out of a factory, into a harbor store, onto a ship, and to Container Island, where "
            "everyone bids for it. You have two actions a turn.", points=_dock(Location.CONTAINER_ISLAND), reading=True),
    Step(1, "Your factory makes goods. Press M, or click MAKE.", lambda s: _doing(s, A.PRODUCE) or _now(s).turn_state.produced,
         points=A.PRODUCE, allows=frozenset({A.PRODUCE})),
    Step(1, "Now its price. Press 3 and Enter, or drag it to the $3 lot and click Done.", lambda s: _now(s).turn_state.produced,
         points=_lots(ZoneKind.FACTORY_LOT, YOU, (3,)), allows=frozenset({A.PRODUCE})),
    Step(1, lambda s: "Pick a colour: click one, or press 1, 2 or 3." if _doing(s, A.BUILD) else
         "Your factory store is full, 2 of 2. A second factory makes one more colour and has room for 2 more. Press B, or click BUILD, and pick a colour.",
         lambda s: len(_me(s).board.factories) > 1, points=A.BUILD, allows=frozenset({A.BUILD}),
         objects=_build(BuildFactory, "Build a factory this time. The warehouse comes later.")),
    _confirm(1, "That was two actions, so your turn is over. Nothing is final until you confirm it."),
    Step(2, "Pip's turn. Press Space, or click NEXT, to see each move. Pip buys what is in your factory store, and pays you."),
    Step(3, "Old Finn makes goods too. Nobody can buy their own goods, so you all live on each other."),
    Step(4, "You can make deals. Press T until you see Old Finn, or click the name of his company. Then pick a line.",
         lambda s: _partner(s) is not None, points=lambda state: [purse(FINN)]),
    _agreed(PIP, "Pip"), _agreed(FINN, "Old Finn"),
    Step(4, "Now buy goods to sell in your harbor. Press F, or click BUY-F.",
         lambda s: _doing(s, A.FACTORY_PURCHASE) or total(_harbor(s)) > 0, points=A.FACTORY_PURCHASE,
         allows=frozenset({A.FACTORY_PURCHASE})),
    _buy(PIP, "Pip's green one", 2, (2,)), _buy(FINN, "one of Finn's blue ones", 1, (1, 2, 3, 4)),
    Step(4, lambda s: "Now the warehouse: click it, or press 3." if _doing(s, A.BUILD) else
         ("" if s.flow is None else "Keys 2 to 6 change its price. ") + "Your harbor store is full, 1 of 1. Every warehouse has room for 1 more. Press B, or click BUILD, and pick the warehouse.",
         lambda s: _me(s).board.warehouses > 1, points=A.BUILD, allows=frozenset({A.BUILD}),
         objects=_build(BuildWarehouse, "Build a warehouse this time.")),
    _confirm(4, "Buying and building: two actions again. Confirm."),
    Step(5, "Pip sails to your harbor and buys. You bought cheap from a factory and sold for more in the harbor."),
    Step(6, "Finn's harbor has goods for sale as well. You will go there next."),
    _load(PIP, "This is Pip's harbor. Take what he sells aboard. Mouse: click it, then Take. Keys: the number of its price, then Enter.",
          (2, 3, 4, 5, 6)),
    _load(FINN, "Take both his containers aboard. Mouse: click both, then Take 2. Keys: 3, 4, Enter.", (3, 4)),
    Step(7, "From one place to another is two trips: out to sea, then in again. Sail out to sea now: S again.",
         lambda s: _me(s).ship.location is Location.OCEAN and total(_me(s).ship.cargo) > 0, points=A.SAIL,
         allows=frozenset({A.SAIL})),
    _confirm(7, "Your cargo is on its way. Confirm."),
    Step(8, "This is your secret card: what each colour is worth to you at the end, if it is on your part of the island. "
            "Blue $10, yellow $10 or $5, white $6, green $4, red $2.",
         when=lambda s: isinstance(s.state.pending, ChooseBid) and s.human_to_move, points="score", reading=True),
    Step(8, "Pip has brought a cargo. Everyone else makes one secret bid for all of it. Press 4 and Enter, then Enter again to "
            "seal it. Or use + and the buttons.", when=lambda s: isinstance(s.state.pending, ChooseBid) and s.human_to_move,
         points=_dock(Location.CONTAINER_ISLAND), allows=frozenset({A.BID})),
    Step(8, "You had the highest bid. The cargo is on your part of the island now, and counts at the end.",
         when=lambda s: total(s.committed.island[YOU]) > 0, points=lambda state: [ZoneId(ZoneKind.ISLAND, YOU)]),
    Step(8, "Pip sails to Container Island with a cargo. That is where goods turn into big money."),
    Step(9, "Finn's turn. After it you sell your own cargo."),
    Step(10, "Take your cargo to Container Island. Press S, or click SAIL, and choose the island.",
         lambda s: _me(s).ship.location is Location.CONTAINER_ISLAND, points=_dock(Location.CONTAINER_ISLAND),
         allows=frozenset({A.SAIL}),
         objects=lambda move: "" if not isinstance(move, Sail) or move.to is Location.CONTAINER_ISLAND else "To Container Island this time."),
    Step(10, "These are their bids. Take the best one, and the Bank pays you the same again. Or pay that sum yourself, and keep the cargo.",
         when=lambda s: isinstance(s.state.pending, ChooseDeliveryOutcome), allows=frozenset({A.OUTCOME})),
    _confirm(10, "Selling ends your turn. Confirm, and they all make their bids."),
    Step(10, "They make their bids now."),
    Step(11, "Making, buying, shipping, selling: that is the whole game. You need the others, and they need you."),
    Step(12, "The Bank at the top is for later. It auctions goods and money. F1 opens the rules at any time."),
    Step(13, "Here you see how many containers are left. White has run out. When a second colour runs out, the game ends after that turn.",
         points="supply", reading=True),
    Step(13, "Only one red one is left. Make it: M, or MAKE.", lambda s: _now(s).turn_state.produced, points=A.PRODUCE,
         allows=frozenset({A.PRODUCE})),
    Step(13, "You need not use both actions. End your turn: press E, or click END TURN.",
         points=A.END_TURN, allows=frozenset({A.END_TURN})),
    _confirm(13, "Confirm, and the game is over."),
    Step(None, "That was the lesson. Your score: your cash, and your part of the island by your card. But the colour you have most of "
               "there is worth nothing. A real game is longer, and your rivals play to win.",
         points=lambda state: [ZoneId(ZoneKind.ISLAND, YOU)]),
)


def _harbor(session) -> Counter:
    return _me(session).board.harbor_district.contents()


class Lesson:
    """One run through the script, for one session."""

    def __init__(self) -> None:
        self.read: set[int] = set()                         # the numbers of the steps that were read

    prepare = staticmethod(prepare)

    @staticmethod
    def rival(seat: int) -> Rival:
        return Rival(seat)

    def step(self, session, turn: int) -> Optional[Step]:
        """The step for the turn on show."""
        if session.over:
            return STEPS[-1]
        for number, step in enumerate(STEPS):
            if (step.turn == turn and number not in self.read and step.confirms == (session.pending_commit is not None)
                    and step.when(session) and not (step.done and step.done(session))):
                return step
        return None

    def go_on(self, step: Step) -> None:
        self.read.add(STEPS.index(step))

    # --- what the session asks ------------------------------------------------------------------------
    def refuses(self, session, action: CardAction) -> str:
        """Why this action is not wanted now, or nothing."""
        step = self.step(session, session.committed.turn)
        if step is None or action in step.allows:
            return ""
        return "Read this first, then press Space." if step.reading else "Not yet. Do what the box says first."

    def objects(self, session, move: Move) -> str:
        step = self.step(session, session.committed.turn)
        return step.objects(move) if step is not None and session.committed.pending.actor == YOU else ""
