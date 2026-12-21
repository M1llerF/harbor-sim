from __future__ import annotations

from collections import Counter

from . import components as C
from .state import GameState, Location, LotKind, Player

ROMAN = ("I", "II", "III")


def fmt(counter: Counter) -> str:
    return "".join(c.short * counter[c] for c in C.COLORS) or "-"


def _card(p: Player) -> str:
    def value(v):
        return f"{C.TWO_VALUE_FULL}/{C.TWO_VALUE_PARTIAL}" if v is None else str(v)
    return " ".join(f"{color.short}=${value(v)}" for color, v in zip(p.scoring_card, C.SCORING_ROW_VALUES))


def _ship(state: GameState, p: Player) -> str:
    if p.ship.location is Location.HARBOR:
        return f"{state.players[p.ship.harbor_owner].color.value} harbor"
    return p.ship.location.value


def _lots(lots: dict[int, Counter]) -> str:
    return "  ".join(f"${price}:{fmt(lot):<4}" for price, lot in lots.items())


def _reserve(district) -> str:
    return f"  reserved {district.reserve_tokens}" if district.reserve_tokens else ""


def render_player(state: GameState, p: Player) -> str:
    b = p.board
    marker = ">" if p.index == state.current else " "
    next_factory = "full" if b.next_factory_cost is None else f"${b.next_factory_cost}"
    next_warehouse = "full" if b.next_warehouse_cost is None else f"${b.next_warehouse_cost}"
    return "\n".join([
        f"{marker}P{p.index} {p.color.value:<6}  cash ${p.cash}  loans {p.loans}   card [{_card(p)}]",
        f"   factories {''.join(c.short for c in b.factories):<4} (next {next_factory})"
        f"  storage {b.factory_district.used()}/{b.factory_limit}{_reserve(b.factory_district)}",
        f"     lots  {_lots(b.factory_district.lots)}",
        f"   warehouses {b.warehouses} (next {next_warehouse})"
        f"  storage {b.harbor_district.used()}/{b.harbor_limit}{_reserve(b.harbor_district)}",
        f"     lots  {_lots(b.harbor_district.lots)}",
        f"   ship at {_ship(state, p):<16} cargo {fmt(p.ship.cargo)}",
        f"   island {fmt(state.island[p.index]):<12} bank holding {fmt(state.bank.holding[p.index])}",
    ])


def render_bank(state: GameState) -> str:
    bank = state.bank
    tokens = {(a.kind, a.lot): a for a in bank.auctions}

    def cell(kind: LotKind, i: int, content: str) -> str:
        a = tokens.get((kind, i))
        return f"{ROMAN[i]}:{content}" + (f" [P{a.bidder} bids {a.bid_size}]" if a else "")

    containers = "   ".join(cell(LotKind.CONTAINER, i, fmt(lot)) for i, lot in enumerate(bank.container_lots))
    cash = "   ".join(cell(LotKind.CASH, i, f"${amount}") for i, amount in enumerate(bank.cash_lots))
    return (f"OFF-SHORE BANK   auction tokens in supply: {bank.auction_tokens}\n"
            f"   container lots  {containers}\n"
            f"   cash lots       {cash}")


def render_supply(state: GameState) -> str:
    s = state.supply
    containers = "  ".join(f"{c.short}:{s.containers[c]}" for c in C.COLORS)
    factories = "  ".join(f"{c.short}:{s.factories[c]}" for c in C.COLORS)
    return (f"SUPPLY   containers {containers}\n"
            f"         factories  {factories}   warehouses {s.warehouses}   loan cards {s.loan_cards}")


def render(state: GameState) -> str:
    status = "GAME OVER" if state.game_over else f"waiting on {state.pending}"
    header = (f"=== Turn {state.turn}  ({state.length}, {state.num_players} players)  "
              f"P{state.current} active, {state.turn_state.actions_used}/{C.ACTIONS_PER_TURN} actions  {status} ===")
    parts = [header, render_supply(state), render_bank(state)]
    if state.delivery:
        parts.append(f"DELIVERY by P{state.delivery.deliverer}  bids {state.delivery.bids}")
    parts.append("")
    parts += [render_player(state, p) + "\n" for p in state.players]
    return "\n".join(parts)
