"""Setup, end-of-game and lot-editor dialogs. Editors only assemble a move; the engine judges it."""

from __future__ import annotations

import tkinter as tk
from collections import Counter
from tkinter import ttk
from typing import Callable, Optional, Sequence

from .. import components as C
from ..components import Color
from ..containers import Lots
from ..decisions import ChooseReshelving
from ..moves import (Bid, CashBid, ContainerBid, FactoryPurchase, HarborPurchase, Move, Produce,
                     RaiseBankBid, Reprice, Reshelve, Sail, StartBankAuction)
from ..state import Location, LotKind, Side
from . import describe
from .board import CONTAINER_FILL
from .layouts import (DEFAULT_FACTORY_PRICE, DEFAULT_HARBOR_PRICE, clamp_price, initial_prices, lot_entries,
                      lots_from_picks, lots_from_prices, production_choices)
from .session import BOT_KINDS, GameConfig

LENGTHS = tuple(C.CONTAINERS_PER_COLOR)
SPECTATE = "None (watch the bots)"


def swatch(parent: tk.Misc, color: Color) -> tk.Label:
    return tk.Label(parent, width=2, bg=CONTAINER_FILL[color], relief="solid", borderwidth=1)


class SetupDialog(tk.Toplevel):
    """Asks for the game settings; `result` is a GameConfig, or None if cancelled."""

    def __init__(self, master: tk.Misc, evolved_available: bool, evolved_note: str,
                 previous: Optional[GameConfig] = None):
        super().__init__(master)
        self.title("Harbor Sim - new game")
        self.resizable(False, False)
        self.result: Optional[GameConfig] = None
        self.kinds = [kind for kind in BOT_KINDS if kind != "evolved" or evolved_available]
        previous = previous or GameConfig()
        self.players = tk.IntVar(value=previous.players)
        self.length = tk.StringVar(value=previous.length)
        self.human = tk.StringVar()
        self.seed = tk.StringVar(value="")
        self.bot_vars: list[tk.StringVar] = []
        self.previous_bots = list(previous.bots)
        self._build(evolved_available, evolved_note, previous)
        self.transient(master)
        self.grab_set()

    def _build(self, evolved_available: bool, evolved_note: str, previous: GameConfig) -> None:
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="Players").grid(row=0, column=0, sticky="w")
        ttk.Spinbox(frame, from_=3, to=5, width=5, textvariable=self.players, state="readonly",
                    command=lambda: self._set_human_choices(self._human_seat())).grid(row=0, column=1, sticky="w")
        ttk.Label(frame, text="Game length").grid(row=1, column=0, sticky="w")
        ttk.Combobox(frame, values=LENGTHS, textvariable=self.length, state="readonly", width=12).grid(
            row=1, column=1, sticky="w")
        ttk.Label(frame, text="Your seat").grid(row=2, column=0, sticky="w")
        self.human_box = ttk.Combobox(frame, textvariable=self.human, state="readonly", width=24)
        self.human_box.grid(row=2, column=1, sticky="w")
        self.human_box.bind("<<ComboboxSelected>>", lambda _: self._rebuild_seats())
        ttk.Label(frame, text="Seed (blank = random)").grid(row=3, column=0, sticky="w")
        ttk.Entry(frame, textvariable=self.seed, width=12).grid(row=3, column=1, sticky="w")
        self.seats = ttk.LabelFrame(frame, text="Seats (the first player is drawn at random)", padding=6)
        self.seats.grid(row=4, column=0, columnspan=2, sticky="ew", pady=8)
        note = "Evolved bot: " + ("loaded from " + evolved_note.split("harbor_sim")[-1]
                                  if evolved_available else f"unavailable ({evolved_note})")
        ttk.Label(frame, text=note, wraplength=360, foreground="#555").grid(row=5, column=0, columnspan=2, sticky="w")
        buttons = ttk.Frame(frame)
        buttons.grid(row=6, column=0, columnspan=2, pady=(10, 0))
        ttk.Button(buttons, text="Start", command=self._ok).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        self._set_human_choices(previous.human_seat)

    def _seat_label(self, seat: int) -> str:
        return f"Seat {seat + 1} ({C.PLAYER_COLORS[seat].value.title()})"

    def _set_human_choices(self, seat: Optional[int]) -> None:
        count = self.players.get()
        choices = [self._seat_label(k) for k in range(count)] + [SPECTATE]
        self.human_box.configure(values=choices)
        self.human.set(SPECTATE if seat is None else choices[min(seat, count - 1)])
        self._rebuild_seats()

    def _human_seat(self) -> Optional[int]:
        value = self.human.get()
        return None if value == SPECTATE else int(value.split()[1]) - 1

    def _rebuild_seats(self) -> None:
        count = self.players.get()
        for child in self.seats.winfo_children():
            child.destroy()
        old = [var.get() for var in self.bot_vars] or [BOT_KINDS.get(k, "") for k in self.previous_bots]
        self.bot_vars = []
        human = self._human_seat()
        for seat in range(count):
            ttk.Label(self.seats, text=self._seat_label(seat), width=18).grid(row=seat, column=0, sticky="w")
            label = old[seat] if seat < len(old) and old[seat] in self._kind_labels() else BOT_KINDS["heuristic"]
            var = tk.StringVar(value=label)
            self.bot_vars.append(var)
            if seat == human:
                ttk.Label(self.seats, text="You").grid(row=seat, column=1, sticky="w")
            else:
                ttk.Combobox(self.seats, values=self._kind_labels(), textvariable=var, state="readonly",
                             width=20).grid(row=seat, column=1, sticky="w")

    def _kind_labels(self) -> list[str]:
        return [BOT_KINDS[kind] for kind in self.kinds]

    def _ok(self) -> None:
        text = self.seed.get().strip()
        if text and not text.lstrip("-").isdigit():
            self.seed.set("")
            return
        by_label = {BOT_KINDS[kind]: kind for kind in self.kinds}
        self.result = GameConfig(players=self.players.get(), length=self.length.get(), human_seat=self._human_seat(),
                                 bots=[by_label.get(var.get(), "heuristic") for var in self.bot_vars],
                                 seed=int(text) if text else None)
        self.destroy()


