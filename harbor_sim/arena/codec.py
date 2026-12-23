"""Moves as JSON, decoded against a strict schema.

A bot sends moves as JSON, never pickle, so a bot cannot run code in the referee. Anything outside
the schema raises `CodecError`. Legality is left to the engine."""

from __future__ import annotations

import json
from typing import Any, Callable

from .. import moves as M
from ..components import Color
from ..containers import Bag, Lots
from ..state import Location, Side

MAX_MESSAGE_BYTES = 64 * 1024
MAX_ITEMS = 64
MAX_INT = 10_000


class CodecError(ValueError):
    pass


def _int(value: Any) -> int:
    if type(value) is not int or abs(value) > MAX_INT:
        raise CodecError(f"expected an integer, got {value!r}")
    return value


def _optional(decode: Callable) -> Callable:
    return lambda value: None if value is None else decode(value)


def _enum(enum) -> Callable:
    def decode(value: Any):
        try:
            return enum(value)
        except (ValueError, TypeError):
            raise CodecError(f"not a {enum.__name__}: {value!r}") from None
    return decode


_color = _enum(Color)


def _items(value: Any, width: int) -> list[list]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise CodecError(f"expected a list of at most {MAX_ITEMS} items")
    for item in value:
        if not isinstance(item, list) or len(item) != width:
            raise CodecError(f"expected items of length {width}, got {item!r}")
    return value


def _lots(value: Any) -> Lots:
    counts: dict[int, dict[Color, int]] = {}
    for price, color, n in _items(value, 3):
        lot = counts.setdefault(_int(price), {})
        lot[_color(color)] = lot.get(_color(color), 0) + _int(n)
    return Lots.of(counts)


def _bag(value: Any) -> Bag:
    counts: dict[Color, int] = {}
    for color, n in _items(value, 2):
        counts[_color(color)] = counts.get(_color(color), 0) + _int(n)
    return Bag.of(counts)


def _colors(value: Any) -> tuple[Color, ...]:
    if not isinstance(value, list) or len(value) > MAX_ITEMS:
        raise CodecError("expected a list of colours")
    return tuple(_color(c) for c in value)


def _seized(value: Any) -> tuple[tuple[Color, int | None], ...]:
    return tuple((_color(color), _optional(_int)(price)) for color, price in _items(value, 2))


def _nested(*allowed: type) -> Callable:
    names = {cls.__name__ for cls in allowed}

    def decode(value: Any):
        if not isinstance(value, dict) or value.get("type") not in names:
            raise CodecError(f"expected one of {sorted(names)}")
        return _decode(value)
    return decode


SCHEMA: dict[type, dict[str, Callable]] = {
    M.BuildFactory: {"color": _color},
    M.BuildWarehouse: {},
    M.Produce: {"layout": _lots},
    M.FactoryPurchase: {"seller": _int, "bought": _lots, "harbor": _lots},
    M.HarborPurchase: {"bought": _lots},
    M.LoadFromBank: {"containers": _bag},
    M.Sail: {"to": _enum(Location), "owner": _optional(_int),
             "anchor": _optional(_nested(M.HarborPurchase, M.LoadFromBank))},
    M.Reprice: {"side": _enum(Side), "layout": _lots},
    M.CashBid: {"amount": _int},
    M.ContainerBid: {"factory": _lots, "harbor": _lots},
    M.StartBankAuction: {"lot": _int, "bid": _nested(M.CashBid, M.ContainerBid)},
    M.RaiseBankBid: {"bid": _nested(M.CashBid, M.ContainerBid)},
    M.TakeLoan: {},
    M.RepayLoan: {},
    M.EndTurn: {},
    M.Bid: {"amount": _int, "loans": _int},
    M.AcceptBid: {"winner": _int},
    M.BuyOut: {"loans": _int},
    M.Reshelve: {"factory": _lots, "harbor": _lots},
    M.PlaceInBank: {"order": _colors},
    M.Seize: {"taken": _seized},
}
_BY_NAME = {cls.__name__: cls for cls in SCHEMA}
TOP_LEVEL = frozenset(SCHEMA) - {M.CashBid, M.ContainerBid}


def _encode_value(value: Any) -> Any:
    if isinstance(value, Lots):
        return [[price, color.value, n] for price, color, n in value.items]
    if isinstance(value, Bag):
        return [[color.value, n] for color, n in value.items]
    if type(value) in SCHEMA:
        return encode_move(value)
    if isinstance(value, (Color, Location, Side)):
        return value.value
    if isinstance(value, tuple):
        return [_encode_value(v) for v in value]
    return value


def encode_move(move: M.Move) -> dict:
    if type(move) not in SCHEMA:
        raise CodecError(f"not a move: {move!r}")
    encoded = {"type": type(move).__name__}
    for name in SCHEMA[type(move)]:
        encoded[name] = _encode_value(getattr(move, name))
    return encoded


def _decode(obj: dict):
    cls = _BY_NAME.get(obj.get("type")) if isinstance(obj, dict) else None
    if cls is None:
        raise CodecError(f"unknown move: {obj!r:.200}")
    fields = SCHEMA[cls]
    extra = set(obj) - set(fields) - {"type"}
    if extra:
        raise CodecError(f"unexpected fields {sorted(extra)}")
    kwargs = {name: decode(obj[name]) for name, decode in fields.items() if name in obj}
    try:
        return cls(**kwargs)
    except TypeError as error:
        raise CodecError(str(error)) from None


def decode_move(obj: Any) -> M.Move:
    try:
        move = _decode(obj)
    except CodecError:
        raise
    except Exception as error:  # malformed nesting of any kind
        raise CodecError(f"malformed move: {error}") from None
    if type(move) not in TOP_LEVEL:
        raise CodecError(f"{type(move).__name__} is not a move on its own")
    return move


def dumps(obj: Any) -> bytes:
    return json.dumps(obj, separators=(",", ":")).encode()


def loads(data: bytes) -> Any:
    if len(data) > MAX_MESSAGE_BYTES:
        raise CodecError("message too large")
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError) as error:
        raise CodecError(f"bad JSON: {error}") from None
