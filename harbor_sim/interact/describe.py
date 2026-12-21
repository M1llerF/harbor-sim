"""Plain-English text for moves, decisions and game events. Pure functions, no display.

A move is phrased from the move and the state before it (`describe_move`); what the move set
off (a new turn, interest, seizures, revealed bids, won auctions, the end) is phrased from
its events (`event_lines`). Both read only public information, and the caller passes only
events the reader may see, so sealed delivery bids of other players stay without amounts
until BidsRevealed announces them."""

from __future__ import annotations

from collections import Counter
from typing import Optional, Sequence

from .. import components as C
from ..containers import Bag, Lots
from ..decisions import (ChooseAction, ChooseBankPlacement, ChooseBid, ChooseDeliveryOutcome,
                         ChooseReshelving, ChooseRunoffBid, ChooseSeizure, Decision)
from ..engine.delivery import top_bid
from ..engine.scoring import Score
from ..events import (AuctionWon, BidsRevealed, CashPaid, ContainersMoved, Event, GameOver, LoanChanged,
                      TurnStarted)
from ..moves import (AcceptBid, Bid, BuildFactory, BuildWarehouse, BuyOut, CashBid, ContainerBid,
                     EndTurn, FactoryPurchase, HarborPurchase, LoadFromBank, Move, PlaceInBank,
                     Produce, RaiseBankBid, RepayLoan, Reprice, Reshelve, Sail, Seize,
                     StartBankAuction, TakeLoan)
from ..state import GameState, Location, LotKind
from ..zones import ZoneKind

ROMAN = ("I", "II", "III")

GROUP_ORDER = ("Build factory", "Build warehouse", "Produce", "Buy from factory", "Buy from harbor",
               "Load from Bank", "Sail", "Reprice", "Call Bank", "Take loan", "Repay loan",
               "End turn", "Bid", "Accept / Buy out", "Reshelve", "Place in Bank", "Seize")


def seat_names(state: GameState, human_seat: Optional[int]) -> list[str]:
    return [player.color.value.title() + (" (you)" if player.index == human_seat else "")
            for player in state.players]


def count_text(counter: Counter | Bag) -> str:
    counts = counter.counter() if isinstance(counter, Bag) else counter
    parts = [f"{counts[color]} {color.value}" for color in C.COLORS if counts[color] > 0]
    return ", ".join(parts) if parts else "nothing"


def lots_text(lots: Lots) -> str:
    if not lots.items:
        return "nothing"
    return ", ".join(f"{n} {color.value} at ${price}" for price, color, n in lots.items)


def cost_text(lots: Lots) -> str:
    return f"${lots.cost()}"


def move_group(move: Move) -> str:
    if isinstance(move, Sail):
        if isinstance(move.anchor, HarborPurchase):
            return "Buy from harbor"
        if isinstance(move.anchor, LoadFromBank):
            return "Load from Bank"
        return "Sail"
    return _GROUPS[type(move)]


_GROUPS = {
    BuildFactory: "Build factory", BuildWarehouse: "Build warehouse", Produce: "Produce",
    FactoryPurchase: "Buy from factory", HarborPurchase: "Buy from harbor",
    LoadFromBank: "Load from Bank", Reprice: "Reprice", StartBankAuction: "Call Bank",
    RaiseBankBid: "Call Bank", TakeLoan: "Take loan", RepayLoan: "Repay loan", EndTurn: "End turn",
    Bid: "Bid", AcceptBid: "Accept / Buy out", BuyOut: "Accept / Buy out", Reshelve: "Reshelve",
    PlaceInBank: "Place in Bank", Seize: "Seize",
}


def group_moves(moves: Sequence[Move]) -> dict[str, list[Move]]:
    """Moves by group, groups in GROUP_ORDER."""
    grouped: dict[str, list[Move]] = {group: [] for group in GROUP_ORDER}
    for move in moves:
        grouped[move_group(move)].append(move)
    return {group: listed for group, listed in grouped.items() if listed}


def describe_move(move: Move, state: GameState, actor: int, names: Sequence[str],
                  reveal_bid: bool = True) -> str:
    """`state` is the state just before the move."""
    return f"{names[actor]} {_verb_phrase(move, state, actor, names, reveal_bid)}."


