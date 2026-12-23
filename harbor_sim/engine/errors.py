"""How a rule refuses a move."""


class IllegalMove(Exception):
    pass


def require(condition: bool, reason: str) -> None:
    if not condition:
        raise IllegalMove(reason)