class EndDialog(tk.Toplevel):
    def __init__(self, master: tk.Misc, session, on_new_game: Callable[[], None]):
        super().__init__(master)
        self.title("Harbor Sim - final scores")
        self.resizable(False, False)
        frame = ttk.Frame(self, padding=12)
        frame.pack(fill="both", expand=True)
        winners = session.winners()
        if session.stalled:
            headline = f"The game stalled and was stopped after {session.config.max_turns} turns. No winner."
        else:
            headline = "Winner: " + " and ".join(session.names[w] for w in winners)
        ttk.Label(frame, text=headline, font=("Segoe UI", 12, "bold")).grid(row=0, column=0, columnspan=9, sticky="w")
        columns = describe.SCORE_COLUMNS + ("Scoring card",)
        for col, title in enumerate(columns):
            ttk.Label(frame, text=title, font=("Segoe UI", 9, "bold")).grid(row=1, column=col, padx=6, sticky="w")
        cards = session.revealed_cards()
        for row, values in enumerate(describe.score_rows(session.scores(), session.names), start=2):
            seat = row - 2
            font = ("Segoe UI", 9, "bold") if seat in winners else ("Segoe UI", 9)
            for col, value in enumerate(values):
                ttk.Label(frame, text=value, font=font).grid(row=row, column=col, padx=6, sticky="w")
            card = describe.card_summary(cards[seat])
            ttk.Label(frame, text=card, font=("Segoe UI", 8)).grid(row=row, column=len(columns) - 1, padx=6, sticky="w")
        ttk.Label(frame, text="Total = cash + island + leftovers - $11 per loan. Ties go to the most factory stock.",
                  foreground="#555").grid(row=20, column=0, columnspan=9, sticky="w", pady=(8, 0))
        buttons = ttk.Frame(frame)
        buttons.grid(row=21, column=0, columnspan=9, pady=(10, 0))
        ttk.Button(buttons, text="New game", command=lambda: (self.destroy(), on_new_game())).pack(side="left", padx=4)
        ttk.Button(buttons, text="Close", command=self.destroy).pack(side="left", padx=4)
        self.transient(master)