def option_text(move: Move, state: GameState, actor: int, names: Sequence[str]) -> str:
    """A move as an entry in the human's list of choices: the verb phrase, capitalised."""
    phrase = _verb_phrase(move, state, actor, names, True)
    return phrase[0].upper() + phrase[1:]


def _verb_phrase(move: Move, state: GameState, actor: int, names: Sequence[str], reveal_bid: bool) -> str:
    player = state.players[actor]
    board = player.board
    match move:
        case BuildFactory(color):
            return f"builds a {color.value} factory for ${board.next_factory_cost}"
        case BuildWarehouse():
            return f"builds a warehouse for ${board.next_warehouse_cost}"
        case Produce(layout):
            produced = layout.counter() - board.factory_district.contents()
            payee = names[state.right_of(actor)]
            return (f"produces {count_text(produced)} (pays $1 wage to {payee}); "
                    f"factory stock now {lots_text(layout)}")
        case FactoryPurchase(seller, bought, harbor):
            return (f"buys {lots_text(bought)} from {names[seller]}'s factory for {cost_text(bought)}; "
                    f"harbor stock now {lots_text(harbor)}")
        case HarborPurchase(bought):
            owner = player.ship.harbor_owner
            return f"buys {lots_text(bought)} from {names[owner]}'s harbor for {cost_text(bought)}"
        case LoadFromBank(containers):
            return f"loads {count_text(containers)} from the Bank holding area onto the ship"
        case Sail():
            return _sail_phrase(move, state, actor, names)
        case Reprice(side, layout):
            return f"reprices {side.value} stock: {lots_text(layout)}"
        case StartBankAuction(lot, bid):
            return f"calls the Bank: opens an auction on {_lot_name(state, bid, lot)} with {_bank_bid_text(bid)}"
        case RaiseBankBid(bid):
            auction = state.bank.auction_on(bid.kind)
            target = _lot_name(state, bid, auction.lot) if auction else "a Bank lot"
            leader = f", outbidding {names[auction.bidder]}" if auction else ""
            return f"calls the Bank: bids {_bank_bid_text(bid)} on {target}{leader}"
        case TakeLoan():
            return f"takes a ${C.LOAN_AMOUNT} loan"
        case RepayLoan():
            return f"repays a loan (${C.LOAN_AMOUNT})"
        case EndTurn():
            return "ends the turn"
        case Bid(amount, loans):
            if not reveal_bid:
                return "places a sealed bid"
            borrowed = f", taking {loans} loan{'s' if loans > 1 else ''}" if loans else ""
            return f"bids ${amount} (sealed){borrowed}"
        case AcceptBid(winner):
            amount = state.delivery.bids[winner] if state.delivery else 0
            return (f"accepts {names[winner]}'s bid of ${amount}: {names[winner]} takes the cargo "
                    f"to their island, and {names[actor]} receives ${2 * amount} (the bid, matched by the Bank)")
        case BuyOut(loans):
            price = top_bid(state.delivery) if state.delivery else 0
            borrowed = f", taking {loans} loan{'s' if loans > 1 else ''}" if loans else ""
            return f"buys out the cargo for ${price} paid to the Bank{borrowed} and keeps it on their own island"
        case Reshelve(factory, harbor):
            return f"reshelves returned containers: factory {lots_text(factory)}; harbor {lots_text(harbor)}"
        case PlaceInBank(order):
            return f"places {_placement_text(state, order)} in the Bank's container lots"
        case Seize(taken):
            victim = state.pending.victim if isinstance(state.pending, ChooseSeizure) else None
            source = f" from {names[victim]}" if victim is not None else ""
            items = ", ".join(color.value + (f" (${price} lot)" if price else "") for color, price in taken)
            return f"seizes {items}{source} for unpaid interest"
    return repr(move)


