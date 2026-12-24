"""The only code that changes piece, cash, loan or token counts on a GameState.

Every function checks before it changes anything, so a refused call (IllegalMove) leaves
the state untouched, and records what it changed in `state.journal` when the journal is on.
Rule handlers check the rules of their move first, then call these."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Mapping, Optional, Sequence

from .. import components as C
from ..components import Color
from ..containers import Bag, Lots
from ..events import (AuctionOpened, AuctionOutbid, AuctionWon, Built, CashPaid, ContainersMoved,
                      LoanChanged, ShipMoved, StorageReserved)
from ..state import Auction, GameState, Location, LotKind, Side
from ..zones import SUPPLY, ZONE_KINDS, Piece, ZoneId, dock, lot, purse, track
from .errors import IllegalMove, require

Incoming = Sequence[tuple[ZoneId, Mapping[Color, int]]]


def holds(state: GameState, zone: ZoneId, bag: Mapping[Color, int]) -> bool:
    contents = _stored_contents(state, zone)
    return contents is None or all(contents[color] >= n for color, n in bag.items())


def has_room(state: GameState, zone: ZoneId, count: int) -> bool:
    room = ZONE_KINDS[zone.kind].room
    return room is None or room(state, zone) >= count


def can_afford(state: GameState, account: ZoneId, amount: int) -> bool:
    return ZONE_KINDS[account.kind].cash.balance(state, account) >= amount


def is_opponent(state: GameState, player: int, other: Optional[int]) -> bool:
    return other != player and other in range(state.num_players)


def can_take_loans(state: GameState, player: int, count: int = 1) -> bool:
    loans = state.players[player].loans
    return count >= 0 and loans + count <= C.MAX_LOANS and state.supply.loan_cards >= count


def can_repay(state: GameState, player: int) -> bool:
    p = state.players[player]
    return p.loans > 0 and p.cash >= C.LOAN_AMOUNT


def _require_accepts(zone: ZoneId, piece: Piece) -> None:
    if piece not in ZONE_KINDS[zone.kind].accepts:
        raise IllegalMove(f"a {zone.kind.value} cannot take a {piece.value}")


def _stored_contents(state: GameState, zone: ZoneId) -> Optional[Counter]:
    """The zone's counter. None for pieces in hand, which ride on the decision being answered
    (its handler checked the move against that decision)."""
    rules = ZONE_KINDS[zone.kind]
    if not rules.stored:
        return None
    try:
        return rules.containers(state, zone)
    except KeyError:  # a lot price that district does not have
        return Counter()


def _source(state: GameState, zone: ZoneId, bag: Mapping[Color, int]) -> Optional[Counter]:
    """The counter to take `bag` from, after checking it holds the bag."""
    contents = _stored_contents(state, zone)
    if contents is not None and not all(contents[color] >= n for color, n in bag.items()):
        raise IllegalMove(f"the {zone.kind.value} does not hold those containers")
    return contents


def _require_room(state: GameState, zone: ZoneId, count: int) -> None:
    room = ZONE_KINDS[zone.kind].room
    if room is not None and room(state, zone) < count:
        raise IllegalMove(f"not enough room in the {zone.kind.value}")


def _take(source: Optional[Counter], bag: Mapping[Color, int]) -> None:
    if source is not None:
        for color, n in bag.items():
            source[color] -= n


def transfer(state: GameState, src: ZoneId, dst: ZoneId, bag: Mapping[Color, int]) -> None:
    """Moves containers. The destination gains each colour in the bag's order."""
    _require_accepts(dst, Piece.CONTAINER)
    source = _source(state, src, bag)
    _require_room(state, dst, sum(bag.values()))
    _take(source, bag)
    dst_rules = ZONE_KINDS[dst.kind]
    if dst_rules.stored:
        target = dst_rules.containers(state, dst)
        for color, n in bag.items():
            target[color] += n
    if state.journal is not None:
        state.journal.append(ContainersMoved(src, dst, Bag.of(bag)))


