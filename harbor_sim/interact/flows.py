"""The guided actions as data: each action of a turn, and each answer to another player's
decision, is one row of FLOWS, a list of steps (flow_run.py) and how to build its Move."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from typing import Any, Callable

from .. import components as C
from ..containers import Bag, Lots
from ..decisions import ChooseBankPlacement, ChooseReshelving
from ..engine import ledger
from ..engine.delivery import top_bid
from ..engine.ledger import can_take_loans
from ..movegen import SimplePricing
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, ContainerBid, FactoryPurchase,
                     HarborPurchase, LoadFromBank, Move, PlaceInBank, Produce, RaiseBankBid, Reprice, Reshelve, Sail,
                     Seize, StartBankAuction)
from ..state import Location, LotKind, Side
from ..zones import SUPPLY, Piece, ZoneId, ZoneKind, bank_bid, bank_cash, bank_lot, dock, lot, purse, track
from . import specs as P
from .flow_run import ActionFlow, Auto, CardAction, Choose, FlowRun, Place
from .pieces import Token, container
from .reasons import crates, place
from .specs import Pattern, bag_from, bid_half, dealt, layout, lots_from, seized, tray

K = ZoneKind


def _me(run: FlowRun):
    return run.preview.players[run.me]


def _name(run: FlowRun, seat: int) -> str:
    return run.view.state.players[seat].color.value.title()


def _built(move: Move, run: FlowRun):
    return move.color if isinstance(move, BuildFactory) else Piece.WAREHOUSE


def _build_text(run: FlowRun, value) -> str:
    board = run.view.me.board
    if value is Piece.WAREHOUSE:
        return f"warehouse (${board.next_warehouse_cost})"
    return f"{value.value} factory (${board.next_factory_cost})"


def _build_word(run: FlowRun, value) -> str:
    return "Warehouse" if value is Piece.WAREHOUSE else value.value.title()


def _build_zone(run: FlowRun, value) -> tuple[ZoneId, ...]:
    return (track(Piece.WAREHOUSE if value is Piece.WAREHOUSE else Piece.FACTORY, run.me),)


def _build_preview(run: FlowRun, value) -> None:
    board = _me(run).board
    if value is Piece.WAREHOUSE:
        ledger.build(run.preview, run.me, Piece.WAREHOUSE, board.next_warehouse_cost)
    else:
        ledger.build(run.preview, run.me, Piece.FACTORY, board.next_factory_cost, value)


def _produced(move: Produce, run: FlowRun) -> Bag:
    return Bag.of(move.layout.counter() - run.view.me.board.factory_district.contents())


def _produce(run: FlowRun) -> None:
    """Card steps 1 and 2: pay $1 to the player on the right, then one container per factory."""
    ledger.pay(run.preview, purse(run.me), purse(run.preview.right_of(run.me)), C.UNION_WAGE)
    run.draft.fill_tray(SUPPLY, tray(run.me, Side.FACTORY), run.choices["made"].counter())


def _take_in_hand(run: FlowRun) -> None:
    """The containers of the decision go into trays: returned ones beside their own store."""
    decision = run.preview.pending
    if isinstance(decision, ChooseReshelving):
        run.draft.trays[tray(run.me, Side.FACTORY)] = decision.factory.counter()
        run.draft.trays[tray(run.me, Side.HARBOR)] = decision.harbor.counter()
        run.preview.pending = ChooseReshelving(decision.actor, Bag(), Bag())
    elif isinstance(decision, ChooseBankPlacement):
        run.draft.trays[tray(run.me)] = decision.containers.counter()
        run.preview.pending = ChooseBankPlacement(decision.actor, Bag())


def _fill_prices(*sides: Side) -> Callable[[FlowRun, tuple], None]:
    """Puts what is left in a side's tray at the price the player gave last out of it. Without one, at the price
    SimplePricing would give its colour, choosing the suggestion that moves the fewest stored containers."""
    def fill(run: FlowRun, patterns: tuple) -> None:
        for side in sides:
            source = tray(run.me, side)
            left = +run.draft.trays.get(source, Counter())
            if not left:
                continue
            last = run.last_price(source)
            if last is not None:
                for color, n in left.items():
                    run.draft.try_gesture(container(color), source, lot(side, run.me, last), n, patterns)
                continue
            district = _me(run).board.district(side)
            current = district.lots

            def moved(layout) -> int:
                kept = layout.by_price()
                return sum(max(0, n - kept.get(price, Counter())[color])
                           for price, lot in current.items() for color, n in lot.items())

            best = min(SimplePricing().layouts(district.contents() + left, district.prices), key=moved)
            price_of = {}
            for price, color, _ in best.items:
                price_of.setdefault(color, price)
            for color, n in left.items():
                run.draft.try_gesture(container(color), source, lot(side, run.me, price_of[color]), n, patterns)
    return fill


def _dealing(patterns: Callable[[FlowRun], tuple[Pattern, ...]]) -> Callable[[FlowRun], tuple[Pattern, ...]]:
    """The Bank deals containers onto its open lots in turn, lowest first: each one may go only onto the next lot."""
    def narrowed(run: FlowRun) -> tuple[Pattern, ...]:
        lots = run.view.state.bank.open_lots(LotKind.CONTAINER)
        dealt_so_far = sum(g.count for g in run.draft.gestures if g.dst.kind is K.BANK_LOT)
        following = frozenset({lots[dealt_so_far % len(lots)]})
        return tuple(replace(p, dst=replace(p.dst, keys=following)) for p in patterns(run))
    return narrowed


def _seized_from(run: FlowRun) -> tuple[Pattern, ...]:
    """The rules seize from the first of the victim's places that still holds containers."""
    victim = run.view.pending.victim
    zones = run.draft.drop_zones()
    for pattern in P.SEIZE:
        if any(+run.draft.held(z) for z in zones if z.kind is pattern.src.kind and z.owner == victim):
            return (pattern,)
    return ()


