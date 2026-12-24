"""The one selection model behind the mouse and the keyboard, inside an action's placing step.

`Selection.refresh(sprites, flow)` lists the containers the running flow's current Place step
can move now (each with `flow.targets`), grouped by the place they are in (a tray, a lot, a
holding area...). It keeps:
- `cursor`: the highlighted container (arrow keys, or the last one clicked),
- `chosen`: the containers selected to move together, as in a spreadsheet: a click, Space or Ctrl+Space toggles one,
  Shift+arrow or Shift+click makes a range from the `anchor`, with Ctrl as well to the end of the row, and Ctrl+A or a
  drawn box takes several. One that a digit chose by its price is `loose`: plain arrows take the choice along.
A row is a whole store from left to right, lot after lot. Left and Right walk along it, Up and Down to what stands above
or below, and Tab from place to place.
What already lies in a Bank bid or came aboard in this action is `returnable`: the keyboard can stand on it, but it is
never selected. Choosing it takes it back.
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
        self.at: dict[Item, tuple[float, float]] = {}      # where each piece is on the table
        self.loose = False                                 # one was chosen by its price alone: the arrows take the choice along
        self.anchor: Optional[Item] = None                 # where the range that Shift makes begins
        self._kept: list[Item] = []                        # what was selected before that range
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
        self.groups, self.sprite_of, self._targets, self.at = [], {}, {}, {}
        if flow is None or not isinstance(flow.step, Place):
            self.cursor, self.chosen, self.anchor = None, [], None
            return
        sources: dict[ZoneKind, int] = {}
        for rank, pattern in enumerate(flow.patterns()):
            sources.setdefault(pattern.src.kind, rank)
        for kind in (K.BANK_BID, K.SHIP):                  # (what can be taken back comes last)
            sources.setdefault(kind, len(sources) + len(ZoneKind))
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
            self.sprite_of[item], self.at[item] = index, (sprite.x, sprite.y)
        # Trays first (what the step is about), then in the order of the step's patterns, lots cheapest
        # first and other places in reading order.
        order = sorted(found, key=lambda z: (z.kind is not K.IN_HAND, sources[z.kind],
                                             z.key if isinstance(z.key, int) else 0, anchor[z]))
        self.groups = [(zone, found[zone]) for zone in order]
        self.chosen = [item for item in self.chosen if item in self.sprite_of]
        self.anchor = self.anchor if self.anchor in self.sprite_of else None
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
        return list(self.chosen) or ([self.cursor] if self.cursor is not None and not self.returnable(self.cursor) else [])

    def returnable(self, item: Item) -> bool:
        """Whether this action put the piece there, so that it can be taken back."""
        return self.flow is not None and bool(self.flow.draft.origins(item.token, item.zone))

    def all_targets(self) -> list[ZoneId]:
        return list(dict.fromkeys(z for item in self.moving() for z in self.targets(item)))

    def _is_priced(self, item: Item) -> bool:
        return item.zone.owner == self.flow.me and not self.returnable(item) and any(z.kind in PRICED and z.owner == self.flow.me
                                                       for z in self.targets(item))

    def pricing(self) -> bool:
        """Whether the moving pieces are mine and go onto price lots (a digit is a price), rather than to
        be picked (from a seller, for the ship, a Bank bid or lot)."""
        return any(self._is_priced(item) for item in self.moving())

    @property
    def pickable(self) -> list[Item]:
        """The pieces to pick in a picking step."""
        return [item for item in self.items if not self._is_priced(item) and not self.returnable(item)]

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
        self.cursor, self.anchor = item, None
        self._remember()

    # --- moving about --------------------------------------------------------------------------------
    def row(self, item: Item) -> list[Item]:
        """The pieces of the same store (or tray, or lot of the Bank) from left to right, lot after lot."""
        left = {zone: min(self.at[other][0] for other in items) for zone, items in self.groups}
        return sorted((other for other in self.items if (other.zone.kind, other.zone.owner) == (item.zone.kind, item.zone.owner)),
                      key=lambda other: (left[other.zone], self.at[other][1], self.at[other][0]))

    def _beside(self, dx: int, dy: int) -> Item:
        """The piece an arrow leads to, or the same one at an edge."""
        if dx:
            row = self.row(self.cursor)
            return row[max(0, min(len(row) - 1, row.index(self.cursor) + dx))]
        x, y = self.at[self.cursor]
        there = [(abs(b - y) + 2 * abs(a - x), k, item) for k, (item, (a, b)) in enumerate(self.at.items()) if (b - y) * dy > 2]
        return min(there)[2] if there else self.cursor

    def step(self, dx: int, dy: int = 0) -> Optional[Item]:
        """An arrow key. Up and Down lead to the next place where nothing stands above or below."""
        if self.cursor is None:
            return self._first()
        found = self._beside(dx, dy)
        if dy and found == self.cursor:
            return self.jump(dy)
        self.set_cursor(found)
        return self.cursor

    def jump(self, delta: int) -> Optional[Item]:
        """Moves the cursor to the next or previous place (Tab), wrapping round."""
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

    # --- selecting -----------------------------------------------------------------------------------
    def toggle(self, item: Optional[Item]) -> None:
        self.loose = False
        if item is None or self.returnable(item):
            return
        if item in self.chosen:
            self.chosen.remove(item)
        else:
            self.chosen.append(item)
        self.anchor = None

    def nearest(self, zone: ZoneId, x: float, y: float) -> Optional[Item]:
        """The piece that a click beside the pieces of a place means: the nearest one that is not selected yet."""
        found = [item for item in self.items_in(zone) if not self.returnable(item)]
        found = [item for item in found if item not in self.chosen] or found
        return min(found, key=lambda item: (self.at[item][0] - x) ** 2 + (self.at[item][1] - y) ** 2, default=None)

    def carry(self) -> None:
        """After an arrow: a loose choice goes along with the frame."""
        if self.loose and len(self.chosen) == 1 and self.cursor is not None and not self.returnable(self.cursor):
            self.chosen = [self.cursor]

    def add(self, items: Sequence[Item]) -> None:
        self.loose = False
        self.chosen += [item for item in items if item not in self.chosen and not self.returnable(item)]

    def extend(self, dx: int, dy: int = 0, far: bool = False) -> None:
        """Shift+arrow: the selection runs from where it began to the next piece, and gets shorter on the way back.
        `far`: to the end of the row, or up and down to the end of the place."""
        if self.cursor is None:
            return
        if not far:
            self.range_to(self._beside(dx, dy))
            return
        line = self.row(self.cursor) if dx else self.items_in(self.cursor.zone)
        self.range_to(line[-1 if dx + dy > 0 else 0])

    def range_to(self, item: Item) -> None:
        """Everything from where the selection began to this piece, in reading order, and what was selected before."""
        if self.cursor is None:
            self.set_cursor(item)
        if self.anchor is None:
            self.anchor, self._kept = self.cursor, list(self.chosen)
        line = [other for row in self._rows() for other in row if self._alike(other, self.anchor)]
        if item not in line:
            return
        a, b = sorted((line.index(self.anchor), line.index(item)))
        self.chosen, self.loose = list(self._kept), False
        self.add(line[a:b + 1])
        self.cursor = item
        self._remember()

    def _rows(self) -> list[list[Item]]:
        rows: dict = {}
        for item in self.items:
            rows.setdefault((item.zone.kind, item.zone.owner), item)
        return sorted((self.row(item) for item in rows.values()), key=lambda row: min(self.at[item][1] for item in row))

    def _alike(self, item: Item, other: Item) -> bool:
        """Whether two pieces go the same way: both to be priced, or both to be picked."""
        return self.returnable(item) == self.returnable(other) and self._is_priced(item) == self._is_priced(other)

    def select_all(self) -> None:
        """Ctrl+A: every piece in the highlighted place. Again, every piece the step can move."""
        here = self.items_in(self.cursor.zone) if self.cursor is not None else []
        alike = [item for item in self.items if not here or self._alike(item, here[0])]
        self.add(alike if all(item in self.chosen for item in here) else here)

    def clear(self) -> None:
        self.chosen, self.anchor = [], None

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