def _sail_phrase(move: Sail, state: GameState, actor: int, names: Sequence[str]) -> str:
    cargo = state.players[actor].ship.cargo
    match move.to:
        case Location.OCEAN:
            return "sails back out to the open sea"
        case Location.CONTAINER_ISLAND:
            return f"sails to the island to deliver {count_text(cargo)}: bidding starts"
        case Location.BANK:
            if isinstance(move.anchor, LoadFromBank):
                return f"sails to the Offshore Bank and loads {count_text(move.anchor.containers)}"
            return "sails to the Offshore Bank"
        case Location.HARBOR:
            where = f"sails to {names[move.owner]}'s harbor"
            if isinstance(move.anchor, HarborPurchase):
                bought = move.anchor.bought
                return f"{where} and buys {lots_text(bought)} for {cost_text(bought)}"
            return where
    return f"sails to {move.to.value}"


def _lot_name(state: GameState, bid, lot: int) -> str:
    if bid.kind is LotKind.CONTAINER:
        return f"container lot {ROMAN[lot]} ({count_text(state.bank.container_lots[lot])})"
    return f"cash lot {ROMAN[lot]} (${state.bank.cash_lots[lot]})"


def _bank_bid_text(bid) -> str:
    if isinstance(bid, CashBid):
        return f"${bid.amount}"
    assert isinstance(bid, ContainerBid)
    parts = []
    if bid.factory.items:
        parts.append(f"factory {lots_text(bid.factory)}")
    if bid.harbor.items:
        parts.append(f"harbor {lots_text(bid.harbor)}")
    return f"{len(bid.factory) + len(bid.harbor)} container(s): " + "; ".join(parts)


def _placement_text(state: GameState, order: Sequence[C.Color]) -> str:
    lots = state.bank.open_lots(LotKind.CONTAINER)
    if not lots:
        return ", ".join(color.value for color in order)
    by_lot: dict[int, list[str]] = {}
    for k, color in enumerate(order):
        by_lot.setdefault(lots[k % len(lots)], []).append(color.value)
    return "; ".join(f"{'+'.join(colors)} on lot {ROMAN[lot]}" for lot, colors in sorted(by_lot.items()))


def describe_decision(decision: Optional[Decision], state: GameState, names: Sequence[str]) -> str:
    if state.game_over or decision is None:
        return "Game over."
    who = names[decision.actor]
    match decision:
        case ChooseAction():
            used = state.turn_state.actions_used
            return f"{who} to choose an action ({used} of {C.ACTIONS_PER_TURN} actions used this turn)."
        case ChooseBid():
            return f"{who} to place a sealed bid for {_deliverer(state, names)}'s cargo."
        case ChooseRunoffBid():
            return f"{who} to place a sealed runoff bid (the top bids tied) for {_deliverer(state, names)}'s cargo."
        case ChooseDeliveryOutcome(candidates=candidates):
            leaders = ", ".join(names[c] for c in candidates)
            return f"{who} to accept the top bid (from {leaders}) or buy the cargo out."
        case ChooseReshelving(factory=factory, harbor=harbor):
            returned = count_text(factory.counter() + harbor.counter())
            return f"{who} to reshelve containers returned after being outbid at the Bank ({returned})."
        case ChooseBankPlacement(containers=containers):
            return f"{who} to place {count_text(containers)} in the Bank's container lots."
        case ChooseSeizure(victim=victim, count=count):
            return f"{who} to choose {count} container(s) to seize from {names[victim]} for unpaid interest."
    return f"{who} to decide ({type(decision).__name__})."


def _deliverer(state: GameState, names: Sequence[str]) -> str:
    return names[state.delivery.deliverer] if state.delivery else "the deliverer"


def turn_header(state: GameState, names: Sequence[str]) -> str:
    return _turn_header(state.turn, state.current, names)


def _turn_header(turn: int, player: int, names: Sequence[str]) -> str:
    return f"--- Turn {turn}: {names[player]} ---"


