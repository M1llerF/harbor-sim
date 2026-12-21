"""Draws the table on a tk Canvas from a GameState the human may see (a view, or the full
state when spectating). Simple original shapes: coloured squares, labelled boxes, a hull."""

from __future__ import annotations

import tkinter as tk
from collections import Counter
from typing import Optional, Sequence

from .. import components as C
from ..components import Color, PlayerColor
from ..state import GameState, Location, LotKind, Player, total
from .describe import ROMAN, scoring_card_rows

CONTAINER_FILL = {Color.WHITE: "#f4f4f0", Color.GREEN: "#3f9b4f", Color.RED: "#cf3f3f",
                  Color.BLUE: "#3b6cc9", Color.YELLOW: "#e9c43a"}
PLAYER_FILL = {PlayerColor.ORANGE: "#e8862a", PlayerColor.PURPLE: "#8a52c2", PlayerColor.TEAL: "#1f9e9a",
               PlayerColor.PINK: "#e06aa8", PlayerColor.BLACK: "#3a3a3a"}

FAMILY = "Segoe UI"
# Font sizes in pixels at zoom 1 (negative tk sizes are pixels), so text scales with the shapes.
SMALL, FONT, BOLD, TITLE = (11, False), (12, False), (13, True), (15, True)

BOARD_WIDTH = 900
BOARD_HEIGHT = 158
TOP_HEIGHT = 200
BLOCK = 13