class PriceRows(ttk.Frame):
    """One row per container: its colour and a spinbox for the lot price it goes on."""

    def __init__(self, master: tk.Misc, rows: Sequence[tuple[Color, int]], prices: Sequence[int]):
        super().__init__(master)
        self.vars: list[tuple[Color, tk.StringVar]] = []
        if not rows:
            ttk.Label(self, text="(no containers)").grid(row=0, column=0, sticky="w")
        for k, (color, price) in enumerate(rows):
            row, col = divmod(k, 3)
            cell = ttk.Frame(self)
            cell.grid(row=row, column=col, padx=4, pady=2, sticky="w")
            swatch(cell, color).pack(side="left")
            ttk.Label(cell, text=f"{color.value:<6} $").pack(side="left")
            var = tk.StringVar(value=str(clamp_price(price, prices)))
            tk.Spinbox(cell, values=[str(p) for p in prices], textvariable=var, width=3, state="readonly").pack(side="left")
            var.set(str(clamp_price(price, prices)))
            self.vars.append((color, var))

    def assignments(self) -> list[tuple[Color, int]]:
        return [(color, int(var.get())) for color, var in self.vars]

    def lots(self) -> Lots:
        return lots_from_prices(self.assignments())


class PickRows(ttk.Frame):
    """One row per lot cell (price and colour) with a spinbox for how many to take."""

    def __init__(self, master: tk.Misc, lots: dict[int, Counter], on_change: Optional[Callable[[], None]] = None):
        super().__init__(master)
        self.vars: dict[tuple[int, Color], tk.IntVar] = {}
        entries = lot_entries(lots)
        if not entries:
            ttk.Label(self, text="(nothing there)").grid(row=0, column=0, sticky="w")
        for k, (price, color, n) in enumerate(entries):
            row, col = divmod(k, 2)
            cell = ttk.Frame(self)
            cell.grid(row=row, column=col, padx=4, pady=2, sticky="w")
            swatch(cell, color).pack(side="left")
            ttk.Label(cell, text=f"{color.value} at ${price} (of {n}):").pack(side="left")
            var = tk.IntVar(value=0)
            tk.Spinbox(cell, from_=0, to=n, textvariable=var, width=3, state="readonly",
                       command=on_change).pack(side="left")
            self.vars[(price, color)] = var

    def lots(self) -> Lots:
        return lots_from_picks({key: var.get() for key, var in self.vars.items()})


class EditorDialog(tk.Toplevel):
    """Base for the lot editors: subclasses fill `self.body` and build the move on Play."""

    title_text = "Editor"

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.session = app.session
        self.state = self.session.display_state()
        self.seat = self.session.human
        self.me = self.state.players[self.seat]
        self.title(f"Harbor Sim - {self.title_text}")
        self.body = ttk.Frame(self, padding=10)
        self.body.pack(fill="both", expand=True)
        self.error = ttk.Label(self, foreground="#a00", wraplength=520)
        self.error.pack(fill="x", padx=10)
        buttons = ttk.Frame(self, padding=8)
        buttons.pack()
        ttk.Button(buttons, text="Play", command=self.submit).pack(side="left", padx=4)
        ttk.Button(buttons, text="Cancel", command=self.destroy).pack(side="left", padx=4)
        self.build()
        self.transient(app.root)
        self.grab_set()

    def build(self) -> None:
        raise NotImplementedError

    def build_move(self) -> Move:
        raise NotImplementedError

    def submit(self) -> None:
        try:
            move = self.build_move()
        except ValueError as error:
            self.error.configure(text=str(error))
            return
        reason = self.app.submit_human(move)
        if reason:
            self.error.configure(text=f"Not legal: {reason}")
        else:
            self.destroy()

    def section(self, text: str) -> ttk.LabelFrame:
        frame = ttk.LabelFrame(self.body, text=text, padding=6)
        frame.pack(fill="x", pady=4)
        return frame

    def names(self) -> list[str]:
        return self.session.names


