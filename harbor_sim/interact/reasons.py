"""Why something cannot be done, in a sentence that says what is missing and what would help.

- `action(state, me, action)`: an action of the turn that is not on offer,
- `place(state, me, zone)`: a place on the table where nothing can be done now,
- `drop(state, me, token, src, dst)`: a piece on its way to where it can never go, or not yet,
- `beside(...)`: a container that has no part in the action under way,
- `full(state, me, dst)`: a store or ship without room.
All read only what everybody at the table can see. The rules themselves are the engine's."""

from __future__ import annotations

from collections import Counter
from typing import Callable, Mapping, Optional, Union

from .. import components as C
from ..state import GameState, Location, LotKind, Side, total
from ..zones import Piece, ZoneId, ZoneKind
from .pieces import Token
from .specs import LOT_KIND_OF_ZONE, tray

K = ZoneKind
ROMAN = ("I", "II", "III")
LOT_SIDES = {K.FACTORY_LOT: Side.FACTORY, K.HARBOR_LOT: Side.HARBOR}
YOUR_TURN = "It is not your turn."


def sentence(reason: str) -> str:
    """A reason as it is shown: with a capital and a full stop."""
    reason = reason[:1].upper() + reason[1:]
    return reason if not reason or reason[-1] in ".!?" else reason + "."


def crates(count: int) -> str:
    return f"{count} container{'' if count == 1 else 's'}"


def name(state: GameState, seat: int) -> str:
    return state.players[seat].color.value.title()


def dear(price: int, cash: int, what: str = "it") -> str:
    return f"You cannot afford {what}: ${price}, you have ${cash}."


def lot_name(kind: LotKind, index: int) -> str:
    return f"{'container' if kind is LotKind.CONTAINER else 'cash'} lot {ROMAN[index]}"


# --- room ------------------------------------------------------------------------------------------
def full(state: GameState, me: int, dst: ZoneId, trays: Mapping[ZoneId, Counter] = {}, count: int = 1) -> Optional[str]:
    """Why `count` more containers have no room in the viewer's store or ship, with how full it is, or None."""
    if dst.owner != me:
        return None
    if dst.kind is K.SHIP:
        what, limit = "ship", C.SHIP_CAPACITY
        used, more = limit - state.players[me].ship.space, "Deliver its cargo to Container Island first."
    else:
        side = LOT_SIDES.get(dst.kind, dst.key if dst.kind is K.IN_HAND else None)
        if side not in tuple(Side):
            return None
        board = state.players[me].board
        what, limit = f"{side.value} store", board.limit(side)
        used = board.district(side).used() + sum((+trays.get(tray(me, side), Counter())).values())
        cost = board.next_factory_cost if side is Side.FACTORY else board.next_warehouse_cost
        more = (f"Build a {'factory' if side is Side.FACTORY else 'warehouse'} for more room." if cost is not None else
                "Wait until somebody buys from it.")
        if board.district(side).reserve_tokens:
            more = f"Room for {board.district(side).reserve_tokens} is kept until your Bank auction is over."
    if used + count <= limit:
        return None
    if used >= limit:
        return f"Your {what} is full ({used} of {limit}). {more}"
    return f"Your {what} has room for {limit - used} more, not {count} ({used} of {limit}). {more}"


# --- actions ---------------------------------------------------------------------------------------
def _cheapest(district) -> Optional[int]:
    return min((price for price, held in district.lots.items() if total(held) > 0), default=None)


def _build(state: GameState, me: int) -> str:
    board, cash = state.players[me].board, state.players[me].cash
    costs = [(f"a {what}", cost) for what, cost in (("factory", board.next_factory_cost), ("warehouse", board.next_warehouse_cost))
             if cost is not None]
    if not costs:
        return f"You have built everything: {C.MAX_FACTORIES} factories and {C.MAX_WAREHOUSES} warehouses."
    if all(cost > cash for _, cost in costs):
        return "You cannot afford to build: " + " and ".join(f"{what} costs ${cost}" for what, cost in costs) + f", you have ${cash}."
    return "Nothing that you can afford is left in the supply."


def _for_sale(price: int, cash: int, what: str) -> str:
    return dear(price, cash, what) if price > cash else "Click a container that is for sale to buy it."