def transfer_all(state: GameState, src: ZoneId, dst: ZoneId) -> None:
    """Empties src into dst. The merge is Counter +=, which also drops colours dst had run out of."""
    dst_rules = ZONE_KINDS[dst.kind]
    source = ZONE_KINDS[src.kind].containers(state, src)
    moved = sum(source.values())
    _require_accepts(dst, Piece.CONTAINER)
    _require_room(state, dst, moved)
    if state.journal is not None and moved:
        state.journal.append(ContainersMoved(src, dst, Bag.of(source)))
    if dst_rules.stored:
        target = dst_rules.containers(state, dst)
        target += source
    source.clear()


def arrange(state: GameState, owner: int, side: Side, layout: Lots, incoming: Incoming = ()) -> None:
    """Lays out one district as `layout`: its own containers plus those arriving from `incoming`
    (source zone, bag) pairs. Containers only move, none are created."""
    board = state.players[owner].board
    district = board.district(side)
    sources = [_source(state, src, bag) for src, bag in incoming]
    require(_conserves(district.lots, layout, [bag for _, bag in incoming]),
            "layout must hold exactly the district's containers and those arriving")
    require(len(layout) + district.reserve_tokens <= board.limit(side), "the store has no room for that")
    if state.journal is not None:
        state.journal.extend(_arrangement_events(owner, side, district.lots, layout, incoming))
    for source, (_, bag) in zip(sources, incoming):
        _take(source, bag)
    district.arrange(layout)


def _conserves(lots: dict[int, Counter], layout: Lots, arriving: list[Mapping[Color, int]]) -> bool:
    """The layout uses only existing lots and holds exactly the lots' containers plus the arrivals."""
    balance: dict[Color, int] = {}
    for price, color, n in layout.items:
        if price not in lots:
            return False
        balance[color] = balance.get(color, 0) + n
    for bag in [*lots.values(), *arriving]:
        for color, n in bag.items():
            balance[color] = balance.get(color, 0) - n
    return not any(balance.values())


def _arrangement_events(owner: int, side: Side, lots: dict[int, Counter], layout: Lots,
                        incoming: Incoming) -> list[ContainersMoved]:
    """One way to reach `layout`: arrivals fill the lots that gain first, then containers
    already in the district move from lots that lose to lots that gain."""
    before = {(price, color): n for price, counter in lots.items() for color, n in counter.items() if n > 0}
    after = {(price, color): n for price, color, n in layout.items}
    gains = [(price, color, after[price, color] - before.get((price, color), 0))
             for price, color in sorted(after) if after[price, color] > before.get((price, color), 0)]
    losses = [(price, color, n - after.get((price, color), 0))
              for (price, color), n in sorted(before.items()) if n > after.get((price, color), 0)]
    suppliers = [[src, Counter(bag)] for src, bag in incoming]
    suppliers += [[lot(side, owner, price), Counter({color: n})] for price, color, n in losses]
    moves: dict[tuple[ZoneId, ZoneId], Counter] = {}
    for price, color, wanted in gains:
        for src, stock in suppliers:
            taken = min(wanted, stock[color])
            if taken:
                stock[color] -= taken
                wanted -= taken
                moves.setdefault((src, lot(side, owner, price)), Counter())[color] += taken
    return [ContainersMoved(src, dst, Bag.of(bag)) for (src, dst), bag in moves.items()]


def pay(state: GameState, payer: ZoneId, payee: ZoneId, amount: int) -> None:
    require(amount >= 0, "cannot pay a negative amount")
    if amount == 0:
        return
    _require_accepts(payee, Piece.CASH)
    payer_account, payee_account = ZONE_KINDS[payer.kind].cash, ZONE_KINDS[payee.kind].cash
    require(payer_account.balance(state, payer) >= amount, "there is not enough money for that")
    payer_account.credit(state, payer, -amount)
    payee_account.credit(state, payee, amount)
    if state.journal is not None:
        state.journal.append(CashPaid(payer, payee, amount))