class ProduceEditor(EditorDialog):
    title_text = "produce and price"

    def build(self) -> None:
        district = self.me.board.factory_district
        self.stored = district.contents()
        self.choices = production_choices(self.app.human_moves, self.stored)
        ttk.Label(self.body, text="Produce one container per factory (as many as storage allows), pay $1 wage, "
                                  "and set a price for every container in your factory store.",
                  wraplength=480).pack(anchor="w")
        self.choice = tk.StringVar(value=describe.count_text(self.choices[0]) if self.choices else "")
        if len(self.choices) > 1:
            box = ttk.Combobox(self.body, values=[describe.count_text(c) for c in self.choices],
                               textvariable=self.choice, state="readonly", width=40)
            box.pack(anchor="w", pady=4)
            box.bind("<<ComboboxSelected>>", lambda _: self._rows())
        elif self.choices:
            ttk.Label(self.body, text=f"New containers: {self.choice.get()}").pack(anchor="w")
        self.rows_frame = self.section("Factory store prices")
        self.rows = None
        self._rows()

    def _produced(self) -> Counter:
        labels = [describe.count_text(c) for c in self.choices]
        return self.choices[labels.index(self.choice.get())] if self.choice.get() in labels else Counter()

    def _rows(self) -> None:
        if self.rows:
            self.rows.destroy()
        district = self.me.board.factory_district
        contents = self.stored + self._produced()
        rows = initial_prices(contents, district.layout(), DEFAULT_FACTORY_PRICE)
        self.rows = PriceRows(self.rows_frame, rows, district.prices)
        self.rows.pack(anchor="w")

    def build_move(self) -> Move:
        if not self.choices:
            raise ValueError("You cannot produce now.")
        return Produce(self.rows.lots())


class RepriceEditor(EditorDialog):
    title_text = "reprice"

    def build(self) -> None:
        self.side = tk.StringVar(value=Side.FACTORY.value)
        top = ttk.Frame(self.body)
        top.pack(anchor="w")
        for side in Side:
            ttk.Radiobutton(top, text=f"{side.value.title()} store", value=side.value, variable=self.side,
                            command=self._rows).pack(side="left", padx=4)
        self.rows_frame = self.section("New prices")
        self.rows = None
        self._rows()

    def _rows(self) -> None:
        if self.rows:
            self.rows.destroy()
        district = self.me.board.district(Side(self.side.get()))
        default = DEFAULT_FACTORY_PRICE if self.side.get() == Side.FACTORY.value else DEFAULT_HARBOR_PRICE
        self.rows = PriceRows(self.rows_frame, initial_prices(district.contents(), district.layout(), default),
                              district.prices)
        self.rows.pack(anchor="w")

    def build_move(self) -> Move:
        return Reprice(Side(self.side.get()), self.rows.lots())


class FactoryPurchaseEditor(EditorDialog):
    title_text = "buy from a factory"

    def build(self) -> None:
        self.sellers = self.state.opponents(self.seat)
        self.seller = tk.StringVar(value=self.names()[self.sellers[0]])
        box = ttk.Combobox(self.body, values=[self.names()[s] for s in self.sellers], textvariable=self.seller,
                           state="readonly", width=24)
        box.pack(anchor="w")
        box.bind("<<ComboboxSelected>>", lambda _: self._picks())
        ttk.Label(self.body, text=f"Your cash ${self.me.cash}; harbor room {self.me.board.harbor_space}.").pack(anchor="w")
        self.pick_frame = self.section("Containers to buy from their factory store")
        self.price_frame = self.section("Your harbor store prices afterwards")
        self.picks = self.rows = None
        self._picks()

    def _seller(self) -> int:
        return self.sellers[[self.names()[s] for s in self.sellers].index(self.seller.get())]

    def _picks(self) -> None:
        if self.picks:
            self.picks.destroy()
        lots = self.state.players[self._seller()].board.factory_district.lots
        self.picks = PickRows(self.pick_frame, lots, on_change=self._rows)
        self.picks.pack(anchor="w")
        self._rows()

    def _rows(self) -> None:
        harbor = self.me.board.harbor_district
        previous = self.rows.lots() if self.rows else harbor.layout()
        if self.rows:
            self.rows.destroy()
        contents = harbor.contents() + self.picks.lots().counter()
        self.rows = PriceRows(self.price_frame, initial_prices(contents, previous, DEFAULT_HARBOR_PRICE), harbor.prices)
        self.rows.pack(anchor="w")

    def build_move(self) -> Move:
        bought = self.picks.lots()
        if not bought.items:
            raise ValueError("Pick at least one container to buy.")
        return FactoryPurchase(self._seller(), bought, self.rows.lots())