def event_lines(events: Sequence[Event], names: Sequence[str], after: GameState) -> list[str]:
    """Log lines for what a move set off, from its events: a new turn with its interest,
    forced loans and seizures, revealed bids, won Bank auctions and the end of the game.
    The move's own pieces are phrased by describe_move and not repeated here.
    `after` is the state after the move (for whether a runoff follows a reveal)."""
    lines: list[str] = []
    interest: dict[int, tuple[int, int]] = {}  # payer -> (line index, dollars so far)
    turn_began = False
    for event in events:
        match event:
            case TurnStarted(player=player, turn=turn):
                turn_began = True
                interest.clear()
                lines.append(_turn_header(turn, player, names))
            case BidsRevealed(bids=bids, runoff=runoff):
                lines.append(_reveal_line(bids, runoff, names, after))
            case AuctionWon(winner=winner, kind=kind, lot=lot):
                lines.append(auction_won_text(kind, lot, winner, names))
            case GameOver():
                lines.append("Game over.")
            case CashPaid(payer=payer, payee=payee, amount=amount) if (
                    turn_began and payer.kind is ZoneKind.PURSE and payee.kind is ZoneKind.BANK_CASH):
                index, paid = interest.get(payer.owner, (len(lines), 0))
                if payer.owner not in interest:
                    lines.append("")
                interest[payer.owner] = index, paid + amount
                lines[index] = f"{names[payer.owner]} pays ${paid + amount} interest to the Bank."
            case LoanChanged(player=player, change=change) if turn_began and change > 0:
                lines.append(f"{names[player]} takes a ${C.LOAN_AMOUNT} loan to pay interest.")
            case ContainersMoved(src=src, dst=dst, bag=bag) if (
                    turn_began and dst.kind is ZoneKind.BANK_LOT and src.kind is not ZoneKind.IN_HAND):
                lines.append(f"{names[src.owner]} loses {count_text(bag)} ({src.kind.value}) to the Bank "
                             "for unpaid interest.")
    return lines


def _reveal_line(bids: Sequence[tuple[int, int, int]], runoff: bool, names: Sequence[str], after: GameState) -> str:
    def bid(bidder: int, amount: int, loans: int) -> str:
        borrowed = f" (taking {loans} loan{'s' if loans > 1 else ''})" if loans else ""
        return f"{names[bidder]} ${amount}{borrowed}"
    label = "Runoff bids revealed (added to the first bids)" if runoff else "Bids revealed"
    line = f"{label}: {', '.join(bid(*b) for b in bids)}."
    if isinstance(after.pending, ChooseRunoffBid) and after.delivery is not None:
        tied = ", ".join(names[c] for c in after.delivery.candidates)
        line += f" Tie between {tied}: a runoff round follows."
    return line


def auction_won_text(kind: LotKind, lot: int, winner: int, names: Sequence[str]) -> str:
    prize = "containers" if kind is LotKind.CONTAINER else "cash"
    return f"{names[winner]} wins the Bank auction for {kind.value} lot {ROMAN[lot]} (takes its {prize})."


def scoring_card_rows(card: tuple[C.Color, ...]) -> list[tuple[C.Color, str]]:
    def value(v: Optional[int]) -> str:
        if v is None:
            return f"${C.TWO_VALUE_FULL} if you have all 5 colours, else ${C.TWO_VALUE_PARTIAL}"
        return f"${v}"
    return [(color, value(v)) for color, v in zip(card, C.SCORING_ROW_VALUES)]


def card_summary(card: tuple[C.Color, ...]) -> str:
    """A card in one line, e.g. "white $10, green $10/5, red $6, blue $4, yellow $2"."""
    def value(v: Optional[int]) -> str:
        return f"${C.TWO_VALUE_FULL}/{C.TWO_VALUE_PARTIAL}" if v is None else f"${v}"
    return ", ".join(f"{color.value} {value(v)}" for color, v in zip(card, C.SCORING_ROW_VALUES))


def money(amount: int) -> str:
    return f"-${-amount}" if amount < 0 else f"${amount}"


SCORE_COLUMNS = ("Player", "Cash", "Island", "Leftovers", "Loans", "Total", "Factory stock (tiebreak)")


def score_rows(scores: Sequence[Score], names: Sequence[str]) -> list[tuple[str, ...]]:
    return [(names[s.player], money(s.cash), money(s.island), money(s.leftovers), money(-s.loans),
             money(s.total), str(s.factory_containers)) for s in scores]