def _fill_bank(run: FlowRun, patterns: tuple) -> None:
    """With nothing placed yet, "Done" deals the first offered order onto the open lots."""
    if run.draft.gestures or not run.moves():
        return
    move = run.moves()[0]
    lots = run.view.state.bank.open_lots(LotKind.CONTAINER)
    for k, item in enumerate(move.order if isinstance(move, PlaceInBank) else move.taken):
        color, price = item if isinstance(move, Seize) else (item, None)
        dst, allowed = bank_lot(lots[k % len(lots)]), run.patterns()
        if isinstance(move, PlaceInBank):
            run.draft.try_gesture(container(color), tray(run.me), dst, 1, allowed)
            continue
        kind = allowed[0].src.kind
        src = ZoneId(kind, run.view.pending.victim, price if kind in (K.HARBOR_LOT, K.FACTORY_LOT) else None)
        run.draft.try_gesture(container(color), src, dst, 1, allowed)


def _dock_of(move: Sail, run: FlowRun) -> ZoneId:
    return dock(move.to, move.owner)


def _dock_text(run: FlowRun, zone: ZoneId) -> str:
    if zone.key is Location.HARBOR:
        return f"{_name(run, zone.owner)}'s harbor"
    return {Location.OCEAN: "the ocean", Location.BANK: "the Off-Shore Bank",
            Location.CONTAINER_ISLAND: "Container Island"}[zone.key]


def _dock_word(run: FlowRun, zone: ZoneId) -> str:
    if zone.key is Location.HARBOR:
        return _name(run, zone.owner)
    return {Location.OCEAN: "Sea", Location.BANK: "Bank", Location.CONTAINER_ISLAND: "Island"}[zone.key]


def _no_docks(run: FlowRun) -> list[tuple[str, str]]:
    """Container Island is where the game is won, so an empty ship is told why it cannot go there."""
    if any(zone.key is Location.CONTAINER_ISLAND for zone in run.options()):
        return []
    return [("Island", place(run.view.state, run.me, dock(Location.CONTAINER_ISLAND)))]


