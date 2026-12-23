"""Final scores and winners."""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass

from .. import components as C
from ..components import Color
from ..state import GameState, total
from ..zones import ZoneKind, container_zones, count_containers, leftover_value


@dataclass(frozen=True)
class Score:
    player: int
    cash: int
    island: int
    leftovers: int
    loans: int
    factory_containers: int

    @property
    def total(self) -> int:
        return self.cash + self.island + self.leftovers - self.loans


def card_values(card: tuple[Color, ...], collected_every_color: bool) -> dict[Color, int]:
    two_value = C.TWO_VALUE_FULL if collected_every_color else C.TWO_VALUE_PARTIAL
    return {color: two_value if value is None else value
            for color, value in zip(card, C.SCORING_ROW_VALUES)}


def island_value(card: tuple[Color, ...], containers: Counter) -> int:
    if total(containers) == 0:
        return 0
    values = card_values(card, all(containers[c] > 0 for c in C.COLORS))
    most = max(containers.values())
    tied = [c for c in C.COLORS if containers[c] == most]
    two_value_color = card[1]
    discarded = two_value_color if two_value_color in tied else min(tied, key=values.get)
    return sum(values[c] * n for c, n in containers.items() if c != discarded)


def final_scores(state: GameState) -> list[Score]:
    return [Score(
        player=p.index,
        cash=p.cash,
        island=island_value(p.scoring_card, state.island[p.index]),
        leftovers=leftovers(state, p.index),
        loans=C.LOAN_END_PENALTY * p.loans,
        factory_containers=count_containers(state, p.index, ZoneKind.FACTORY_LOT),
    ) for p in state.players]


def leftovers(state: GameState, player: int) -> int:
    """Containers left in the player's zones that have a leftover value."""
    return sum((leftover_value(zone.kind) or 0) * total(contents)
               for zone, contents in container_zones(state, player))


def winners(scores: list[Score]) -> list[int]:
    best = max((s.total, s.factory_containers) for s in scores)
    return [s.player for s in scores if (s.total, s.factory_containers) == best]