class HarborPurchaseEditor(EditorDialog):
    title_text = "buy from a harbor"

    def build(self) -> None:
        ship = self.me.ship
        self.docked_at = ship.harbor_owner if ship.location is Location.HARBOR else None
        if self.docked_at is not None:
            self.owners = [self.docked_at]
            ttk.Label(self.body, text=f"Docked at {self.names()[self.docked_at]}'s harbor.").pack(anchor="w")
        else:
            self.owners = self.state.opponents(self.seat)
            ttk.Label(self.body, text="Sail to a harbor and buy (one action):").pack(anchor="w")
        self.owner = tk.StringVar(value=self.names()[self.owners[0]])
        if len(self.owners) > 1:
            box = ttk.Combobox(self.body, values=[self.names()[o] for o in self.owners], textvariable=self.owner,
                               state="readonly", width=24)
            box.pack(anchor="w")
            box.bind("<<ComboboxSelected>>", lambda _: self._picks())
        ttk.Label(self.body, text=f"Your cash ${self.me.cash}; ship room {ship.space}.").pack(anchor="w")
        self.pick_frame = self.section("Containers to buy from their harbor store")
        self.picks = None
        self._picks()

    def _owner(self) -> int:
        return self.owners[[self.names()[o] for o in self.owners].index(self.owner.get())]

    def _picks(self) -> None:
        if self.picks:
            self.picks.destroy()
        self.picks = PickRows(self.pick_frame, self.state.players[self._owner()].board.harbor_district.lots)
        self.picks.pack(anchor="w")

    def build_move(self) -> Move:
        bought = self.picks.lots()
        if not bought.items:
            raise ValueError("Pick at least one container to buy.")
        if self.docked_at is not None:
            return HarborPurchase(bought)
        return Sail(Location.HARBOR, self._owner(), HarborPurchase(bought))


class BankBidEditor(EditorDialog):
    title_text = "bid at the Offshore Bank"

    def build(self) -> None:
        bank = self.state.bank
        self.targets: list[tuple[str, LotKind, Optional[int]]] = []
        for auction in bank.auctions:
            if auction.bidder != self.seat:
                what = "container" if auction.kind is LotKind.CONTAINER else "cash"
                self.targets.append((f"Outbid {self.names()[auction.bidder]} on {what} lot "
                                     f"{describe.ROMAN[auction.lot]}", auction.kind, None))
        for lot in range(C.BANK_LOT_COUNT):
            self.targets.append((f"Open container lot {describe.ROMAN[lot]} "
                                 f"({describe.count_text(bank.container_lots[lot])}), bid cash", LotKind.CONTAINER, lot))
        for lot in range(C.BANK_LOT_COUNT):
            self.targets.append((f"Open cash lot {describe.ROMAN[lot]} (${bank.cash_lots[lot]}), bid containers",
                                 LotKind.CASH, lot))
        self.target = tk.StringVar(value=self.targets[0][0])
        box = ttk.Combobox(self.body, values=[t[0] for t in self.targets], textvariable=self.target,
                           state="readonly", width=56)
        box.pack(anchor="w")
        box.bind("<<ComboboxSelected>>", lambda _: self._inputs())
        ttk.Label(self.body, text="Container lots are bought with cash; cash lots with your own containers "
                                  "(from your factory and harbor stores).", wraplength=480).pack(anchor="w", pady=4)
        self.input_frame = self.section("Your bid")
        self._inputs()

    def _chosen(self) -> tuple[str, LotKind, Optional[int]]:
        return next(t for t in self.targets if t[0] == self.target.get())

    def _inputs(self) -> None:
        for child in self.input_frame.winfo_children():
            child.destroy()
        _, kind, _ = self._chosen()
        if kind is LotKind.CONTAINER:
            self.amount = tk.IntVar(value=1)
            row = ttk.Frame(self.input_frame)
            row.pack(anchor="w")
            ttk.Label(row, text=f"Cash bid $ (you have ${self.me.cash}):").pack(side="left")
            tk.Spinbox(row, from_=0, to=max(self.me.cash, 1), textvariable=self.amount, width=5).pack(side="left")
        else:
            ttk.Label(self.input_frame, text="From your factory store:").pack(anchor="w")
            self.factory_picks = PickRows(self.input_frame, self.me.board.factory_district.lots)
            self.factory_picks.pack(anchor="w")
            ttk.Label(self.input_frame, text="From your harbor store:").pack(anchor="w")
            self.harbor_picks = PickRows(self.input_frame, self.me.board.harbor_district.lots)
            self.harbor_picks.pack(anchor="w")

    def build_move(self) -> Move:
        _, kind, lot = self._chosen()
        if kind is LotKind.CONTAINER:
            try:
                bid = CashBid(int(self.amount.get()))
            except (tk.TclError, ValueError):
                raise ValueError("Enter a whole-dollar cash bid.")
        else:
            bid = ContainerBid(self.factory_picks.lots(), self.harbor_picks.lots())
        return RaiseBankBid(bid) if lot is None else StartBankAuction(lot, bid)