def _same_prices(run: FlowRun) -> str:
    side = run.choices["side"]
    if layout(run.draft, side) != Lots.of(run.view.me.board.district(side).lots):
        return ""
    return "Nothing has a new price yet. Move a container to another price first, or press Cancel."


def _sailing_to(location: Location, anchor: type) -> Callable[[FlowRun], bool]:
    """The anchor step is offered when the destination is `location` and an anchor of that kind is offered."""
    def when(run: FlowRun) -> bool:
        to = run.choices["to"]
        return to.key is location and any(isinstance(m.anchor, anchor) for m in run.moves())
    return when


def _sail(run: FlowRun) -> Sail:
    to = run.choices["to"]
    bought, loaded = lots_from(run.draft, K.HARBOR_LOT), bag_from(run.draft, K.BANK_HOLDING)
    anchor = HarborPurchase(bought) if bought.items else LoadFromBank(loaded) if loaded.items else None
    return Sail(to.key, to.owner, anchor)


def _lot_zone(kind: LotKind, index: int) -> ZoneId:
    return bank_lot(index) if kind is LotKind.CONTAINER else bank_cash(index)


def _bank_lot_of(move: Move, run: FlowRun) -> ZoneId:
    if isinstance(move, StartBankAuction):
        return _lot_zone(move.bid.kind, move.lot)
    return _lot_zone(move.bid.kind, run.view.state.bank.auction_on(move.bid.kind).lot)


def _lot_text(run: FlowRun, zone: ZoneId) -> str:
    roman = ("I", "II", "III")[zone.key]
    auction = run.view.state.bank.auction_on(P.LOT_KIND_OF_ZONE[zone.kind])
    verb = "outbid on" if auction is not None else "open"
    return f"{verb} {'container' if zone.kind is K.BANK_LOT else 'cash'} lot {roman}"


def _lot_word(run: FlowRun, zone: ZoneId) -> str:
    return f"{'Goods' if zone.kind is K.BANK_LOT else 'Cash'} {('I', 'II', 'III')[zone.key]}"


def _bidding(kind: ZoneKind) -> Callable[[FlowRun], bool]:
    return lambda run: run.choices["lot"].kind is kind


def _cash_bid_range(run: FlowRun) -> range:
    auction = run.view.state.bank.auction_on(LotKind.CONTAINER)
    return range(auction.bid_size + 1 if auction else 1, run.view.me.cash + 1)


def _counter(run: FlowRun) -> tuple[ZoneId, ...]:
    """The Bank's counter: a container goes onto its own store's half, wherever on the counter it lands."""
    return tuple(bank_bid(run.me, side) for side in Side)


def _bid_places(run: FlowRun) -> tuple[ZoneId, ...]:
    return (*_counter(run), run.choices["lot"])


def _lot_of_drop(run: FlowRun, token: Token, dst: ZoneId) -> ZoneId:
    """The lot a drop chooses. On the counter that is the lot with the most cash."""
    if dst.kind is not K.BANK_BID:
        return dst
    return max((zone for zone in run.options() if zone.kind is K.BANK_CASH), default=dst,
               key=lambda zone: run.view.state.bank.cash_lots[zone.key])


def _cash_bid_asks(run: FlowRun) -> str:
    auction = run.view.state.bank.auction_on(LotKind.CONTAINER)
    lot = f"Bid for lot {('I', 'II', 'III')[run.choices['lot'].key]}"
    return f"{lot}. {_name(run, auction.bidder)} bid ${auction.bid_size}" if auction else lot


def _container_bid_asks(run: FlowRun) -> str:
    return f"Bid for ${run.view.state.bank.cash_lots[run.choices['lot'].key]}"


