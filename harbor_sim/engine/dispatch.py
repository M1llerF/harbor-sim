"""Sends each move to the rule registered for its type."""

from functools import singledispatch

from .errors import IllegalMove


@singledispatch
def handle(move, state, decision) -> None:
    raise IllegalMove(f"unknown move {move!r}")