def _factory_purchase(state: GameState, me: int) -> str:
    prices = [price for other in state.opponents(me) if (price := _cheapest(state.players[other].board.factory_district)) is not None]
    if not prices:
        return "No rival has containers in a factory store now."
    return _for_sale(min(prices), state.players[me].cash, "the cheapest container")


def _harbor_purchase(state: GameState, me: int) -> str:
    owner = state.players[me].ship.harbor_owner
    price = _cheapest(state.players[owner].board.harbor_district)
    if price is None:
        return f"{name(state, owner)}'s harbor store is empty, so there is nothing to buy."
    return _for_sale(price, state.players[me].cash, "the cheapest container here")


def _outbid(state: GameState, me: int, auction) -> str:
    """Who leads an auction, and what it takes to outbid them."""
    lot, player, need = lot_name(auction.kind, auction.lot), state.players[me], auction.bid_size + 1
    if auction.bidder == me:
        return f"Your own bid leads for {lot}. The lot is yours when your next turn starts, unless somebody outbids you."
    leader = name(state, auction.bidder)
    if auction.kind is LotKind.CONTAINER:
        return f"{leader} leads for {lot} with ${auction.bid_size}. You need ${need} to outbid, you have ${player.cash}."
    have = sum(total(player.board.district(side).contents()) for side in Side)
    return (f"{leader} leads for {lot} with {crates(auction.bid_size)}. You need {need} to outbid, "
            f"you have {have} in your stores.")


def _call_bank(state: GameState, me: int) -> str:
    bank = state.bank
    said = [_outbid(state, me, auction) for auction in bank.auctions]
    if said and bank.auction_tokens == 0:
        only = "There is only one auction at a time." if C.AUCTION_TOKENS[state.num_players] == 1 else "Both auctions are running."
        return " ".join([only, *said])
    return "You have no containers to bid for the Bank's cash, and no money to bid for its containers."


Words = Union[str, Callable[[GameState, int], str]]
Test = Callable[[GameState, int], bool]


def _ship(state: GameState, me: int):
    return state.players[me].ship


A_SHIP = lambda s, me: _ship(s, me).space <= 0, lambda s, me: full(s, me, ZoneId(K.SHIP, me))  # noqa: E731
# By the name of a CardAction: what to look at, in this order, and the words for the first that holds.
ACTIONS: dict[str, tuple[tuple[Test, Words], ...]] = {
    "Build": ((lambda s, me: True, _build),),
    "Produce": ((lambda s, me: s.turn_state.produced, "You have already made goods this turn. You can again in your next turn."),
                (lambda s, me: s.players[me].cash < C.UNION_WAGE,
                 lambda s, me: f"You cannot pay the ${C.UNION_WAGE} wage that making goods costs. A loan would help."),
                (lambda s, me: True, "Making goods now would end the game, which is not allowed in a turn in which you called the Bank.")),
    "Factory Purchase": ((lambda s, me: s.players[me].board.harbor_space <= 0, lambda s, me: full(s, me, ZoneId(K.HARBOR_LOT, me))),
                         (lambda s, me: True, _factory_purchase)),
    "Harbor Purchase": ((lambda s, me: _ship(s, me).location is not Location.HARBOR,
                         "Your ship must be in a rival's harbor to buy there. Sail to one first."),
                        A_SHIP, (lambda s, me: True, _harbor_purchase)),
    "Load": ((lambda s, me: _ship(s, me).location is not Location.BANK,
                           "Your ship must be at the Off-Shore Bank to load. Sail there first."),
                          (lambda s, me: total(s.bank.holding[me]) == 0,
                           "Nothing of yours waits at the Bank. You get containers there by winning a container lot."),
                          A_SHIP),
    "Sail": ((lambda s, me: True, "Your ship cannot sail anywhere now."),),
    "Reprice": ((lambda s, me: True, "You have no containers in your stores to price."),),
    "Call Bank": ((lambda s, me: s.turn_state.called_bank, "You have already called the Bank this turn."),
                  (lambda s, me: s.turn_state.won_bank_auction,
                   "You won a Bank auction as this turn began, so you cannot call the Bank until your next turn."),
                  (lambda s, me: s.end_triggered, "The game is about to end, so the Bank takes no more bids."),
                  (lambda s, me: True, _call_bank)),
    "Request loan": ((lambda s, me: s.players[me].loans >= C.MAX_LOANS, f"You have {C.MAX_LOANS} loans, and nobody may have more."),
                     (lambda s, me: True, "The Bank has no loan cards left.")),
    "Repay loan": ((lambda s, me: s.players[me].loans == 0, "You have no loan to repay."),
                   (lambda s, me: True, lambda s, me: f"You need ${C.LOAN_AMOUNT} to repay a loan, you have ${s.players[me].cash}.")),
}