def _container_bid_lacks(run: FlowRun, need: int) -> str:
    auction = run.view.state.bank.auction_on(LotKind.CASH)
    if auction is None:
        return "Put at least one container onto the Bank's counter first."
    return (f"{_name(run, auction.bidder)} leads with {crates(auction.bid_size)}. You need {need}, and your bid has "
            f"{run.taken}. Add {need - run.taken} more.")


def _seizure_lacks(run: FlowRun, need: int) -> str:
    return f"Choose {crates(need - run.taken)}{' more' if run.taken else ''}."


def _prices_ask(run: FlowRun) -> str:
    """Produce with a full store makes nothing: said before the wage is spent on it."""
    if sum(run.choices["made"].counter().values()):
        return "Set factory prices"
    return "Nothing is made, your store is full"


def _container_bid_size(run: FlowRun) -> int:
    auction = run.view.state.bank.auction_on(LotKind.CASH)
    return auction.bid_size + 1 if auction else 1


def _bank_call(run: FlowRun) -> Move:
    zone = run.choices["lot"]
    kind = P.LOT_KIND_OF_ZONE[zone.kind]
    if kind is LotKind.CONTAINER:
        bid = CashBid(run.choices["amount"])
    else:
        bid = ContainerBid(lots_from(run.draft, K.FACTORY_LOT), lots_from(run.draft, K.HARBOR_LOT))
    if run.view.state.bank.auction_on(kind) is not None:
        return RaiseBankBid(bid)
    return StartBankAuction(zone.key, bid)


def _loans_open(run: FlowRun) -> int:
    return max(k for k in range(C.MAX_LOANS + 1) if can_take_loans(run.view.state, run.me, k))


def _bid_amounts(run: FlowRun) -> range:
    return range(0, run.view.me.cash + C.LOAN_AMOUNT * _loans_open(run) + 1)


