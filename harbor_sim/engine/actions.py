from __future__ import annotations

from collections import Counter

from .. import components as C
from ..moves import (BuildFactory, BuildWarehouse, EndTurn, FactoryPurchase, HarborPurchase,
                     LoadFromBank, Produce, Reprice, Sail)
from ..state import GameState, Location, Player, total
from .delivery import start_delivery
from .dispatch import handle
from .errors import require


@handle.register
def _build_factory(move: BuildFactory, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    board = player.board
    cost = board.next_factory_cost
    require(cost is not None, "factory track is full")
    require(move.color not in board.factories, "already own a factory of that colour")
    require(state.supply.factories[move.color] > 0, "no factory of that colour left")
    require(player.cash >= cost, "cannot afford the factory")
    player.cash -= cost
    state.supply.factories[move.color] -= 1
    board.factories.append(move.color)


@handle.register
def _build_warehouse(move: BuildWarehouse, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    cost = player.board.next_warehouse_cost
    require(cost is not None, "warehouse track is full")
    require(state.supply.warehouses > 0, "no warehouses left")
    require(player.cash >= cost, "cannot afford the warehouse")
    player.cash -= cost
    state.supply.warehouses -= 1
    player.board.warehouses += 1


def producible_colors(state: GameState, player: Player) -> list[C.Color]:
    return [color for color in player.board.factories if state.supply.containers[color] > 0]


def production_size(state: GameState, player: Player) -> int:
    return min(player.board.factory_space, len(producible_colors(state, player)))


def would_end_game(state: GameState, produced: Counter) -> bool:
    remaining = state.supply.containers - produced
    return sum(1 for color in C.COLORS if remaining[color] <= 0) >= 2


@handle.register
def _produce(move: Produce, state: GameState, decision) -> None:
    player, turn = state.players[decision.actor], state.turn_state
    district = player.board.factory_district
    stored, arranged = district.contents(), move.layout.counter()
    produced = arranged - stored
    require(not turn.produced, "already produced this turn")
    require(player.cash >= C.UNION_WAGE, "cannot pay union wages")
    require(all(arranged[color] >= n for color, n in stored.items()), "layout must keep every stored container")
    require(move.layout.prices() <= set(district.prices), "layout uses a lot that does not exist")
    require(all(n == 1 and color in producible_colors(state, player) for color, n in produced.items()),
            "each factory produces one container of its colour")
    require(total(produced) == production_size(state, player), "must produce as many containers as possible")
    require(not (turn.called_bank and would_end_game(state, produced)),
            "cannot end the game on a turn you called the Bank")

    player.cash -= C.UNION_WAGE
    state.players[state.right_of(player.index)].cash += C.UNION_WAGE
    state.supply.containers.subtract(produced)
    district.arrange(move.layout)
    turn.produced = True


@handle.register
def _factory_purchase(move: FactoryPurchase, state: GameState, decision) -> None:
    buyer = state.players[decision.actor]
    require(move.seller in state.opponents(buyer.index), "must buy from an opponent")
    seller = state.players[move.seller]
    source, harbor = seller.board.factory_district, buyer.board.harbor_district
    require(len(move.bought) > 0, "must buy at least one container")
    require(source.holds(move.bought), "those containers are not for sale")
    require(buyer.cash >= move.bought.cost(), "cannot afford those containers")
    require(len(move.bought) <= buyer.board.harbor_space, "not enough harbor storage")
    require(harbor.is_arrangement(move.harbor, harbor.contents() + move.bought.counter()),
            "harbor layout must hold its containers plus those bought")

    source.remove(move.bought)
    buyer.cash -= move.bought.cost()
    seller.cash += move.bought.cost()
    harbor.arrange(move.harbor)


def _check_harbor_purchase(state: GameState, buyer: Player, owner: int, move: HarborPurchase) -> None:
    require(owner in state.opponents(buyer.index), "must buy from an opponent's harbor")
    require(len(move.bought) > 0, "must buy at least one container")
    require(state.players[owner].board.harbor_district.holds(move.bought), "those containers are not for sale")
    require(buyer.cash >= move.bought.cost(), "cannot afford those containers")
    require(len(move.bought) <= buyer.ship.space, "not enough room on the ship")


def _harbor_purchase(state: GameState, buyer: Player, owner: int, move: HarborPurchase) -> None:
    state.players[owner].board.harbor_district.remove(move.bought)
    buyer.cash -= move.bought.cost()
    state.players[owner].cash += move.bought.cost()
    buyer.ship.cargo.update(move.bought.counter())


def _check_load(state: GameState, player: Player, move: LoadFromBank) -> None:
    holding = state.bank.holding[player.index]
    require(len(move.containers) > 0, "must load at least one container")
    require(all(holding[color] >= n for color, n in move.containers.items), "those containers are not in your holding area")
    require(len(move.containers) <= player.ship.space, "not enough room on the ship")


def _load(state: GameState, player: Player, move: LoadFromBank) -> None:
    state.bank.holding[player.index].subtract(move.containers.counter())
    player.ship.cargo.update(move.containers.counter())


@handle.register
def _harbor_purchase_action(move: HarborPurchase, state: GameState, decision) -> None:
    buyer = state.players[decision.actor]
    require(buyer.ship.location is Location.HARBOR, "ship is not docked at a harbor")
    _check_harbor_purchase(state, buyer, buyer.ship.harbor_owner, move)
    _harbor_purchase(state, buyer, buyer.ship.harbor_owner, move)


@handle.register
def _load_action(move: LoadFromBank, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    require(player.ship.location is Location.BANK, "ship is not at the Off-Shore Bank")
    _check_load(state, player, move)
    _load(state, player, move)


ANCHORS = {Location.HARBOR: HarborPurchase, Location.BANK: LoadFromBank}


@handle.register
def _sail(move: Sail, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    ship = player.ship
    if ship.location is not Location.OCEAN:
        require(move == Sail(Location.OCEAN), "a docked ship can only sail to the ocean")
        ship.location, ship.harbor_owner = Location.OCEAN, None
        return

    require(move.to is not Location.OCEAN, "already in the ocean")
    require((move.owner is not None) == (move.to is Location.HARBOR), "only a harbor has an owner")
    require(move.anchor is None or isinstance(move.anchor, ANCHORS.get(move.to, ())),
            "that anchor action is not available there")
    if move.to is Location.HARBOR:
        require(move.owner in state.opponents(player.index), "can only sail to an opponent's harbor")
        if move.anchor:
            _check_harbor_purchase(state, player, move.owner, move.anchor)
    elif move.to is Location.BANK and move.anchor:
        _check_load(state, player, move.anchor)
    elif move.to is Location.CONTAINER_ISLAND:
        require(total(ship.cargo) > 0, "nothing to deliver")

    ship.location, ship.harbor_owner = move.to, move.owner
    if isinstance(move.anchor, HarborPurchase):
        _harbor_purchase(state, player, move.owner, move.anchor)
    elif isinstance(move.anchor, LoadFromBank):
        _load(state, player, move.anchor)
    elif move.to is Location.CONTAINER_ISLAND:
        start_delivery(state, player.index)


@handle.register
def _reprice(move: Reprice, state: GameState, decision) -> None:
    district = state.players[decision.actor].board.district(move.side)
    require(district.is_arrangement(move.layout, district.contents()), "layout must hold exactly the stored containers")
    district.arrange(move.layout)


@handle.register
def _end_turn(move: EndTurn, state: GameState, decision) -> None:
    state.turn_state.ended = True