def action(state: GameState, me: int, name_: str) -> str:
    """Why an action is not on offer, once the engine offers no move for it."""
    if state.turn_state.actions_used >= C.ACTIONS_PER_TURN and name_ not in ("Repay loan", "Request loan"):
        return "Both actions are used. End your turn."
    return next((words(state, me) if callable(words) else words
                 for test, words in ACTIONS.get(name_, ()) if test(state, me)), "You cannot do that now.")


# --- places ----------------------------------------------------------------------------------------
def _own_store(state: GameState, me: int, zone: ZoneId) -> str:
    if zone.kind is K.FACTORY_LOT:
        return ("Your factory store. What your factories make goes here, and rivals buy it from here. "
                + ("" if total(state.players[me].board.factory_district.contents()) else action(state, me, "Produce")))
    return "Your harbor store. What you buy from a rival's factory goes here, and rivals' ships buy it from here."


def _track(state: GameState, me: int, zone: ZoneId) -> str:
    what = "factory" if zone.kind is K.FACTORY_TRACK else "warehouse"
    if zone.owner != me:
        return f"This belongs to {name(state, zone.owner)}. You can only build on your own board."
    board, cash = state.players[me].board, state.players[me].cash
    cost = board.next_factory_cost if what == "factory" else board.next_warehouse_cost
    if cost is None:
        return f"You have all {C.MAX_FACTORIES} factories." if what == "factory" else f"You have all {C.MAX_WAREHOUSES} warehouses."
    return dear(cost, cash, f"another {what}") if cost > cash else action(state, me, "Build")


def _rivals_lot(state: GameState, me: int, zone: ZoneId) -> str:
    side, player = LOT_SIDES[zone.kind], state.players[me]
    owner, held = name(state, zone.owner), state.players[zone.owner].board.district(side).lots.get(zone.key, Counter())
    if side is Side.HARBOR and not (player.ship.location is Location.HARBOR and player.ship.harbor_owner == zone.owner):
        return f"Only ships buy from a harbor store. Sail to {owner}'s harbor to buy here."
    if total(held) == 0:
        return f"{owner} has nothing for sale at ${zone.key} here."
    room = full(state, me, ZoneId(K.HARBOR_LOT, me) if side is Side.FACTORY else ZoneId(K.SHIP, me))
    if room is not None:
        return room
    if zone.key > player.cash:
        return dear(zone.key, player.cash)
    return action(state, me, "Factory Purchase" if side is Side.FACTORY else "Harbor Purchase")


def _bank_lot(state: GameState, me: int, zone: ZoneId) -> str:
    kind, bank, turn = LOT_KIND_OF_ZONE[zone.kind], state.bank, state.turn_state
    auction = bank.auction_on(kind)
    if turn.called_bank or turn.won_bank_auction or state.end_triggered:
        return action(state, me, "Call Bank")
    if auction is not None:
        other = "" if auction.lot == zone.key else sentence(f"{lot_name(kind, auction.lot)} is being auctioned now") + " "
        return other + _outbid(state, me, auction)
    if (total(bank.container_lots[zone.key]) if kind is LotKind.CONTAINER else bank.cash_lots[zone.key]) == 0:
        return "This lot is empty, so there is nothing to bid for."
    if bank.auction_tokens == 0:
        return action(state, me, "Call Bank")
    if kind is LotKind.CASH:
        return "You bid containers from your stores for the Bank's cash, and your stores are empty."
    return "You bid money for the Bank's containers, and you have none."