def _bid_text(run: FlowRun, amount: int) -> str:
    loans = -(-(amount - run.view.me.cash) // C.LOAN_AMOUNT)
    return f"${amount}" + (f" with {loans} loan{'s' if loans > 1 else ''}" if loans > 0 else "")


def _bid_loans(run: FlowRun) -> int:
    """The loans that a bid needs, and never more."""
    return max(0, -(-(run.choices["amount"] - run.view.me.cash) // C.LOAN_AMOUNT))


def _seal_asks(run: FlowRun) -> str:
    amount, loans = run.choices["amount"], _bid_loans(run)
    return (f"Seal ${amount}" + (" more" if run.tied_at is not None else "")
            + (f" with {loans} loan{'s' if loans > 1 else ''}" if loans else "") + "?")


def _outcome_text(run: FlowRun, move: Move) -> str:
    """An outcome with its money: an accepted bid pays the deliverer twice over (the Bank matches
    it), and a buy-out costs the top bid, paid to the Bank."""
    auction = run.view.state.delivery
    if isinstance(move, AcceptBid):
        bid = auction.bids[move.winner]
        return f"accept {_name(run, move.winner)}'s ${bid} (+${2 * bid})"
    loans = f" ({move.loans} loan{'s' if move.loans != 1 else ''})" if move.loans else ""
    return f"keep the cargo, pay ${top_bid(auction)}{loans}"


def _tied(run: FlowRun) -> bool:
    return len(run.view.pending.candidates) > 1


def _outcome_asks(run: FlowRun) -> str:
    bid = top_bid(run.view.state.delivery)
    return f"Sell for +${2 * bid}, or keep for -${bid}" if _tied(run) else "Accept a bid, or keep the cargo"


def _outcome_word(run: FlowRun, move: Move) -> str:
    auction = run.view.state.delivery
    tied = _tied(run)                             # one price for all: the question names it
    if isinstance(move, AcceptBid):
        return _name(run, move.winner) + ("" if tied else f" +${2 * auction.bids[move.winner]}")
    return "Keep it" + ("" if tied else f" -${top_bid(auction)}") + (f", {move.loans} loan{'s' if move.loans > 1 else ''}" if move.loans else "")


def _seize(run: FlowRun) -> Seize:
    return Seize(dealt(run.draft, seized))


def _is(*types: type, where: Callable[[Any], bool] = lambda move: True) -> Callable[[Move], bool]:
    return lambda move: isinstance(move, types) and where(move)


def _dst(run: FlowRun, token: Token, dst: ZoneId) -> ZoneId:
    return dst


FLOWS: tuple[ActionFlow, ...] = (
    ActionFlow("Build", CardAction.BUILD, _is(BuildFactory, BuildWarehouse), (
        Choose("build", "What to build", _built, text=_build_text, short=_build_word, zones=_build_zone, drag=P.BUILD,
               picks=lambda run, token, dst: token.color if token.piece is Piece.FACTORY else Piece.WAREHOUSE,
               effect=_build_preview),
    ), lambda run: (BuildFactory(run.choices["build"]) if run.choices["build"] is not Piece.WAREHOUSE
                    else BuildWarehouse())),
    ActionFlow("Produce", CardAction.PRODUCE, _is(Produce), (
        Choose("made", "Which factories produce", _produced,
               text=lambda run, bag: ", ".join(c.value for c in bag.colors()) or "nothing (no room)"),
        Auto("Pay $1 to the player on your right and produce one container per factory", _produce),
        Place("prices", "Set factory prices", (P.TRAY_TO_FACTORY, P.FACTORY_SHUFFLE), fill=_fill_prices(Side.FACTORY),
              from_supply=True, asks=_prices_ask),
    ), lambda run: Produce(layout(run.draft, Side.FACTORY))),
    ActionFlow("Factory Purchase", CardAction.FACTORY_PURCHASE, _is(FactoryPurchase), (
        Choose("seller", "Buy from", lambda m, run: m.seller, text=_name,
               zones=lambda run, seller: [lot(Side.FACTORY, seller, p) for p in C.FACTORY_LOT_PRICES]),
        Place("bought", "Buy onto your harbor lots",
              (P.TRAY_TO_HARBOR, P.BUY_TO_LOT, P.BUY_TO_TRAY, P.HARBOR_SHUFFLE), fill=_fill_prices(Side.HARBOR),
              minimum=1, limit=lambda run: run.view.me.board.harbor_space, goes_on=True),
    ), lambda run: FactoryPurchase(run.choices["seller"], lots_from(run.draft, K.FACTORY_LOT),
                                   layout(run.draft, Side.HARBOR))),
    ActionFlow("Harbor Purchase", CardAction.HARBOR_PURCHASE, _is(HarborPurchase), (
        Place("bought", "Buy onto your ship", (P.BUY_FROM_HARBOR,), minimum=1, goes_on=True),
    ), lambda run: HarborPurchase(lots_from(run.draft, K.HARBOR_LOT))),
    ActionFlow("Load", CardAction.LOAD, _is(LoadFromBank), (
        Place("loaded", "Load what you won at the Bank", (P.LOAD,), minimum=1, goes_on=True),
    ), lambda run: LoadFromBank(bag_from(run.draft, K.BANK_HOLDING))),
    ActionFlow("Sail", CardAction.SAIL, _is(Sail), (
        Choose("to", "Sail to", _dock_of, text=_dock_text, short=_dock_word, zones=lambda run, zone: (zone,), drag=P.SAIL, picks=_dst,
               effect=lambda run, zone: ledger.move_ship(run.preview, run.me, zone.key, zone.owner), missing=_no_docks),
        Place("bought", "Buy here too, in the same action",
              (P.BUY_FROM_HARBOR,), when=_sailing_to(Location.HARBOR, HarborPurchase), goes_on=True),
        Place("loaded", "Load here too, in the same action",
              (P.LOAD,), when=_sailing_to(Location.BANK, LoadFromBank), goes_on=True),
    ), _sail),
    ActionFlow("Reprice", CardAction.REPRICE, _is(Reprice), (
        Choose("side", "Reprice which store", lambda m, run: m.side, text=lambda run, side: f"{side.value} store", short=lambda run, side: side.value.title(),
               zones=lambda run, side: [lot(side, run.me, p) for p in _me(run).board.district(side).prices]),
        Place("prices", "Move containers to their new prices", lambda run: (P.SHUFFLE[run.choices["side"]],), idle=_same_prices),
    ), lambda run: Reprice(run.choices["side"], layout(run.draft, run.choices["side"]))),
    ActionFlow("Call Bank", CardAction.CALL_BANK, _is(StartBankAuction, RaiseBankBid), (
        Choose("lot", "Choose a Bank lot to bid for", _bank_lot_of, text=_lot_text, short=_lot_word,
               zones=lambda run, zone: (zone,), drag=P.TOKEN_TO_LOT + P.BID_TO_LOT, picks=_lot_of_drop, also=_counter,
               carries=lambda run, src: bid_half(run.me, src)),
        Choose("amount", "Cash bid", lambda m, run: m.bid.amount, options=_cash_bid_range, text=_bid_text, cargo=True,
               asks=_cash_bid_asks, when=_bidding(K.BANK_LOT)),
        Place("bid", "Put containers from your stores into the bid", (P.BID_FROM_FACTORY, P.BID_FROM_HARBOR),
              minimum=_container_bid_size, when=_bidding(K.BANK_CASH), asks=_container_bid_asks, also=_bid_places,
              onto=lambda run, src, dst: bid_half(run.me, src), lacks=_container_bid_lacks),
    ), _bank_call),
    ActionFlow("Delivery bid", CardAction.BID, _is(Bid), (
        Choose("amount", "Sealed bid for", lambda m, run: m.amount, options=_bid_amounts, text=_bid_text, cargo=True,
               asks=lambda run: "Sealed bid for" if run.tied_at is None else f"Tied at ${run.tied_at}. Add for"),
        Choose("sealed", "Seal the bid", lambda m, run: True, options=lambda run: [True], text=lambda run, _: "Seal it",
               cargo=True, asks=_seal_asks, asked=True, default=lambda run: True),
    ), lambda run: Bid(run.choices["amount"], _bid_loans(run))),
    ActionFlow("Accept or buy out", CardAction.OUTCOME, _is(AcceptBid, BuyOut), (
        Choose("outcome", "Accept a bid, or keep the cargo", lambda m, run: m, text=_outcome_text, short=_outcome_word,
               asks=_outcome_asks, asked=True),
    ), lambda run: run.choices["outcome"]),
    ActionFlow("Reshelve", CardAction.RESHELVE, _is(Reshelve), (
        Auto("Your outbid containers come back", _take_in_hand),
        Place("prices", "Put the returned containers back on your lots",
              (P.TRAY_TO_FACTORY, P.TRAY_TO_HARBOR, P.FACTORY_SHUFFLE, P.HARBOR_SHUFFLE),
              fill=_fill_prices(Side.FACTORY, Side.HARBOR)),
    ), lambda run: Reshelve(layout(run.draft, Side.FACTORY), layout(run.draft, Side.HARBOR))),
    ActionFlow("Place in Bank", CardAction.PLACE_IN_BANK, _is(PlaceInBank), (
        Auto("The containers you won come into your hand", _take_in_hand),
        Place("placed", "Deal them onto the open Bank lots", _dealing(lambda run: (P.HAND_TO_BANK,)),
              fill=_fill_bank),
    ), lambda run: PlaceInBank(dealt(run.draft, lambda g: g.token.color))),
    ActionFlow("Seize", CardAction.SEIZE, _is(Seize), (
        Place("seized", "Seize containers for the Bank", _dealing(_seized_from), fill=_fill_bank,
              minimum=lambda run: run.view.pending.count, limit=lambda run: run.view.pending.count, lacks=_seizure_lacks,
              asks=lambda run: f"{_name(run, run.view.pending.victim)} cannot pay interest: take {run.view.pending.count} for the Bank"),
    ), _seize),
)
