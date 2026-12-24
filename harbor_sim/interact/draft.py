"""The step validator: the preview of one flow, and the one check every gesture goes through.

`Draft(view)` belongs to the player whose PlayerView it is. `preview` is a clone of the view's
state, and `trays` hold the containers the flow keeps beside a board (new, bought, returned or
bid containers). A gesture is judged against the patterns the current flow step allows
(`check`): it is my decision, the piece can be moved by hand and is mine if it has an owner,
the destination accepts it and exists, the source holds it, a pattern fits (kinds, keys,
owners, `when`), there is room, and I can pay the pattern's price. An accepted gesture is
applied to the preview through the same ledger functions the engine uses."""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Mapping, NamedTuple, Optional

from ..containers import Lots
from ..engine import IllegalMove, ledger
from ..state import GameState, Side
from ..view import PlayerView
from ..zones import ZONE_KINDS, Piece, ZoneId, ZoneKind, bank_bid, in_hand, purse, zones_of
from .pieces import PIECE_KINDS, Token, count_in
from .reasons import dear, full
from .specs import Pattern, owner_fits

__all__ = ["Draft", "Gesture", "Verdict", "full"]

LOT_SIDES = {ZoneKind.FACTORY_LOT: Side.FACTORY, ZoneKind.HARBOR_LOT: Side.HARBOR}
TRAY_KINDS = (ZoneKind.IN_HAND, ZoneKind.BANK_BID)


class Verdict(NamedTuple):
    ok: bool
    reason: str = ""

    def __bool__(self) -> bool:
        return self.ok


OK = Verdict(True)


class Gesture(NamedTuple):
    token: Token
    src: ZoneId
    dst: ZoneId
    count: int