def _dock(state: GameState, me: int, zone: ZoneId) -> str:
    vessel = _ship(state, me)
    if zone.key is Location.HARBOR and zone.owner == me:
        return "Your ship cannot use your own harbor. Rivals' ships come here to buy from you."
    if (vessel.location, vessel.harbor_owner) == (zone.key, zone.owner):
        return "Your ship is here already."
    if vessel.location is not Location.OCEAN:
        return "Your ship is in port. It has to sail out to the open sea first, which is an action of its own."
    if zone.key is Location.CONTAINER_ISLAND and total(vessel.cargo) == 0:
        return "Your ship is empty. Buy containers in a harbor before you sail to Container Island."
    return action(state, me, "Sail")


def place(state: GameState, me: int, zone: ZoneId) -> str:
    """Why nothing can be done at a place now, or what the place is for."""
    kind, mine = zone.kind, zone.owner == me
    owner = name(state, zone.owner) if zone.owner is not None else ""
    if kind in (K.FACTORY_TRACK, K.WAREHOUSE_TRACK):
        return _track(state, me, zone)
    if kind in LOT_SIDES:
        return _own_store(state, me, zone) if mine else _rivals_lot(state, me, zone)
    if kind in (K.BANK_LOT, K.BANK_CASH):
        return _bank_lot(state, me, zone)
    if kind is K.BANK_BID:
        turn, stores = state.turn_state, [state.players[me].board.district(side) for side in Side]
        if (state.bank.auctions or turn.called_bank or turn.won_bank_auction or state.end_triggered
                or turn.actions_used >= C.ACTIONS_PER_TURN):
            return action(state, me, "Call Bank")
        if not any(total(store.contents()) for store in stores):
            return "You bid containers from your stores for the Bank's cash, and your stores are empty."
        return "Here you bid containers for the Bank's cash. Drag some from your own stores onto this counter."
    if kind is K.BANK_HOLDING:
        return action(state, me, "Load") if mine else f"What {owner} wins at the Bank waits here for {owner}'s ship."
    if kind is K.DOCK:
        return _dock(state, me, zone)
    if kind is K.SHIP:
        return (f"Your ship holds {total(_ship(state, me).cargo)} of {C.SHIP_CAPACITY} containers. " + action(state, me, "Sail") if mine
                else f"This is {owner}'s ship.")
    if kind is K.ISLAND:
        return ("Your place on Container Island. What lies here counts for you when the game ends." if mine else
                f"What lies here counts for {owner} when the game ends.")
    return "Nothing can be done here now."


# --- drops -----------------------------------------------------------------------------------------
def _container_drop(state: GameState, me: int, token: Token, src: ZoneId, dst: ZoneId) -> Optional[str]:
    own_store = src.kind in LOT_SIDES and src.owner == me
    if src.kind is K.SUPPLY:
        if dst.kind is not K.FACTORY_LOT or dst.owner != me:
            return "New containers come from your own factories, and go into your factory store."
        if token.color not in state.players[me].board.factories:
            return f"You need a {token.color.value} factory to make {token.color.value} containers."
        return action(state, me, "Produce")
    if src.kind in (K.BANK_LOT, K.BANK_HOLDING) and dst.kind is not K.SHIP:
        return ("You have to win these in an auction first." if src.kind is K.BANK_LOT else
                "What you win at the Bank can only be loaded onto your ship.")
    if own_store and dst.kind in (K.BANK_LOT, K.BANK_CASH, K.BANK_BID):
        return ("Containers buy the Bank's cash. For its containers you bid money." if dst.kind is K.BANK_LOT else
                _bank_lot(state, me, dst) if dst.kind is K.BANK_CASH else action(state, me, "Call Bank"))
    if own_store and dst.kind is K.SHIP and dst.owner == me:
        return "Your ship cannot take your own goods. It buys them in rivals' harbors."
    if own_store and dst.kind in LOT_SIDES and dst.owner == me and dst.kind is not src.kind:
        return "Goods cannot move between your own two stores. What you buy from a rival's factory goes to your harbor store."
    if own_store and dst.owner not in (None, me):
        return "Rivals buy from you in their own turns."
    if src.kind in LOT_SIDES and src.owner != me:
        if dst.owner not in (None, me) or dst.kind not in (*LOT_SIDES, K.SHIP, K.IN_HAND):
            return "You buy for your own harbor store or your own ship."
        if src.kind is K.HARBOR_LOT:
            return ("Only a ship docked at that harbor can buy this, and takes it aboard." if dst.kind is not K.SHIP else
                    _rivals_lot(state, me, src))
        if dst.kind is K.SHIP:
            return "Containers from a factory go to your harbor store. Ships buy from harbors."
        if dst.kind is K.FACTORY_LOT:
            return "What you buy goes to your harbor store. Your factory store is for what you make."
        return full(state, me, dst) or _rivals_lot(state, me, src)
    if src.kind is K.SHIP:
        return ("Sail to Container Island to sell your cargo there." if src.owner == me else
                f"This cargo is on {name(state, src.owner)}'s ship.")
    if src.kind is K.ISLAND:
        return "What lies on Container Island stays there until the game ends."
    if src.kind is K.BANK_BID:
        return "These are in a bid that is already made."
    return None


