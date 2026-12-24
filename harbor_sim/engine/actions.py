"""The actions of a turn: build, produce, buy, load, sail and reprice."""

from __future__ import annotations

from collections import Counter

from .. import components as C
from ..moves import (BuildFactory, BuildWarehouse, EndTurn, FactoryPurchase, HarborPurchase,
                     LoadFromBank, Produce, Reprice, Sail)
from ..state import GameState, Location, Player, Side, total
from ..zones import SUPPLY, Piece, holding, lot, purse, ship
from . import ledger
from .delivery import start_delivery
from .dispatch import handle
from .errors import require


@handle.register
def _build_factory(move: BuildFactory, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    board = player.board
    cost = board.next_factory_cost
    require(cost is not None, "you have built every factory you can")
    require(move.color not in board.factories, "you have a factory of that colour already")
    require(state.supply.factories[move.color] > 0, "no factory of that colour is left")
    require(ledger.can_afford(state, purse(player.index), cost), "you cannot afford the factory")
    ledger.build(state, player.index, Piece.FACTORY, cost, move.color)


@handle.register
def _build_warehouse(move: BuildWarehouse, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    cost = player.board.next_warehouse_cost
    require(cost is not None, "you have built every warehouse you can")
    require(state.supply.warehouses > 0, "no warehouse is left")
    require(ledger.can_afford(state, purse(player.index), cost), "you cannot afford the warehouse")
    ledger.build(state, player.index, Piece.WAREHOUSE, cost)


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
    require(not turn.produced, "you have already made goods this turn")
    require(ledger.can_afford(state, purse(player.index), C.UNION_WAGE), "you cannot pay the wage that making goods costs")
    require(all(arranged[color] >= n for color, n in stored.items()), "every container you had must stay in your store")
    require(move.layout.prices() <= set(district.prices), "that price is not on your board")
    require(all(n == 1 and color in producible_colors(state, player) for color, n in produced.items()),
            "each of your factories makes one container of its own colour")
    require(total(produced) == production_size(state, player), "you have to make as many containers as you can")
    require(not (turn.called_bank and would_end_game(state, produced)),
            "making goods now would end the game, which is not allowed in a turn in which you called the Bank")

    ledger.pay(state, purse(player.index), purse(state.right_of(player.index)), C.UNION_WAGE)
    ledger.arrange(state, player.index, Side.FACTORY, move.layout, [(SUPPLY, produced)])
    turn.produced = True


@handle.register
def _factory_purchase(move: FactoryPurchase, state: GameState, decision) -> None:
    buyer = state.players[decision.actor]
    require(ledger.is_opponent(state, buyer.index, move.seller), "you can only buy from a rival")
    source, harbor = state.players[move.seller].board.factory_district, buyer.board.harbor_district
    cost = move.bought.cost()
    require(len(move.bought) > 0, "choose at least one container to buy")
    require(source.holds(move.bought), "those containers are not for sale at that price")
    require(ledger.can_afford(state, purse(buyer.index), cost), "you cannot afford those containers")
    require(ledger.has_room(state, lot(Side.HARBOR, buyer.index), len(move.bought)), "your harbor store has no room for them")
    require(harbor.is_arrangement(move.harbor, harbor.contents() + move.bought.counter()),
            "harbor layout must hold its containers plus those bought")

    ledger.pay(state, purse(buyer.index), purse(move.seller), cost)
    bought = [(lot(Side.FACTORY, move.seller, price), colors) for price, colors in move.bought.by_price().items()]
    ledger.arrange(state, buyer.index, Side.HARBOR, move.harbor, bought)


def _check_harbor_purchase(state: GameState, buyer: Player, owner: int, move: HarborPurchase) -> None:
    require(ledger.is_opponent(state, buyer.index, owner), "your ship can only buy in a rival's harbor")
    require(len(move.bought) > 0, "choose at least one container to buy")
    require(state.players[owner].board.harbor_district.holds(move.bought), "those containers are not for sale at that price")
    require(ledger.can_afford(state, purse(buyer.index), move.bought.cost()), "you cannot afford those containers")
    require(ledger.has_room(state, ship(buyer.index), len(move.bought)), "your ship has no room for them")


def _harbor_purchase(state: GameState, buyer: Player, owner: int, move: HarborPurchase) -> None:
    for price, colors in move.bought.by_price().items():
        ledger.transfer(state, lot(Side.HARBOR, owner, price), ship(buyer.index), colors)
    ledger.pay(state, purse(buyer.index), purse(owner), move.bought.cost())


def _check_load(state: GameState, player: Player, move: LoadFromBank) -> None:
    require(len(move.containers) > 0, "choose at least one container to load")
    require(ledger.holds(state, holding(player.index), move.containers.counter()),
            "those containers do not wait for you at the Bank")
    require(ledger.has_room(state, ship(player.index), len(move.containers)), "your ship has no room for them")


def _load(state: GameState, player: Player, move: LoadFromBank) -> None:
    ledger.transfer(state, holding(player.index), ship(player.index), move.containers.counter())


@handle.register
def _harbor_purchase_action(move: HarborPurchase, state: GameState, decision) -> None:
    buyer = state.players[decision.actor]
    require(buyer.ship.location is Location.HARBOR, "your ship must be in a rival's harbor to buy there")
    _check_harbor_purchase(state, buyer, buyer.ship.harbor_owner, move)
    _harbor_purchase(state, buyer, buyer.ship.harbor_owner, move)


@handle.register
def _load_action(move: LoadFromBank, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    require(player.ship.location is Location.BANK, "your ship must be at the Off-Shore Bank to load")
    _check_load(state, player, move)
    _load(state, player, move)


ANCHORS = {Location.HARBOR: HarborPurchase, Location.BANK: LoadFromBank}


@handle.register
def _sail(move: Sail, state: GameState, decision) -> None:
    player = state.players[decision.actor]
    if player.ship.location is not Location.OCEAN:
        require(move == Sail(Location.OCEAN), "a ship in port has to sail out to the open sea first")
        ledger.move_ship(state, player.index, Location.OCEAN)
        return

    require(move.to is not Location.OCEAN, "your ship is at sea already")
    require((move.owner is not None) == (move.to is Location.HARBOR), "only a harbor has an owner")
    require(move.anchor is None or isinstance(move.anchor, ANCHORS.get(move.to, ())),
            "your ship cannot do that where it arrives")
    if move.to is Location.HARBOR:
        require(ledger.is_opponent(state, player.index, move.owner), "you can only sail to a rival's harbor")
        if move.anchor:
            _check_harbor_purchase(state, player, move.owner, move.anchor)
    elif move.to is Location.BANK and move.anchor:
        _check_load(state, player, move.anchor)
    elif move.to is Location.CONTAINER_ISLAND:
        require(total(player.ship.cargo) > 0, "your ship is empty, so there is nothing to sell")

    ledger.move_ship(state, player.index, move.to, move.owner)
    if isinstance(move.anchor, HarborPurchase):
        _harbor_purchase(state, player, move.owner, move.anchor)
    elif isinstance(move.anchor, LoadFromBank):
        _load(state, player, move.anchor)
    elif move.to is Location.CONTAINER_ISLAND:
        start_delivery(state, player.index)


@handle.register
def _reprice(move: Reprice, state: GameState, decision) -> None:
    district = state.players[decision.actor].board.district(move.side)
    require(district.is_arrangement(move.layout, district.contents()), "every container must stay in its store")
    ledger.arrange(state, decision.actor, move.side, move.layout)


@handle.register
def _end_turn(move: EndTurn, state: GameState, decision) -> None:
    state.turn_state.ended = True
