"""Panels over the table: the menus, questions, lists and the log, as pixel art on the table's own grid.

A `Panel` is data: a title, rows and buttons. Its rows may be a function, called again at every `refresh`,
so a panel follows what it shows. It may have pages (`tabs`), and Tab goes from one to the next. The rows below are the whole kit: words, tables, a turn's steps, choices,
an entry field and menu lines. `Panels` keeps the open ones, gives them the keys and the pointer, and puts
them on the window. A modal panel holds the game until it is answered, and a menu closes at a click elsewhere."""

from __future__ import annotations

import tkinter as tk
from dataclasses import dataclass, field
from typing import Callable, Optional, Sequence, Union

from . import lettering
from .pixels import photo
from .sheet import BUTTON_H, Hot, Sheet

PAD = 7
TITLE_H = 15
TABS_H = 17
LINE = lettering.LINE
WHEEL_LINES = 3
SCROLL_W = 5


class Row:
    """One row of a panel. `stops` is how many places in it the keyboard can stand on."""
    stops = 0

    def width(self) -> int:
        return 0

    def height(self, width: int) -> int:
        return LINE

    def paint(self, sheet: Sheet, x: int, y: int, width: int, focus: Optional[int], first: int) -> None:
        """Paints the row. `focus` is its stop that has the keyboard, `first` the panel's number of its first stop."""

    def turn(self, delta: int) -> bool:
        """Left or right on the row. False if that means nothing here."""
        return False

    def press(self) -> Optional[Callable[[], object]]:
        """What Enter does on the row."""
        return None

    def type(self, name: str) -> bool:
        return False

    def stop(self, k: int) -> "Row":
        """What has the keyboard at the row's stop k."""
        return self

    def arrive(self) -> None:
        """The keyboard has just come here."""


@dataclass
class Words(Row):
    text: str
    colour: str = "grey1"
    indent: int = 0
    gap: int = 0                                  # empty pixels above

    def width(self) -> int:
        return lettering.width(self.text) + self.indent

    def height(self, width: int) -> int:
        return self.gap + LINE * len(lettering.fill(self.text, width - self.indent))

    def paint(self, sheet, x, y, width, focus, first) -> None:
        for k, words in enumerate(lettering.fill(self.text, width - self.indent)):
            sheet.words(words, x + self.indent, y + self.gap + k * LINE, self.colour)


@dataclass
class Told(Row):
    """A numbered step of a turn, in the words and pictures of its recap."""
    number: int
    parts: tuple
    colour_of: Callable[[int], str]
    seat: int

    def _lines(self, width: int) -> list[list]:
        lines, x = [[]], 0
        for part in self.parts:
            w = Sheet.part_width(part)
            if lines[-1] and x + w > width - 12:
                lines.append([])
                x = 0
            lines[-1].append((x, part))
            x += w + 4
        return lines

    def width(self) -> int:
        return 12 + sum(Sheet.part_width(part) + 4 for part in self.parts)

    def height(self, width: int) -> int:
        return 13 * len(self._lines(width))

    def paint(self, sheet, x, y, width, focus, first) -> None:
        sheet.number(self.number, x, y, self.colour_of(self.seat))
        for k, line in enumerate(self._lines(width)):
            for at, part in line:
                sheet.part(part, x + 12 + at, y + 1 + 13 * k, self.colour_of)


Cell = Union[str, tuple]                          # words, or (words, colour), or a recap's Goods