class TablePainter:
    def __init__(self, canvas: tk.Canvas):
        self.canvas = canvas
        self.zoom = 1.0

    def paint(self, state: GameState, names: Sequence[str], viewer: Optional[int],
              sealed_bidders: Sequence[int] = (), zoom: float = 1.0) -> None:
        """Draws in unit coordinates, then scales everything by `zoom`."""
        c = self.canvas
        self.zoom = zoom
        c.delete("all")
        self._bank(state, names, 10, 10)
        self._supply(state, 600, 10)
        self._delivery(state, names, sealed_bidders, 10, 172)
        actor = None if state.game_over or state.pending is None else state.pending.actor
        y = TOP_HEIGHT
        for player in state.players:
            self._player_board(state, player, names, 10, y, is_viewer=player.index == viewer,
                               is_actor=player.index == actor)
            y += BOARD_HEIGHT + 8
        c.scale("all", 0, 0, zoom, zoom)
        c.configure(scrollregion=(0, 0, (BOARD_WIDTH + 20) * zoom, (y + 10) * zoom))

    def font(self, style: tuple[int, bool]) -> tuple:
        return scaled_font(style, self.zoom)

    def block(self, x: float, y: float, color: Color, size: int = BLOCK, label: str = "") -> None:
        self.canvas.create_rectangle(x, y, x + size, y + size, fill=CONTAINER_FILL[color], outline="#444")
        if label:
            self.canvas.create_text(x + size / 2, y + size / 2, text=label, font=self.font(SMALL))

    def blocks(self, x: float, y: float, counts: Counter, per_row: int, size: int = BLOCK) -> None:
        for k, color in enumerate(color for color in C.COLORS for _ in range(counts[color])):
            row, col = divmod(k, per_row)
            self.block(x + col * (size + 2), y + row * (size + 2), color, size)

    def counted_blocks(self, x: float, y: float, counts: Counter, empty: str = "-") -> float:
        """A block and "xN" per colour present, in a row; returns the x after the last one."""
        c = self.canvas
        if total(counts) == 0:
            c.create_text(x, y + BLOCK / 2, text=empty, anchor="w", font=self.font(FONT), fill="#777")
            return x + 12
        for color in C.COLORS:
            if counts[color]:
                self.block(x, y, color)
                c.create_text(x + BLOCK + 2, y + BLOCK / 2, text=f"x{counts[color]}", anchor="w", font=self.font(SMALL))
                x += BLOCK + 32
        return x

    def _box(self, x0, y0, x1, y1, title: str = "", fill: str = "#fbfbf8", outline: str = "#888", width: int = 1):
        self.canvas.create_rectangle(x0, y0, x1, y1, fill=fill, outline=outline, width=width)
        if title:
            self.canvas.create_text(x0 + 4, y0 + 2, text=title, anchor="nw", font=self.font(SMALL), fill="#333")

    def _bank(self, state: GameState, names: Sequence[str], x: int, y: int) -> None:
        c, bank = self.canvas, state.bank
        self._box(x, y, x + 580, y + 155, fill="#eef3f8", outline="#5a7a9a", width=2)
        c.create_text(x + 8, y + 6, text="Offshore Bank", anchor="nw", font=self.font(TITLE))
        c.create_text(x + 572, y + 8, text=f"auction tokens left: {bank.auction_tokens}", anchor="ne", font=self.font(FONT))
        auctions = {(a.kind, a.lot): a for a in bank.auctions}
        c.create_text(x + 8, y + 50, text="Container\nlots", anchor="w", font=self.font(FONT))
        c.create_text(x + 8, y + 113, text="Cash\nlots", anchor="w", font=self.font(FONT))
        for lot in range(C.BANK_LOT_COUNT):
            lx = x + 80 + lot * 165
            self._bank_lot(state, names, auctions.get((LotKind.CONTAINER, lot)), lx, y + 28, ROMAN[lot],
                           lambda bx, by, lot=lot: self.blocks(bx, by, bank.container_lots[lot], per_row=6))
            self._bank_lot(state, names, auctions.get((LotKind.CASH, lot)), lx, y + 92, ROMAN[lot],
                           lambda bx, by, lot=lot: c.create_text(bx + 20, by + 8, text=f"${bank.cash_lots[lot]}",
                                                                 font=self.font(TITLE)))

    def _bank_lot(self, state: GameState, names: Sequence[str], auction, x: int, y: int, label: str, draw) -> None:
        c = self.canvas
        outline, width = ("#888", 1) if auction is None else (PLAYER_FILL[state.players[auction.bidder].color], 3)
        c.create_rectangle(x, y, x + 155, y + 42, fill="white", outline=outline, width=width)
        c.create_text(x + 4, y + 3, text=label, anchor="nw", font=self.font(BOLD))
        draw(x + 30, y + 6)
        if auction is not None:
            c.create_text(x + 4, y + 40, text=f"{names[auction.bidder]} leads: {self._auction_bid(auction)}",
                          anchor="sw", font=self.font(SMALL), fill="#222")

    @staticmethod
    def _auction_bid(auction) -> str:
        if auction.kind is LotKind.CONTAINER:
            return f"${auction.cash_bid}"
        bid = auction.factory_bid + auction.harbor_bid
        shown = "".join(color.short * bid[color] for color in C.COLORS)
        return f"{total(bid)} ctr ({shown})"

    def _supply(self, state: GameState, x: int, y: int) -> None:
        c, supply = self.canvas, state.supply
        self._box(x, y, x + 310, y + 155, fill="#f6f2ea", outline="#9a845a", width=2)
        c.create_text(x + 8, y + 6, text="Supply", anchor="nw", font=self.font(TITLE))
        c.create_text(x + 8, y + 36, text="Containers", anchor="w", font=self.font(FONT))
        self.counted_blocks(x + 80, y + 29, supply.containers, empty="none")
        c.create_text(x + 8, y + 62, text="Factories", anchor="w", font=self.font(FONT))
        self.counted_blocks(x + 80, y + 55, supply.factories, empty="none")
        c.create_text(x + 8, y + 88, text=f"Warehouses: {supply.warehouses}     Loan cards: {supply.loan_cards}",
                      anchor="w", font=self.font(FONT))
        used_up = len(supply.exhausted_colors())
        c.create_text(x + 8, y + 112, text=f"Colours used up: {used_up} (the game ends when 2 are)",
                      anchor="w", font=self.font(FONT), fill="#a33" if used_up else "#333")
        if state.end_triggered and not state.game_over:
            c.create_text(x + 8, y + 134, text="End triggered: the game ends after this turn",
                          anchor="w", font=self.font(BOLD), fill="#a33")

    def _delivery(self, state: GameState, names: Sequence[str], sealed: Sequence[int], x: int, y: int) -> None:
        c, auction = self.canvas, state.delivery
        if state.game_over:
            c.create_text(x, y + 10, text="Game over.", anchor="w", font=self.font(TITLE))
            return
        if auction is None:
            return
        cargo = state.players[auction.deliverer].ship.cargo
        c.create_text(x, y + 10, text=f"Delivery: {names[auction.deliverer]} is delivering", anchor="w", font=self.font(BOLD))
        after = self.counted_blocks(x + 230, y + 3, cargo)
        bids = ", ".join(f"{names[b]} ${amount}" for b, amount in auction.bids.items()
                         if b not in auction.waiting or amount)
        parts = []
        if bids:
            parts.append(f"bids shown: {bids}")
        if sealed:
            parts.append("sealed bid in: " + ", ".join(names[b] for b in sealed))
        if auction.runoff:
            parts.append("runoff round")
        c.create_text(after + 10, y + 10, text="   ".join(parts), anchor="w", font=self.font(FONT))

    def _player_board(self, state: GameState, player: Player, names: Sequence[str], x: int, y: int,
                      is_viewer: bool, is_actor: bool) -> None:
        c, board = self.canvas, player.board
        colour = PLAYER_FILL[player.color]
        self._box(x, y, x + BOARD_WIDTH, y + BOARD_HEIGHT, fill="#fff8e8" if is_viewer else "#fbfbf8",
                  outline=colour, width=4 if is_actor else 2)
        c.create_rectangle(x + 8, y + 7, x + 22, y + 21, fill=colour, outline="")
        header = f"{names[player.index]}     Cash ${player.cash}     Loans {player.loans}"
        c.create_text(x + 28, y + 14, text=header, anchor="w", font=self.font(TITLE))
        if is_actor:
            c.create_text(x + BOARD_WIDTH - 8, y + 14, text="to move", anchor="e", font=self.font(BOLD), fill=colour)
        if player.scoring_card:
            self._mini_card(player.scoring_card, x + 420, y + 7)
        self._factories(player, x + 10, y + 30)
        self._harbor(player, x + 300, y + 30)
        self._ship(state, player, names, x + 590, y + 30)
        self._island(state, player, x + 735, y + 30)

    def _mini_card(self, card: tuple[Color, ...], x: int, y: int) -> None:
        self.canvas.create_text(x, y + 7, text="card:", anchor="w", font=self.font(SMALL))
        x += 30
        for color, value in scoring_card_rows(card):
            self.block(x, y, color)
            short = value if len(value) <= 3 else "$10/5"
            self.canvas.create_text(x + BLOCK + 2, y + 7, text=short, anchor="w", font=self.font(SMALL))
            x += BLOCK + 44

    def _factories(self, player: Player, x: int, y: int) -> None:
        c, board = self.canvas, player.board
        district = board.factory_district
        next_cost = "full" if board.next_factory_cost is None else f"${board.next_factory_cost}"
        c.create_text(x, y + 8, text="Factories", anchor="w", font=self.font(BOLD))
        for k, color in enumerate(board.factories):
            self._factory_glyph(x + 68 + k * 24, y, color)
        reserved = f" (+{district.reserve_tokens} reserved)" if district.reserve_tokens else ""
        c.create_text(x, y + 28, text=f"next {next_cost}   stock {district.stored()}/{board.factory_limit}{reserved}",
                      anchor="w", font=self.font(SMALL))
        self._lots(district.lots, x, y + 40, width=66, per_row=4)

    def _factory_glyph(self, x: int, y: int, color: Color) -> None:
        c = self.canvas
        c.create_rectangle(x, y + 6, x + 18, y + 18, fill=CONTAINER_FILL[color], outline="#333")
        c.create_rectangle(x + 12, y, x + 16, y + 6, fill="#666", outline="#333")

    def _harbor(self, player: Player, x: int, y: int) -> None:
        c, board = self.canvas, player.board
        district = board.harbor_district
        next_cost = "full" if board.next_warehouse_cost is None else f"${board.next_warehouse_cost}"
        c.create_text(x, y + 8, text="Warehouses", anchor="w", font=self.font(BOLD))
        for k in range(board.warehouses):
            wx = x + 82 + k * 20
            c.create_polygon(wx, y + 8, wx + 8, y + 1, wx + 16, y + 8, fill="#8b6b4a", outline="#333")
            c.create_rectangle(wx + 1, y + 8, wx + 15, y + 18, fill="#c9a77c", outline="#333")
        reserved = f" (+{district.reserve_tokens} reserved)" if district.reserve_tokens else ""
        c.create_text(x, y + 28, text=f"next {next_cost}   stock {district.stored()}/{board.harbor_limit}{reserved}",
                      anchor="w", font=self.font(SMALL))
        self._lots(district.lots, x, y + 40, width=54, per_row=3)

    def _lots(self, lots: dict[int, Counter], x: int, y: int, width: int, per_row: int) -> None:
        c = self.canvas
        for k, (price, lot) in enumerate(lots.items()):
            lx = x + k * (width + 4)
            c.create_rectangle(lx, y, lx + width, y + 78, fill="white", outline="#999")
            c.create_text(lx + width / 2, y + 8, text=f"${price}", font=self.font(BOLD))
            self.blocks(lx + 4, y + 18, lot, per_row=per_row)

    def _ship(self, state: GameState, player: Player, names: Sequence[str], x: int, y: int) -> None:
        c, ship = self.canvas, player.ship
        c.create_text(x, y + 8, text="Ship", anchor="w", font=self.font(BOLD))
        hull_y = y + 58
        c.create_polygon(x, hull_y, x + 120, hull_y, x + 104, hull_y + 22, x + 14, hull_y + 22,
                         fill=PLAYER_FILL[player.color], outline="#222")
        c.create_rectangle(x + 96, hull_y - 16, x + 112, hull_y, fill="#ddd", outline="#222")
        self.blocks(x + 8, hull_y - 16, ship.cargo, per_row=C.SHIP_CAPACITY, size=14)
        c.create_text(x, y + 100, text=f"at {self._location(ship, names)}", anchor="w", font=self.font(FONT))
        c.create_text(x, y + 116, text=f"cargo {total(ship.cargo)}/{C.SHIP_CAPACITY}", anchor="w", font=self.font(SMALL))

    @staticmethod
    def _location(ship, names: Sequence[str]) -> str:
        if ship.location is Location.HARBOR:
            return f"{names[ship.harbor_owner]}'s harbor"
        return {Location.OCEAN: "the open sea", Location.CONTAINER_ISLAND: "the island",
                Location.BANK: "the Offshore Bank"}[ship.location]

    def _island(self, state: GameState, player: Player, x: int, y: int) -> None:
        c = self.canvas
        c.create_text(x, y + 8, text="Island", anchor="w", font=self.font(BOLD))
        self._wrapped_counts(state.island[player.index], x, y + 20)
        c.create_text(x, y + 66, text="Bank holding", anchor="w", font=self.font(BOLD))
        self._wrapped_counts(state.bank.holding[player.index], x, y + 78)

    def _wrapped_counts(self, counts: Counter, x: int, y: int) -> None:
        present = [color for color in C.COLORS if counts[color]]
        if not present:
            self.canvas.create_text(x, y + 7, text="-", anchor="w", font=self.font(FONT), fill="#777")
        for k, color in enumerate(present):
            row, col = divmod(k, 3)
            bx, by = x + col * 50, y + row * 18
            self.block(bx, by, color)
            self.canvas.create_text(bx + BLOCK + 2, by + 7, text=f"x{counts[color]}", anchor="w", font=self.font(SMALL))


def scaled_font(style: tuple[int, bool], zoom: float) -> tuple:
    pixels, bold = style
    size = -max(6, round(pixels * zoom))
    return (FAMILY, size, "bold") if bold else (FAMILY, size)


def draw_card(canvas: tk.Canvas, card: tuple[Color, ...], zoom: float = 1.0) -> None:
    """The human's scoring card in one row: colour and island value per container."""
    canvas.delete("all")
    for k, (color, value) in enumerate(scoring_card_rows(card)):
        x = 6 + k * 82
        canvas.create_rectangle(x, 4, x + 16, 20, fill=CONTAINER_FILL[color], outline="#444")
        short = f"${C.TWO_VALUE_FULL}/{C.TWO_VALUE_PARTIAL}*" if len(value) > 3 else value
        canvas.create_text(x + 20, 12, text=f"{color.value} {short}", anchor="w", font=scaled_font(FONT, zoom))
    canvas.create_text(6, 26, anchor="nw", font=scaled_font(SMALL, zoom), width=420,
                       text=f"* ${C.TWO_VALUE_FULL} if your island has all 5 colours, else ${C.TWO_VALUE_PARTIAL}. "
                            "Your most common island colour scores nothing.")
    canvas.scale("all", 0, 0, zoom, zoom)