class ReshelveEditor(EditorDialog):
    title_text = "reshelve returned containers"

    def build(self) -> None:
        decision = self.state.pending
        assert isinstance(decision, ChooseReshelving)
        board = self.me.board
        ttk.Label(self.body, text="You were outbid at the Bank; your containers come back. Price every container.",
                  wraplength=480).pack(anchor="w")
        factory, harbor = board.factory_district, board.harbor_district
        self.factory_rows = PriceRows(self.section("Factory store"), initial_prices(
            factory.contents() + decision.factory.counter(), factory.layout(), DEFAULT_FACTORY_PRICE), factory.prices)
        self.factory_rows.pack(anchor="w")
        self.harbor_rows = PriceRows(self.section("Harbor store"), initial_prices(
            harbor.contents() + decision.harbor.counter(), harbor.layout(), DEFAULT_HARBOR_PRICE), harbor.prices)
        self.harbor_rows.pack(anchor="w")

    def build_move(self) -> Move:
        return Reshelve(self.factory_rows.lots(), self.harbor_rows.lots())


class DeliveryBidEditor(EditorDialog):
    title_text = "sealed delivery bid"

    def build(self) -> None:
        cash = self.me.cash
        ttk.Label(self.body, text=f"Your cash ${cash}, loans {self.me.loans} of {C.MAX_LOANS}. Each loan adds "
                                  f"${C.LOAN_AMOUNT} now and costs ${C.LOAN_INTEREST} a turn and ${C.LOAN_END_PENALTY} "
                                  "at the end if not repaid.", wraplength=480).pack(anchor="w")
        row = ttk.Frame(self.body)
        row.pack(anchor="w", pady=6)
        self.amount = tk.IntVar(value=0)
        self.loans = tk.IntVar(value=0)
        ttk.Label(row, text="Bid $").pack(side="left")
        tk.Spinbox(row, from_=0, to=cash + C.LOAN_AMOUNT * C.MAX_LOANS, textvariable=self.amount, width=5).pack(side="left")
        ttk.Label(row, text="  loans to take").pack(side="left")
        tk.Spinbox(row, from_=0, to=C.MAX_LOANS, textvariable=self.loans, width=3, state="readonly").pack(side="left")

    def build_move(self) -> Move:
        try:
            return Bid(int(self.amount.get()), int(self.loans.get()))
        except (tk.TclError, ValueError):
            raise ValueError("Enter whole numbers.")


EDITORS = {"Produce...": ProduceEditor, "Reprice...": RepriceEditor, "Buy from factory...": FactoryPurchaseEditor,
           "Buy from harbor...": HarborPurchaseEditor, "Bank bid...": BankBidEditor,
           "Reshelve...": ReshelveEditor, "Delivery bid...": DeliveryBidEditor}
