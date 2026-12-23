"""The one selection model behind the mouse and the keyboard, inside an action's placing step.

`Selection.refresh(sprites, flow)` lists the containers the running flow's current Place step
can move now (each with `flow.targets`), grouped by the place they are in (a tray, a lot, a
holding area...). It keeps:
- `cursor`: the highlighted container (arrow keys, or the last one clicked),
- `chosen`: the containers selected to move together (Space or Ctrl+click toggles one,
  Shift+arrow or Shift+click a range, Ctrl+A or a drawn box several).
A container is an `Item(zone, token, k)`: the k-th piece like `token` in that zone, so a
selection survives a redraw. Moving the selection is one `FlowRun.group` step: each piece is
an ordinary gesture, all accepted or none."""

from __future__ import annotations

from collections import Counter
from typing import NamedTuple, Optional, Sequence

from ..interact.flow_run import FlowRun, Place
from ..interact.pieces import Token
from ..zones import Piece, ZoneId, ZoneKind
from .sprites import Sprite

K = ZoneKind
PRICED = (K.FACTORY_LOT, K.HARBOR_LOT)


class Item(NamedTuple):
    zone: ZoneId
    token: Token
    k: int  # the k-th piece like `token` in the zone, in drawing order


class Selection:
    def __init__(self) -> None:
        self.flow: Optional[FlowRun] = None
        self.groups: list[tuple[ZoneId, list[Item]]] = []  # the places with movable pieces, in reading order
        self.sprite_of: dict[Item, int] = {}
        self.cursor: Optional[Item] = None
        self.chosen: list[Item] = []
        self._targets: dict[tuple[Token, ZoneId], list[ZoneId]] = {}
        self._where: tuple[Optional[ZoneId], int] = (None, 0)  # the cursor's place and position, to follow on
        self._landed: Optional[tuple[ZoneId, Token]] = None    # where the last moved piece went
        self._dropped = False                                  # it was put there by hand
        self._waiting = 0                                      # how many pieces stood in the trays

    def refresh(self, sprites: Sequence[Sprite], flow: Optional[FlowRun]) -> None:
        """Rebuilds the movable pieces from a new drawing. New goods in a tray take the cursor, however
        they came there, for a digit prices them next. A piece dropped by hand takes it when no tray
        waits. Else the cursor stays on its piece, or moves on to the piece now at its old position in
        the same place (the next one in a tray after a placement). If that place is empty, it follows
        the piece just moved (so a second digit corrects its price). Otherwise it goes to the first
        piece of the first place, as it does when an action starts."""
        if flow is not self.flow:                      # the last action's places mean nothing in this one
            self.cursor, self._where, self._waiting = None, (None, 0), 0
            self._landed = self._landed if self._dropped else None
        self.flow = flow
        self.groups, self.sprite_of, self._targets = [], {}, {}
        if flow is None or not isinstance(flow.step, Place):
            self.cursor, self.chosen = None, []
            return
        sources: dict[ZoneKind, int] = {}
        for rank, pattern in enumerate(flow.patterns()):
            sources.setdefault(pattern.src.kind, rank)
        seen: Counter = Counter()
        found: dict[ZoneId, list[Item]] = {}
        anchor: dict[ZoneId, tuple[float, float]] = {}
        for index, sprite in enumerate(sprites):
            if sprite.token is None or sprite.zone is None or sprite.token.piece is not Piece.CONTAINER:
                continue
            if sprite.zone.kind not in sources:
                continue
            item = Item(sprite.zone, sprite.token, seen[sprite.zone, sprite.token])
            seen[sprite.zone, sprite.token] += 1
            if not self.targets(item):
                continue
            found.setdefault(sprite.zone, []).append(item)
            anchor.setdefault(sprite.zone, (sprite.y, sprite.x))
            self.sprite_of[item] = index
        # Trays first (what the step is about), then in the order of the step's patterns, lots cheapest
        # first and other places in reading order.
        order = sorted(found, key=lambda z: (z.kind is not K.IN_HAND, sources[z.kind],
                                             z.key if isinstance(z.key, int) else 0, anchor[z]))
        self.groups = [(zone, found[zone]) for zone in order]
        self.chosen = [item for item in self.chosen if item in self.sprite_of]
        waiting = sum(len(items) for zone, items in self.groups if zone.kind is K.IN_HAND)
        if waiting and (waiting > self._waiting or self._dropped):
            if self.cursor not in self.sprite_of or self.cursor.zone.kind is not K.IN_HAND:
                self.cursor = found[order[0]][0]
        elif self._dropped and self._landed_item() is not None:
            self.cursor = self._landed_item()
        elif self.cursor not in self.sprite_of:
            self.cursor = self._follow()
        self._landed, self._dropped, self._waiting = None, False, waiting
        self._remember()

    def _follow(self) -> Optional[Item]:
        zone, position = self._where
        for place, items in self.groups:
            if place == zone and items:
                return items[min(position, len(items) - 1)]
        # What was just moved, else the first place (a tray, when one has pieces).
        return self._landed_item() or (self.groups[0][1][0] if self.groups else None)

    def _landed_item(self) -> Optional[Item]:
        if self._landed is None:
            return None
        return next((item for item in reversed(self.items_in(self._landed[0])) if item.token == self._landed[1]), None)

    def dropped(self, token: Token, dst: ZoneId) -> None:
        """A piece was put down by hand, by a drag or a click."""
        self._landed, self._dropped = (dst, token), True

    def _remember(self) -> None:
        if self.cursor is not None:
            items = self.items_in(self.cursor.zone)
            self._where = (self.cursor.zone, items.index(self.cursor))

    def targets(self, item: Item) -> list[ZoneId]:
        key = (item.token, item.zone)
        if key not in self._targets:
            self._targets[key] = list(self.flow.targets(item.token, item.zone)) if self.flow is not None else []
        return self._targets[key]

    def items_in(self, zone: ZoneId) -> list[Item]:
        return next((items for place, items in self.groups if place == zone), [])

    @property
    def items(self) -> list[Item]:
        return [item for _, items in self.groups for item in items]

    def item_at(self, sprite_index: Optional[int]) -> Optional[Item]:
        return next((item for item, k in self.sprite_of.items() if k == sprite_index), None)

    def moving(self) -> list[Item]:
        """What a move applies to: the selection, else the highlighted piece."""
        return list(self.chosen) or ([self.cursor] if self.cursor is not None else [])

    def all_targets(self) -> list[ZoneId]:
        return list(dict.fromkeys(z for item in self.moving() for z in self.targets(item)))

    def _is_priced(self, item: Item) -> bool:
        return item.zone.owner == self.flow.me and any(z.kind in PRICED and z.owner == self.flow.me
                                                       for z in self.targets(item))

    def pricing(self) -> bool:
        """Whether the moving pieces are mine and go onto price lots (a digit is a price), rather than to
        be picked (from a seller, for the ship, a Bank bid or lot)."""
        return any(self._is_priced(item) for item in self.moving())

    @property
    def pickable(self) -> list[Item]:
        """The pieces to pick in a picking step."""
        return [item for item in self.items if not self._is_priced(item)]

    @property
    def by_price(self) -> bool:
        """Whether all there is to pick stands on price lots."""
        return all(item.zone.kind in PRICED for item in self.pickable)

    def by_digit(self) -> dict[int, list[Item]]:
        """What each digit picks: the containers on the lots of that price. Where there are no prices, the
        first to the tenth container (0) in reading order."""
        items, priced, found = self.pickable, self.by_price, {}
        for k, item in enumerate(items, start=1):
            if priced or k <= 10:
                found.setdefault(item.zone.key if priced else k % 10, []).append(item)
        return found

    def set_cursor(self, item: Optional[Item]) -> None:
        self.cursor = item
        self._remember()

    def step(self, delta: int) -> Optional[Item]:
        """Moves the cursor within its place (Left/Right). It does not leave the place."""
        if self.cursor is None:
            return self._first()
        items = self.items_in(self.cursor.zone)
        k = items.index(self.cursor)
        self.set_cursor(items[max(0, min(len(items) - 1, k + delta))])
        return self.cursor

    def jump(self, delta: int) -> Optional[Item]:
        """Moves the cursor to the next or previous place (Tab, Up/Down), wrapping round."""
        if not self.groups:
            return None
        if self.cursor is None:
            return self._first()
        zones = [zone for zone, _ in self.groups]
        k = zones.index(self.cursor.zone)
        self.set_cursor(self.groups[(k + delta) % len(zones)][1][0])
        return self.cursor

    def _first(self) -> Optional[Item]:
        self.set_cursor(self.groups[0][1][0] if self.groups else None)
        return self.cursor

    def toggle(self, item: Optional[Item]) -> None:
        if item is None:
            return
        if item in self.chosen:
            self.chosen.remove(item)
        else:
            self.chosen.append(item)

    def add(self, items: Sequence[Item]) -> None:
        self.chosen += [item for item in items if item not in self.chosen]

    def extend(self, delta: int) -> None:
        """Shift+arrow: selects the highlighted piece and the next one, moving onto it."""
        if self.cursor is None:
            return
        self.add([self.cursor])
        self.step(delta)
        self.add([self.cursor])

    def range_to(self, item: Item) -> None:
        """Shift+click: everything from the highlighted piece to this one, in one place."""
        if self.cursor is not None and self.cursor.zone == item.zone:
            items = self.items_in(item.zone)
            a, b = sorted((items.index(self.cursor), items.index(item)))
            self.add(items[a:b + 1])
        else:
            self.add([item])
        self.set_cursor(item)

    def select_all(self) -> None:
        """Ctrl+A: every piece in the highlighted place. Again, every piece the step can move."""
        here = self.items_in(self.cursor.zone) if self.cursor is not None else []
        alike = [item for item in self.items if not here or self._is_priced(item) == self._is_priced(here[0])]
        self.add(alike if all(item in self.chosen for item in here) else here)

    def clear(self) -> None:
        self.chosen = []

    def only(self, item: Optional[Item]) -> None:
        self.chosen = [item] if item is not None else []
        if item is not None:
            self.set_cursor(item)

    def moves(self, items: Sequence[Item], dst: Optional[ZoneId] = None, price: Optional[int] = None) -> list[tuple]:
        """The pieces as one group of gestures: to `dst`, to the lot of `price` in each piece's
        own store, or (neither) each to the one place it may go."""
        counts: Counter = Counter()
        for item in items:
            to = dst
            if price is not None:
                to = self._lot_for(item, price)
            counts[item.token, item.zone, to] += 1
            self._landed = (to, item.token) if to is not None else None
        return [(token, src, to, n) for (token, src, to), n in counts.items()]

    def _lot_for(self, item: Item, price: int) -> ZoneId:
        """The lot of that price the piece may go to, else that price in its store (the flow
        then says why not), else in the store of its targets."""
        targets = [z for z in self.targets(item) if z.kind in PRICED and z.owner == self.flow.me]
        for zone in targets:
            if zone.key == price:
                return zone
        kind = item.zone.kind if item.zone.kind in PRICED else (targets[0].kind if targets else K.FACTORY_LOT)
        return ZoneId(kind, self.flow.me, price)

    def prices(self) -> list[int]:
        """The prices a digit may name now: those of the moving pieces' target lots, and of the
        lots they are on."""
        moving = self.moving()
        return sorted({z.key for item in moving for z in self.targets(item) if z.kind in PRICED and z.owner == self.flow.me}
                      | {item.zone.key for item in moving if item.zone.kind in PRICED})