class Draft:
    def __init__(self, view: PlayerView, chosen: Optional[dict] = None):
        self.view = view
        self.me = view.viewer
        self.decision = view.pending
        self.chosen = {} if chosen is None else chosen  # the flow's choices, for Owner.SELLER
        self.preview: GameState = view.state.clone()
        self.trays: dict[ZoneId, Counter] = {}
        self.gestures: list[Gesture] = []
        self._zones: Optional[set[ZoneId]] = None

    @property
    def staged(self) -> dict[ZoneId, Counter]:
        """The trays' contents, for drawing."""
        return {zone: +pieces for zone, pieces in self.trays.items() if +pieces}

    @property
    def cost(self) -> int:
        return self.view.me.cash - self.preview.players[self.me].cash

    def turn_reason(self) -> Optional[str]:
        if self.view.state.game_over or self.decision is None:
            return "The game is over."
        if self.decision.actor != self.me:
            return "It is not your turn to decide."
        return None

    def is_tray(self, zone: ZoneId) -> bool:
        return zone.kind in TRAY_KINDS and zone.owner == self.me

    def fit(self, patterns: Iterable[Pattern], token: Token, src: ZoneId, dst: ZoneId) -> list[Pattern] | str:
        """The patterns this gesture fits, or the reason it fits none."""
        state, me, decision, chosen = self.preview, self.me, self.decision, self.chosen
        if token.owner is not None and token.owner != me:
            return f"that {token.piece.value} is not yours"
        pairs = [p for p in patterns if p.piece is token.piece and p.src.kind is src.kind and p.dst.kind is dst.kind]
        if not pairs:
            return f"a {token.piece.value} cannot go from a {src.kind.value} to a {dst.kind.value} now"
        pairs = [p for p in pairs if (p.src.keys is None or src.key in p.src.keys)
                 and (p.dst.keys is None or dst.key in p.dst.keys)]
        if not pairs:
            return f"it cannot go from that {src.kind.value} to that {dst.kind.value}"
        fitting = [p for p in pairs if owner_fits(p.dst.owner, state, me, decision, dst.owner, chosen)]
        if not fitting:
            return f"that {dst.kind.value} is not {pairs[0].dst.owner.value}"
        pairs = [p for p in fitting if owner_fits(p.src.owner, state, me, decision, src.owner, chosen)]
        if not pairs:
            return f"you cannot take from that {src.kind.value}"
        unmet = [p.unmet for p in pairs if p.when is not None and not p.when(state, me)]
        pairs = [p for p in pairs if p.when is None or p.when(state, me)]
        return pairs or unmet[0]

    def check(self, token: Token, src: ZoneId, dst: ZoneId, count: int, patterns: Iterable[Pattern]) -> Verdict:
        """Would this gesture be accepted? Changes nothing."""
        return self._judge(token, src, dst, count, patterns)[0]

    def try_gesture(self, token: Token, src: ZoneId, dst: ZoneId, count: int,
                    patterns: Iterable[Pattern]) -> Verdict:
        """Moves `count` pieces like `token` from src to dst in the preview, or says why not."""
        verdict, payment = self._judge(token, src, dst, count, patterns)
        if not verdict:
            return verdict
        trial = self.preview.clone()
        trays = {zone: Counter(pieces) for zone, pieces in self.trays.items()}
        try:
            self._move(trial, trays, token, src, dst, count)
            if payment and payment[1]:
                ledger.pay(trial, purse(self.me), *payment)
        except IllegalMove as error:
            return Verdict(False, str(error))
        self.preview, self.trays, self._zones = trial, trays, None
        self.gestures.append(Gesture(token, src, dst, count))
        return OK

    def origins(self, token: Token, zone: ZoneId) -> list[ZoneId]:
        """Where the pieces like `token` came from that this flow put into a Bank bid or onto my ship, the latest first."""
        if zone.owner != self.me or zone.kind not in (ZoneKind.BANK_BID, ZoneKind.SHIP):
            return []
        return list(dict.fromkeys(g.src for g in reversed(self.gestures) if g.token == token and g.dst == zone))

    def take_back(self, token: Token, zone: ZoneId, origin: ZoneId, patterns: Iterable[Pattern]) -> None:
        """Puts one such piece back where it came from, and its price with it."""
        k = max(k for k, g in enumerate(self.gestures) if (g.token, g.src, g.dst) == (token, origin, zone))
        price = next((p.price for p in patterns if p.src.kind is origin.kind and p.dst.kind is zone.kind), None)
        if price is not None:
            payee, amount = price(self.preview, self.me, origin, 1)
            ledger.pay(self.preview, payee, purse(self.me), amount)
        self._move(self.preview, self.trays, token, zone, origin, 1)
        self._zones = None
        self.gestures[k] = self.gestures[k]._replace(count=self.gestures[k].count - 1)
        self.gestures = [g for g in self.gestures if g.count]

    def targets(self, token: Token, src: ZoneId, patterns: Iterable[Pattern], count: int = 1) -> list[ZoneId]:
        """Every zone that would accept this piece from src now, for highlighting."""
        patterns = tuple(patterns)
        return [zone for zone in self.drop_zones(patterns) if self.check(token, src, zone, count, patterns)]

    def drop_zones(self, patterns: Iterable[Pattern] = ()) -> list[ZoneId]:
        """Every zone a piece could be dropped on: the preview's zones, my Bank bid, my trays,
        and the trays the patterns fill."""
        own_bids = [bank_bid(self.me, side) for side in Side]
        declared = [ZoneId(p.dst.kind, self.me, key) for p in patterns
                    if p.dst.kind is ZoneKind.IN_HAND and p.dst.keys for key in p.dst.keys]
        return list(dict.fromkeys([*zones_of(self.preview), *own_bids, *self.trays, *declared]))

    def held(self, zone: ZoneId) -> Counter:
        """Containers in a zone of the preview, or in one of my trays."""
        if self.is_tray(zone):
            return Counter(self.trays.get(zone, ()))
        rules = ZONE_KINDS[zone.kind]
        if rules.containers is None:
            return Counter()
        try:
            return Counter(rules.containers(self.preview, zone))
        except KeyError:  # a lot price that district does not have
            return Counter()

    def _judge(self, token: Token, src: ZoneId, dst: ZoneId, count: int,
               patterns: Iterable[Pattern]) -> tuple[Verdict, Optional[tuple[ZoneId, int]]]:
        reason = self.turn_reason()
        if reason:
            return Verdict(False, reason), None
        piece = token.piece
        if not PIECE_KINDS[piece].draggable:
            return Verdict(False, f"a {piece.value} is not moved by hand"), None
        if count < 1:
            return Verdict(False, "move at least one piece"), None
        if src == dst:
            return Verdict(False, "the piece is already there"), None
        if piece not in ZONE_KINDS[dst.kind].accepts:
            return Verdict(False, f"a {dst.kind.value} cannot take a {piece.value}"), None
        if not (self.is_tray(dst) or self._exists(dst)):
            return Verdict(False, f"there is no such {dst.kind.value}"), None
        held = self.held(src)[token.color] if piece is Piece.CONTAINER else count_in(self.preview, src, token)
        if held < count:
            return Verdict(False, f"the {src.kind.value} does not hold {'that' if count == 1 else 'those'}"), None
        found = self.fit(patterns, token, src, dst)
        if isinstance(found, str):
            return Verdict(False, found), None
        same_group = dst.kind in LOT_SIDES and (src.kind, src.owner) == (dst.kind, dst.owner)
        if not same_group and not self.is_tray(dst) and not ledger.has_room(self.preview, dst, count):
            return Verdict(False, full(self.preview, self.me, dst, self.trays, count) or f"no room in the {dst.kind.value}"), None
        payment = None
        if found[0].price is not None:
            payment = found[0].price(self.preview, self.me, src, count)
            if not ledger.can_afford(self.preview, purse(self.me), payment[1]):
                return Verdict(False, dear(payment[1], self.preview.players[self.me].cash)), None
        return OK, payment

    def _exists(self, zone: ZoneId) -> bool:
        if self._zones is None:
            self._zones = set(zones_of(self.preview))
        return zone in self._zones

    def _move(self, state: GameState, trays: dict[ZoneId, Counter], token: Token,
              src: ZoneId, dst: ZoneId, count: int) -> None:
        bag = {token.color: count}
        if self.is_tray(src) and self.is_tray(dst):
            pass
        elif self.is_tray(dst):
            ledger.transfer(state, src, in_hand(self.me), bag)  # leaves the board, held by the tray
        elif self.is_tray(src):
            ledger.transfer(state, in_hand(self.me), dst, bag)  # comes onto the board from the tray
        elif dst.kind in LOT_SIDES and (src.kind, src.owner) == (dst.kind, dst.owner):
            _shift(state, src, dst, bag)
        else:
            ledger.transfer(state, src, dst, bag)
        if self.is_tray(src):
            trays[src][token.color] -= count
        if self.is_tray(dst):
            trays.setdefault(dst, Counter())[token.color] += count

    def fill_tray(self, src: ZoneId, dst: ZoneId, bag: Mapping) -> None:
        """An automatic step: containers go from a zone (or another tray) into a tray, with no gesture."""
        for color, n in bag.items():
            if n:
                self._move(self.preview, self.trays, Token(Piece.CONTAINER, color), src, dst, n)
        self._zones = None


def _shift(state: GameState, src: ZoneId, dst: ZoneId, bag: dict) -> None:
    """Moves containers between two lots of one district, which needs no free room."""
    district = state.players[src.owner].board.district(LOT_SIDES[src.kind])
    lots = {price: Counter(lot) for price, lot in district.lots.items()}
    for color, n in bag.items():
        lots[src.key][color] -= n
        lots[dst.key][color] += n
    ledger.arrange(state, src.owner, LOT_SIDES[src.kind], Lots.of(lots))