@dataclass
class Table(Row):
    rows: Sequence[Sequence[Cell]]
    header: Sequence[str] = ()
    space: int = 9
    line: int = LINE + 2

    def _all(self) -> list:
        return ([[(title, "grey2") for title in self.header]] if self.header else []) + [list(row) for row in self.rows]

    @staticmethod
    def _cell(cell: Cell) -> tuple:
        if isinstance(cell, str):
            return cell, "white"
        return (cell[0], cell[1]) if len(cell) == 2 and isinstance(cell[1], str) else (cell, "white")

    def _columns(self) -> list[int]:
        rows = self._all()
        return [max(Sheet.part_width(self._cell(row[k])[0]) for row in rows if k < len(row))
                for k in range(max(map(len, rows)))]

    def width(self) -> int:
        columns = self._columns()
        return sum(columns) + self.space * (len(columns) - 1)

    def height(self, width: int) -> int:
        return self.line * len(self._all())

    def paint(self, sheet, x, y, width, focus, first) -> None:
        columns = self._columns()
        for j, row in enumerate(self._all()):
            at = x
            for cell, w in zip(row, columns):
                part, colour = self._cell(cell)
                sheet.part(part, at, y + 1 + j * self.line, str, ink=colour)
                at += w + self.space


@dataclass
class Pick(Row):
    """A setting: its name and one of a few values, changed with the arrows on either side."""
    label: str
    options: Sequence[tuple[object, str]]         # (value, words)
    value: object
    change: Callable[[object], object]
    label_w: int = 0
    box_w: int = 0                                # as wide as the widest of the panel's settings (Panel.build)

    @property
    def stops(self) -> int:
        return int(len(self.options) > 1)

    def _label(self) -> int:
        return max(self.label_w, lettering.width(self.label) + 10) if self.label else 0

    def _box(self) -> int:
        return max(self.box_w, max(lettering.width(words) for _, words in self.options) + 10)

    def width(self) -> int:
        return self._label() + self._box() + 32

    def height(self, width: int) -> int:
        return BUTTON_H + 5

    def paint(self, sheet, x, y, width, focus, first) -> None:
        lit = focus is not None
        sheet.words(self.label, x, y + 4, "white" if lit else "grey1")
        x += self._label()
        words = next((words for value, words in self.options if value == self.value), "")
        w = self._box()
        for at, sign, delta in ((x, "<", -1), (x + 18 + w, ">", 1)) if self.stops else ():
            ink = sheet.plate(at, y + 2, at + 12, y + 2 + BUTTON_H, "hot" if lit else "on")
            sheet.words(sign, at + 5, y + 4, ink)
            sheet.spot(at - 1, y, at + 13, y + 4 + BUTTON_H, self.label, command=lambda d=delta: self.turn(d), value=first)
        sheet.box(x + 15, y + 1, x + 15 + w, y + 2 + BUTTON_H, "yellow" if lit else "ink")
        sheet.box(x + 16, y + 2, x + 14 + w, y + 1 + BUTTON_H, "asphalt")
        sheet.words(words, x + 15 + (w - lettering.width(words)) // 2, y + 4, "white")
        if self.stops:
            sheet.spot(x + 15, y, x + 15 + w, y + 4 + BUTTON_H, self.label, command=lambda: self.turn(1), value=first)

    def turn(self, delta: int) -> bool:
        values = [value for value, _ in self.options]
        k = values.index(self.value) if self.value in values else 0
        self.value = values[(k + delta) % len(values)]
        self.change(self.value)
        return True


@dataclass
class Two(Row):
    """Two settings side by side."""
    left: Pick
    right: Pick
    GAP = 7

    @property
    def stops(self) -> int:
        return self.left.stops + self.right.stops

    def stop(self, k: int) -> Row:
        return self.left if k < self.left.stops else self.right

    def width(self) -> int:
        return self.left.width() + self.GAP + self.right.width()

    def height(self, width: int) -> int:
        return self.left.height(width)

    def paint(self, sheet, x, y, width, focus, first) -> None:
        for k, pick in enumerate((self.left, self.right)):
            here = focus is not None and self.stop(focus) is pick
            pick.paint(sheet, x + k * (self.left.width() + self.GAP), y, width, 0 if here else None, first + k * self.left.stops)


@dataclass
class Entry(Row):
    """A number to type."""
    label: str
    text: str
    change: Callable[[str], object]
    empty: str = ""                               # what stands there while nothing is typed
    label_w: int = 0
    room: int = 9
    stops = 1

    def width(self) -> int:
        return max(self.label_w, lettering.width(self.label) + 10) + 90

    def height(self, width: int) -> int:
        return BUTTON_H + 5

    def paint(self, sheet, x, y, width, focus, first) -> None:
        lit = focus is not None
        sheet.words(self.label, x, y + 4, "white" if lit else "grey1")
        x += max(self.label_w, lettering.width(self.label) + 10)
        sheet.box(x, y + 1, x + 86, y + 2 + BUTTON_H, "yellow" if lit else "ink")
        sheet.box(x + 1, y + 2, x + 85, y + 1 + BUTTON_H, "asphalt")
        end = sheet.words(self.text or self.empty, x + 5, y + 4, "white" if self.text else "grey2") if self.text or (
            self.empty and not lit) else x + 4
        if lit:
            sheet.box(end + 1, y + 4, end + 2, y + 11, "yellow")
        sheet.spot(x, y, x + 86, y + 4 + BUTTON_H, self.label, command=lambda: None, value=first)

    def type(self, name: str) -> bool:
        digit = name.removeprefix("KP_")
        if digit.isdigit() and len(digit) == 1 and len(self.text) < self.room:
            self.change(self.text + digit)
        elif name == "BackSpace":
            self.change(self.text[:-1])
        else:
            return False
        return True


@dataclass
class Item(Row):
    """A menu line. `number` is the digit that chooses it."""
    label: str
    command: Callable[[], object]
    number: str = ""
    stops = 1

    def width(self) -> int:
        return lettering.width(self.label) + 24

    def height(self, width: int) -> int:
        return LINE + 4

    def paint(self, sheet, x, y, width, focus, first) -> None:
        lit = focus is not None
        if lit:
            sheet.box(x - 4, y, x + width + 4, y + LINE + 3, "yellow")
        sheet.words(self.number, x, y + 2, "wood_dk" if lit else "yellow")
        sheet.words(self.label, x + 11, y + 2, "ink" if lit else "white")
        sheet.spot(x - 4, y, x + width + 4, y + LINE + 4, self.label, command=self.command, value=first)

    def press(self):
        return self.command


@dataclass
class Button:
    label: str
    command: Callable[[], object]
    key: str = ""                                 # the key that presses it, as shown
    go: bool = False                              # the one Enter presses unless another is chosen

    def invoke(self) -> object:
        return self.command()


KEY_NAMES = {"Enter": ("Return", "KP_Enter"), "Esc": ("Escape",), "Backspace": ("BackSpace",),
             "Left": ("Left",), "Right": ("Right",)}


@dataclass(eq=False)
class Panel:
    title: str
    rows: Union[Sequence[Row], Callable[[], Sequence[Row]]]
    buttons: Union[Sequence[Button], Callable[[], Sequence[Button]]] = ()
    modal: bool = True                            # the table waits until it is answered
    popup: bool = False                           # a menu: a click elsewhere closes it
    keep: bool = False                            # it does not take the keys, except on what is in it
    room: int = 250                               # the widest its words may run
    escape: Optional[Callable[[], object]] = None # Esc (None: it closes the panel)
    place: Optional[Callable[[tuple, tuple], tuple]] = None   # (its size, the window's edges) to its corner
    tall: Optional[int] = None                    # the most rows of pixels its contents may take
    end: bool = False                             # opens scrolled to the end (a log)
    form: bool = False                            # Enter on a setting changes it, and only the button itself goes on
    tabs: Union[Sequence[tuple], Callable[[], Sequence[tuple]]] = ()     # its pages: (value, name)
    tab: object = None                            # the page that is open
    corner: str = "Tab: next"                     # what the keys do that are not on the pages themselves
    passes: Optional[frozenset] = None            # the table's keys that still work while it is open (None: all it does not use)

    focus: Optional[int] = field(default=None, init=False)
    scroll: int = field(default=0, init=False)
    hot: list[Hot] = field(default_factory=list, init=False)
    host: Optional["Panels"] = field(default=None, init=False)
    widget: Optional[tk.Canvas] = field(default=None, init=False)
    shown: list[Row] = field(default_factory=list, init=False)
    footer: dict[str, Button] = field(default_factory=dict, init=False)
    first: Optional[int] = field(default=None, init=False)   # the row to have on top at the next painting
    span: int = field(default=0, init=False)      # rows of pixels that are out of view
    typed: bool = field(default=False, init=False)           # whether the keyboard was used last
    held: int = field(default=0, init=False)      # the most rows of pixels that a page has taken so far
    follow: bool = field(default=False, init=False)          # the next painting scrolls to where the keyboard is

    # --- contents ------------------------------------------------------------------------------------
    def build(self) -> None:
        self.shown = list(self.rows() if callable(self.rows) else self.rows)
        pairs = [row for row in self.shown if isinstance(row, Two)]
        for picks in ([row for row in self.shown if isinstance(row, Pick)], [p.left for p in pairs], [p.right for p in pairs]):
            for row in picks:
                row.box_w = max(p._box() for p in picks)
        self.footer = {b.label: b for b in (self.buttons() if callable(self.buttons) else self.buttons)}
        stops = self.stops
        if self.focus is None and stops:
            count = sum(row.stops for row in self.shown)
            go = next((count + k for k, b in enumerate(self.footer.values()) if b.go), None)
            self.focus = go if go is not None else 0
        self.focus = min(self.focus or 0, stops - 1) if stops else None

    @property
    def stops(self) -> int:
        return sum(row.stops for row in self.shown) + len(self.footer)

    def standing(self) -> Union[Row, Button, None]:
        """The row or button that has the keyboard."""
        k = self.focus
        if k is None:
            return None
        for row in self.shown:
            if k < row.stops:
                return row.stop(k)
            k -= row.stops
        return list(self.footer.values())[k]

    # --- painting ------------------------------------------------------------------------------------
    def paint(self, room_w: int, room_h: int) -> Sheet:
        self.build()
        buttons = list(self.footer.values())
        bar = sum(Sheet.button_width(b.label, b.key) + 7 for b in buttons) - 7 if buttons else 0
        pages = self.pages
        across = sum(lettering.width(name) + 11 for _, name in pages) + lettering.width(self.corner) + 4 if pages else 0
        width = min(room_w - 2 * PAD - SCROLL_W, max(bar, across, lettering.width(self.title), min(
            self.room, max((row.width() for row in self.shown), default=0)),
            max((row.width() for row in self.shown if not isinstance(row, (Words, Told))), default=0)))
        heights = [row.height(width) for row in self.shown]
        top = (TITLE_H if self.title else 4) + (TABS_H if pages else 0)
        foot = BUTTON_H + 11 if buttons else 5
        view = min(sum(heights), room_h - top - foot, *([self.tall] if self.tall else []))
        self.span = max(0, sum(heights) - view)
        if pages:                                  # it never gets smaller, so that its pages stay where they are
            view = self.held = max(view, min(self.held, room_h - top - foot))
        if self.first is not None:
            self.scroll, self.first, self.end = sum(heights[:self.first]), None, False
        if self.follow:
            self._show_focus(heights, view)
        self.scroll = self.span if self.end else min(self.scroll, self.span)
        sheet = Sheet(width + 2 * PAD + (SCROLL_W if self.span else 0), top + view + foot, "ink")
        sheet.box(1, 1, sheet.w - 1, sheet.h - 1, "asphalt_dk")
        self.hot = []
        self._paint_rows(sheet, heights, width, top, view)
        if self.title:
            sheet.box(1, 1, sheet.w - 1, 12, "asphalt")
            sheet.box(1, 1, sheet.w - 1, 2, "yellow")
            sheet.words(self.title, PAD, 3, "yellow")
        if pages:
            self._paint_tabs(sheet, pages, top - TABS_H)
        if self.span:
            x, length = sheet.w - SCROLL_W, max(8, view * view // (view + self.span))
            at = top + (view - length) * self.scroll // self.span
            sheet.box(x, top, x + 3, top + view, "ink")
            sheet.box(x, at, x + 3, at + length, "grey2")
        self._paint_buttons(sheet, buttons, sheet.h - BUTTON_H - 5)
        self.hot += sheet.hot
        return sheet

    @property
    def pages(self) -> Sequence[tuple]:
        return self.tabs() if callable(self.tabs) else self.tabs

    def open_page(self, value) -> None:
        """Another of its pages, from the top."""
        self.tab, self.focus, self.scroll = value, 0, 0

    def _paint_tabs(self, sheet: Sheet, pages: Sequence[tuple], y: int) -> None:
        """The names of its pages, the open one joined to what is below, and the key that goes on to the next."""
        sheet.box(1, y + TABS_H - 4, sheet.w - 1, y + TABS_H - 3, "steel")
        x = PAD - 3
        for value, name in pages:
            here, end = value == self.tab, x + lettering.width(name) + 9
            sheet.box(x, y, end, y + TABS_H - 3, "steel")
            sheet.box(x + 1, y + 1, end - 1, y + TABS_H - (3 if here else 4), "asphalt_dk" if here else "asphalt")
            sheet.words(name, x + 5, y + 2, "yellow" if here else "white")
            sheet.spot(x, y, end, y + TABS_H - 3, name, command=lambda v=value: self.open_page(v))
            x = end + 2
        sheet.words(self.corner, sheet.w - PAD - lettering.width(self.corner), y + 2, "grey2")

    def _show_focus(self, heights: list[int], view: int) -> None:
        """Scrolls just so far that the row with the keyboard is in view."""
        self.follow, k, y = False, self.focus if self.focus is not None else 0, 0
        for row, height in zip(self.shown, heights):
            if k < row.stops:
                self.scroll = min(y, max(self.scroll, y + height - view))
                return
            k, y = k - row.stops, y + height

    def _paint_rows(self, sheet: Sheet, heights: list[int], width: int, top: int, view: int) -> None:
        """The rows in view, painted on a sheet of their own when they scroll."""
        y, first = -self.scroll, 0
        inner = Sheet(sheet.w, view) if view > 0 else None
        for row, height in zip(self.shown, heights):
            if inner is not None and y + height > 0 and y < view:
                strip = Sheet(sheet.w, height) if y < 0 or y + height > view else None
                focus = self.focus - first if self.focus is not None and first <= self.focus < first + row.stops else None
                row.paint(strip or inner, PAD, 0 if strip else y, width, focus, first)
                if strip is not None:              # a row that is partly out of view
                    a, b = max(0, -y), min(height, view - y)
                    inner.a[y + a:y + b] = strip.a[a:b]
                    inner.hot += [Hot(h.name, h.rect.moved(0, y), command=h.command, value=h.value) for h in strip.hot]
            y += height
            first += row.stops
        if inner is not None:
            sheet.a[top:top + view, 1:-1] = inner.a[:, 1:-1]
            self.hot += [Hot(h.name, h.rect.moved(0, top), command=h.command, value=h.value) for h in inner.hot]

    def _paint_buttons(self, sheet: Sheet, buttons: list[Button], y: int) -> None:
        x, first = PAD, self.stops - len(buttons)
        for k, b in enumerate(buttons):
            here = self.focus == first + k
            sheet.button(x, y, b.label, "go" if b.go else "on", b.key if here or not (self.form and b.go) else "", focused=here,
                         command=b.command, value=first + k)
            x += Sheet.button_width(b.label, b.key) + 7

    # --- keys and pointer ----------------------------------------------------------------------------
    def key(self, name: str, shift: bool = False) -> bool:
        """Handles a key. False if the panel has no use for it."""
        self.typed = True
        standing = self.standing()
        if isinstance(standing, Row) and standing.type(name):
            self.refresh()
            return True
        if name == "Escape":
            (self.escape or self.close)()
            return True
        if name in ("Return", "KP_Enter"):
            go = next((b for b in self.footer.values() if b.go), None)
            command = standing.command if isinstance(standing, Button) else standing.press() if standing else None
            if command is None and self.form and standing is not None:
                if not standing.turn(1):
                    self.focus += 1               # (something to type: on to the next line)
                self.refresh()
                return True
            command = command or (go.command if go else None)
            if command is not None:
                command()
                self.refresh()
            return True
        for b in self.footer.values():
            if b.key and name in KEY_NAMES.get(b.key, (b.key.lower(),)):
                b.command()
                self.refresh()
                return True
        digit = name.removeprefix("KP_")
        for row in self.shown:
            if isinstance(row, Item) and row.number and row.number == digit:
                row.command()
                self.refresh()
                return True
        pages = [value for value, _ in self.pages]
        if pages and name in ("Tab", "ISO_Left_Tab"):
            self.open_page(pages[(pages.index(self.tab) + (-1 if shift or name != "Tab" else 1)) % len(pages)])
            self.refresh()
            return True
        across = {"Left": -1, "Right": 1}.get(name)
        if across and isinstance(standing, Row) and standing.turn(across):
            self.refresh()
            return True
        if name in ("Prior", "Next"):
            self.scroll_by((-6 if name == "Prior" else 6) * LINE)
            return True
        step = across or {"Up": -1, "Down": 1, "Tab": -1 if shift else 1, "ISO_Left_Tab": -1}.get(name)
        if step is None:
            return False
        if name in ("Up", "Down") and self.span and not any(row.stops for row in self.shown):
            self.scroll_by(step * LINE)
        elif self.stops:
            self.focus = ((self.focus or 0) + step) % self.stops
            self.follow = True
            if isinstance(self.standing(), Row):
                self.standing().arrive()
            self.refresh()
        return True

    def at(self, x: float, y: float) -> Optional[Hot]:
        return next((h for h in reversed(self.hot) if h.rect.contains(x, y)), None)

    def hover(self, x: float, y: float) -> None:
        """The pointer over a button or a line takes the keyboard's place there."""
        hot = self.at(x, y)
        if hot is not None and hot.value is not None and hot.value != self.focus:
            self.focus = hot.value
            self.refresh()

    def click(self, x: float, y: float) -> None:
        self.typed = False
        hot = self.at(x, y)
        if hot is not None:
            self.focus = hot.value if hot.value is not None else self.focus
            hot.command()
            self.refresh()

    def scroll_by(self, pixels: int) -> None:
        self.end = False
        self.scroll = max(0, min(self.span, self.scroll + pixels))
        if self.scroll == self.span and self.keep:
            self.end = True                       # a log read to its end follows what is added
        self.refresh()

    # --- in the window -------------------------------------------------------------------------------
    def invoke(self, index: int) -> object:
        """Chooses a menu's line by its place in the list."""
        return [row for row in self.shown if isinstance(row, Item)][index].command()

    def refresh(self) -> None:
        if self.host is not None:
            self.host.show(self)

    def close(self) -> None:
        if self.host is not None:
            self.host.close(self)

    @property
    def open(self) -> bool:
        return self.host is not None


class Panels:
    """The panels that are open, the last one on top."""

    def __init__(self, app):
        self.app = app
        self.stack: list[Panel] = []
        self.images: dict[Panel, object] = {}

    @property
    def top(self) -> Optional[Panel]:
        """The panel that has the keys: the last one opened that takes them."""
        return next((panel for panel in reversed(self.stack) if not panel.keep), None)

    @property
    def modal(self) -> bool:
        return any(panel.modal and not panel.keep for panel in self.stack)

    def open(self, panel: Panel) -> Panel:
        for other in [p for p in self.stack if p.popup]:
            self.close(other)
        self.app._show_tip(None)
        panel.host = self
        widget = panel.widget = tk.Canvas(self.app.canvas, highlightthickness=0, borderwidth=0, takefocus=0)

        def grid(event) -> tuple[float, float]:
            g = self.app.renderer.scale
            return event.x / g, event.y / g
        widget.bind("<ButtonRelease-1>", lambda e: panel.click(*grid(e)))
        widget.bind("<Motion>", lambda e: panel.hover(*grid(e)))
        widget.bind("<MouseWheel>", lambda e: panel.scroll_by(-e.delta // 120 * WHEEL_LINES * LINE))
        self.stack.append(panel)
        self.show(panel)
        return panel

    def close(self, panel: Panel) -> None:
        if panel in self.stack:
            self.stack.remove(panel)
            self.images.pop(panel, None)
            panel.widget.destroy()
            panel.host = panel.widget = None
            self.app.panel_closed(panel)

    def dismiss(self, x: float, y: float) -> bool:
        """A click beside the panels: closes a menu. True if the click ends there. One on another button of the controls
        goes on to it."""
        popup = next((p for p in self.stack if p.popup), None)
        if popup is not None:
            self.close(popup)
            hot = self.app.chrome.hotspot_at(x, y)
            return self.modal or hot is None or hot.command in ("menu", "options", "entries")
        return self.modal

    def key(self, name: str, shift: bool = False) -> bool:
        """Gives a key to the panel on top. True if it ends there (always, while the game is held)."""
        panel = self.top
        if panel is None and name in ("Prior", "Next") and self.stack:      # the log, or the Who's who
            return self.stack[-1].key(name)
        return panel is not None and (panel.key(name, shift) or panel.modal or panel.passes is not None and name.lower() not in panel.passes)

    def edges(self) -> tuple[int, int, int, int]:
        """The window's edges in the table's own pixels: left, top, right, bottom."""
        renderer, canvas = self.app.renderer, self.app.canvas
        g, (ox, oy) = renderer.scale, renderer.origin
        w, h = max(320 * g, canvas.winfo_width()), max(180 * g, canvas.winfo_height())   # (1 x 1 until it is on screen)
        return -int(ox // g), -int(oy // g), int((w - ox) // g), int((h - oy) // g)

    def show(self, panel: Panel) -> None:
        """Paints a panel and puts it where it belongs."""
        left, top, right, bottom = edges = self.edges()
        sheet = panel.paint(right - left - 4, bottom - top - 4)
        g, (ox, oy) = self.app.renderer.scale, self.app.renderer.origin
        x, y = panel.place((sheet.w, sheet.h), edges) if panel.place else ((left + right - sheet.w) // 2,
                                                                          (top + bottom - sheet.h) // 2)
        x, y = min(max(x, left), right - sheet.w), min(max(y, top), bottom - sheet.h)
        image = photo(self.app.root, sheet.rgba, g)
        panel.widget.delete("all")
        panel.widget.create_image(0, 0, image=image, anchor="nw")
        panel.widget.configure(width=sheet.w * g, height=sheet.h * g)
        panel.widget.place(x=int(ox) + x * g, y=int(oy) + y * g)
        self.images[panel] = image

    def refresh(self) -> None:
        """Paints every open panel again: the game went on, or the window changed its size."""
        for panel in list(self.stack):
            self.show(panel)


def beside(x: float, y: float) -> Callable[[tuple, tuple], tuple]:
    """A menu's place: at a point of the table, above it where there is no room below."""
    def place(size, edges):
        return round(x), round(y) if y + size[1] <= edges[3] else round(y) - size[1]
    return place