def beside(state: GameState, me: int, action_: str, seller: Optional[int], token: Token, src: ZoneId) -> str:
    """Why a container has no part in the action under way, or nothing where only the action itself is in the way."""
    if token.piece is not Piece.CONTAINER or src.kind not in LOT_SIDES or "Purchase" not in action_ and action_ not in ("Sail", "Load"):
        return ""
    if src.owner == me:
        return "This one is yours already."
    vessel, owner = _ship(state, me), name(state, src.owner)
    if action_ == "Factory Purchase":
        if src.kind is K.HARBOR_LOT:
            here = (vessel.location, vessel.harbor_owner) == (Location.HARBOR, src.owner)
            return (f"This one lies in {owner}'s harbor store. Only a ship docked there can buy it"
                    + (", as yours is: finish here, then buy it with BUY-H." if here else ". Yours has to sail there first."))
        if seller is not None and src.owner != seller:
            return f"You are buying from {name(state, seller)} now. One purchase takes from one factory only."
        return full(state, me, ZoneId(K.HARBOR_LOT, me)) or dear(src.key, state.players[me].cash)
    if src.kind is K.FACTORY_LOT:
        return f"This one lies in {owner}'s factory store. Your ship buys from harbor stores. BUY-F buys this for your own harbor."
    if (vessel.location, vessel.harbor_owner) != (Location.HARBOR, src.owner):
        return f"This one lies in {owner}'s harbor store, and your ship is not there."
    return full(state, me, ZoneId(K.SHIP, me)) or dear(src.key, state.players[me].cash)


def drop(state: GameState, me: int, token: Token, src: ZoneId, dst: ZoneId) -> str:
    """Why a piece cannot go there. For a place where it could go, what is in the way now."""
    piece = token.piece
    if token.owner is not None and token.owner != me:
        return f"This is {name(state, token.owner)}'s {piece.value}."
    if piece is Piece.CONTAINER:
        found = _container_drop(state, me, token, src, dst)
        if found:
            return found
    if piece is Piece.SHIP:
        return _dock(state, me, dst) if dst.kind is K.DOCK else "Your ship sails to a harbor, the Bank, Container Island or the open sea."
    if piece in (Piece.FACTORY, Piece.WAREHOUSE):
        own = ZoneId(K.FACTORY_TRACK if piece is Piece.FACTORY else K.WAREHOUSE_TRACK, me)
        if src.kind is not K.SUPPLY:
            return f"A {piece.value} stays where it is built."
        if piece is Piece.FACTORY and token.color in state.players[me].board.factories:
            return f"You have a {token.color.value} factory already. Each of yours has to be another colour."
        if (dst.kind, dst.owner) != (own.kind, own.owner):
            return f"Put the {piece.value} on its building plot on your own board."
        return _track(state, me, own)
    if piece is Piece.AUCTION_TOKEN:
        return (_bank_lot(state, me, dst) if dst.kind in LOT_KIND_OF_ZONE else
                "Put the auction token on the Bank lot that you want to bid for.")
    return "It cannot go there now."