def borrow(state: GameState, player: int, count: int = 1) -> None:
    if count == 0:
        return
    require(can_take_loans(state, player, count), "no more loans can be taken")
    state.players[player].loans += count
    state.supply.loan_cards -= count
    pay(state, SUPPLY, purse(player), C.LOAN_AMOUNT * count)
    if state.journal is not None:
        state.journal.append(LoanChanged(player, count, state.players[player].loans))


def repay(state: GameState, player: int) -> None:
    require(can_repay(state, player), "there is no loan to repay, or not enough money for it")
    pay(state, purse(player), SUPPLY, C.LOAN_AMOUNT)
    state.players[player].loans -= 1
    state.supply.loan_cards += 1
    if state.journal is not None:
        state.journal.append(LoanChanged(player, -1, state.players[player].loans))


def build(state: GameState, owner: int, piece: Piece, cost: int, color: Optional[Color] = None) -> None:
    """Pays `cost` and moves a factory (of `color`) or a warehouse from the supply to the owner's track."""
    board, supply, destination = state.players[owner].board, state.supply, track(piece, owner)
    in_supply = supply.factories[color] if piece is Piece.FACTORY else supply.warehouses
    require(in_supply > 0, f"no {piece.value} left in the supply")
    require(has_room(state, destination, 1), f"the {piece.value} track is full")
    pay(state, purse(owner), SUPPLY, cost)
    if piece is Piece.FACTORY:
        supply.factories[color] -= 1
        board.factories.append(color)
    else:
        supply.warehouses -= 1
        board.warehouses += 1
    if state.journal is not None:
        state.journal.append(Built(owner, piece, color, destination))


def move_ship(state: GameState, owner: int, location: Location, harbor_owner: Optional[int] = None) -> None:
    ship = state.players[owner].ship
    origin = dock(ship.location, ship.harbor_owner)
    ship.location, ship.harbor_owner = location, harbor_owner
    if state.journal is not None:
        state.journal.append(ShipMoved(owner, origin, dock(location, harbor_owner)))


def reserve_storage(state: GameState, owner: int, side: Side, count: int) -> None:
    """Reserve tokens keep storage for containers bid at the Bank."""
    district = state.players[owner].board.district(side)
    district.reserve_tokens += count
    if state.journal is not None and count:
        state.journal.append(StorageReserved(owner, side, district.reserve_tokens))


def release_storage(state: GameState, owner: int) -> None:
    for side in Side:
        district = state.players[owner].board.district(side)
        if state.journal is not None and district.reserve_tokens:
            state.journal.append(StorageReserved(owner, side, 0))
        district.reserve_tokens = 0


def open_auction(state: GameState, kind: LotKind, lot_index: int, bidder: int) -> Auction:
    """Puts an auction token from the supply on a Bank lot. The bid is placed separately."""
    bank = state.bank
    require(bank.auction_tokens > 0, "the auction tokens are all in use")
    auction = Auction(kind, lot_index, bidder)
    bank.auctions.append(auction)
    bank.auction_tokens -= 1
    if state.journal is not None:
        state.journal.append(AuctionOpened(bidder, kind, lot_index))
    return auction


def take_lead(state: GameState, auction: Auction, bidder: int) -> None:
    if state.journal is not None:
        state.journal.append(AuctionOutbid(auction.kind, auction.lot, auction.bidder, bidder))
    auction.bidder = bidder


def close_auction(state: GameState, auction: Auction) -> None:
    """Returns the auction token to the supply. The lot and bid are settled separately."""
    state.bank.auctions.remove(auction)
    state.bank.auction_tokens += 1
    if state.journal is not None:
        state.journal.append(AuctionWon(auction.bidder, auction.kind, auction.lot))


def journal_mark(state: GameState) -> int:
    return 0 if state.journal is None else len(state.journal)


def seal_since(state: GameState, mark: int, player: int) -> None:
    """Makes the events recorded since `mark` visible only to `player`."""
    if state.journal is not None:
        state.journal[mark:] = [replace(event, visible_to=player) for event in state.journal[mark:]]


def record(state: GameState, event_type: type, *fields) -> None:
    """Records an event that changes no count, and builds it only when the journal is on."""
    if state.journal is not None:
        state.journal.append(event_type(*fields))
