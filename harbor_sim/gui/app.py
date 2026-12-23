"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close] [--skin art|photo] [--postscript FILE]`.

The table is drawn in a skin (skins.py), centred in the window at the largest scale that fits:
- `art` (the default): the hand-drawn pixel table (artscene.py) on the 640x360 grid at a
  whole-number scale, full screen, with the control strip along its bottom (strip.py): the
  actions, the running action's step, the supply, the scoring card, Undo, End turn, the log and
  the menu. It seats three or four players.
- `photo`: the component photos (scene.py), with the player-aid card under the human's board,
  the move panel beside it and the log at the bottom left (legacy.py); also any five-player game.
The window talks to either set of controls (its "chrome") through one face: sprites to draw,
what to place after drawing, hotspots, messages and the log.

The human acts in equivalent ways, which all select and fill in one guided flow through the
session's ActionCatalog:
- the controls: the strip's buttons, or the card's panels;
- the board: click a place for a menu of what can be done there (`at_zone`), or, inside an
  action, click a piece and then where it goes;
- drags (drag.py);
- the keyboard (keys.py): one key table over the same flow steps ("?" lists them).
Mouse and keyboard share one selection of containers (select.py), so several move together.
A turn stays undoable until it is confirmed in a dialog at a commit point; the bots wait for that."""

from __future__ import annotations

import argparse
import sys
import threading
import tkinter as tk
import traceback
from tkinter import messagebox, ttk
from typing import Optional, Sequence

from ..components import PLAYER_COLORS
from ..decisions import ChooseAction
from ..events import ShipMoved
from ..interact import describe
from ..interact.catalog import Entry
from ..interact.draft import Verdict
from ..interact.flows import CardAction, Choose
from ..interact.session import BOT_KINDS, RUNS_DIR, GameConfig, GameSession, load_evolved_params
from ..state import GameState
from .aid import menu_label
from .animate import PAYMENT, plan
from .artimages import ArtImages, load_table
from .artscene import ArtScene
from .dialogs import ConfirmDialog, EndDialog, SetupDialog
from .drag import DragController, Selected
from .keys import KeyboardController, Mode
from .legacy import LegacyChrome
from .renderer import HIGHLIGHT, Renderer
from .scene import Rect, TableScene
from .select import Item, Selection
from .skins import DEFAULT_SKIN, SKINS, resolve
from .strip import SHORTCUTS, StripChrome
from .ambient import Ambience
from .marks import TurnMarks
from .talk import TalkBubbles, WhosWho

DEMO_DELAY_MS = 15
MAX_ANIMATION_MS = 600
SHIP_ANIMATION_MS = 1600  # a sail turns and docks, so it may take longer, so the next move waits for it
HUMAN_ANIMATION_MS = 350
HUMAN_SHIP_MS = 1100
FLOW_DASH = (6, 4)
CURSOR = "#ffffff"
THINK_POLL_MS = 15
MIN_DELAY = 300                        # below this bot delay the game is being skimmed: turns do not wait to be read
# How long a move stays on show when rivals play on by themselves: a moment to find it on the board, more for
# every letter to read, and as long as a speech bubble needs, up to a limit; times the menu's pace.
READ_MS, READ_LETTER_MS, READ_MAX_MS = 1500, 50, 9000
GAMES_DIR = RUNS_DIR / "ai" / "human_games"   # games against the house bot, recorded for review
CHOSEN = "#3fd0ff"
CTRL, SHIFT = 0x4, 0x1


class Thought:
    """A slow bot's thinking on its own thread, for one position."""

    def __init__(self, session: GameSession):
        self.session, self.played = session, session.moves_played
        self.answer: dict = {}
        choice = session.bot_choice()

        def run() -> None:
            try:
                self.answer["move"] = choice()
            except Exception as error:  # raised again by `move`, on the display thread
                self.answer["error"] = error
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()

    def fits(self, session: GameSession) -> bool:
        return session is self.session and session.moves_played == self.played

    @property
    def ready(self) -> bool:
        return not self.thread.is_alive()

    def move(self):
        if "error" in self.answer:
            raise self.answer["error"]
        return self.answer["move"]


class HarborApp:
    def __init__(self, root: tk.Tk, *, delay_ms: int = 600, auto_close: bool = False,
                 postscript: Optional[str] = None, skin: Optional[str] = None, stepping: str = "off",
                 lively: bool = False):
        self.root = root
        # The look: the one asked for (the default skin if none), or the photos if its images
        # are not built (the note says how to build them).
        self.skin_name = skin
        self.skin, self.skin_note = resolve(skin)
        if self.skin_note:
            print(self.skin_note, file=sys.stderr)
        self.auto_close = auto_close
        self.postscript = postscript
        self.errors: list[str] = []
        self.session: Optional[GameSession] = None
        self.config: Optional[GameConfig] = None
        self.scene = None                                   # a TableScene or an ArtScene
        self.chrome = None                                  # a LegacyChrome or a StripChrome
        self.chromes: dict[str, object] = {}
        self.drawn_state: Optional[GameState] = None
        self.after_id: Optional[str] = None
        self.end_shown = False
        self.log_shown = self.talk_shown = 0                # lines and speeches already in the log panel
        self.menu: Optional[tk.Menu] = None                 # the last popup menu
        self.menu_entries: list = []                        # its (label, command) rows, in order
        self.confirm_dialog: Optional[ConfirmDialog] = None
        self.hovered = None
        self.selection = Selection()
        self.keys = KeyboardController(self)
        self.evolved, self.evolved_note = load_evolved_params()
        self.delay = tk.IntVar(value=delay_ms)
        self.paused = tk.BooleanVar(value=False)
        self.talking = tk.BooleanVar(value=True)            # whether the rivals' speech bubbles show
        self.bubbles = TalkBubbles(self)
        self.who: Optional[WhosWho] = None
        self.stepping = tk.StringVar(value=stepping)        # rivals wait for Next: after each "move", each "turn", or "off"
        self.holding = False                                # a rival's move or turn stays on show until Next
        self.pace = tk.DoubleVar(value=1.0)                 # reading time when rivals play on by themselves
        self.held = None                                    # the recap it belongs to
        self.fresh = 0                                      # how many of its steps had been seen before
        self.rushing = False                                # Next was pressed while a rival still plays
        self.skipping = False                               # Shift+Next: no stop before this turn is over
        self.seen_step = 0                                  # the number of the last step that was on show
        self.told = None                                    # the last recap that was shown to its end
        self.thought: Optional[Thought] = None
        self.marks = TurnMarks(self)
        self.lively = tk.BooleanVar(value=lively)           # whether chimneys smoke, trucks drive and so on
        self.ambience = Ambience(self)
        # Tk scales fonts with the screen DPI but not pixel sizes; `ui_zoom` scales the rest to match.
        self.ui_zoom = max(1.0, root.winfo_fpixels("1i") / 96)
        root.title("Harbor Sim")
        width = root.winfo_screenwidth() - 20
        height = root.winfo_screenheight() - int(80 * self.ui_zoom)
        root.geometry(f"{width}x{height}+5+0")
        root.minsize(int(900 * self.ui_zoom), int(600 * self.ui_zoom))
        root.report_callback_exception = self.on_error
        self._build()
        root.bind("<Key>", self._key)
        root.bind("<F11>", lambda _: self.toggle_full_screen())
        root.bind("<question>", lambda _: self.show_shortcuts())

    def px(self, pixels: float) -> int:
        return int(pixels * self.ui_zoom)

    def _build(self) -> None:
        self._build_table(self.root).grid(row=0, column=0, sticky="nsew")
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

    def _build_table(self, master: tk.Misc) -> ttk.Frame:
        frame = ttk.Frame(master)
        self.canvas = tk.Canvas(frame, highlightthickness=0, takefocus=1)
        self.vertical = ttk.Scrollbar(frame, orient="vertical", command=self.canvas.yview)
        self.horizontal = ttk.Scrollbar(frame, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=self.vertical.set, xscrollcommand=self.horizontal.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.canvas.bind("<MouseWheel>", lambda e: self.canvas.yview_scroll(-e.delta // 120, "units"))
        self.canvas.bind("<Configure>", self._fit_table)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", lambda _: self._show_tip(None))
        self.renderer = Renderer(self.canvas, skin=self.skin)
        self.drag = DragController(self.renderer, self)
        self.animator = self.drag.animator
        return frame

    def _fit_table(self, event) -> None:
        changed = self.renderer.fit(event.width, event.height)
        overflow = self.renderer.overflows(event.width, event.height)
        for bar, place in ((self.vertical, dict(row=0, column=1, sticky="ns")),
                           (self.horizontal, dict(row=1, column=0, sticky="ew"))):
            if overflow:
                bar.grid(**place)
            else:
                bar.grid_remove()
        if changed:
            self.redraw()

    def message(self, text: str) -> None:
        if self.chrome is not None:
            self.chrome.message(text)

    @property
    def message_text(self) -> str:
        return self.chrome.message_text if self.chrome is not None else ""

    def _key(self, event) -> Optional[str]:
        """Keys: Esc first closes the strip's log; the rest go to the key table."""
        if event.keysym == "Escape" and getattr(self.chrome, "log_open", False):
            self.chrome.toggle_log()
            return "break"
        return self.keys.key(event)

    def _use_chrome(self, kind: str) -> None:
        """The controls for this game's look, made once each; the other's widgets leave the table."""
        if kind not in self.chromes:
            self.chromes[kind] = StripChrome(self) if kind == "strip" else LegacyChrome(self)
        self.chrome = self.chromes[kind]

    def show_scores(self) -> None:
        """The final scores again (the end-of-game window)."""
        if self.session is not None and self.session.over:
            EndDialog(self.root, self.session, self.new_game)

    def toggle_full_screen(self) -> None:
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def show_shortcuts(self) -> None:
        """The keyboard shortcuts, in a small window (Esc or any click on Close shuts it)."""
        window = tk.Toplevel(self.root)
        window.title("Keyboard shortcuts")
        window.transient(self.root)
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill="both", expand=True)
        for row, (keys, what) in enumerate(SHORTCUTS):
            ttk.Label(frame, text=keys, font=("Segoe UI", 10, "bold")).grid(row=row, column=0, sticky="w", padx=(0, 16))
            ttk.Label(frame, text=what).grid(row=row, column=1, sticky="w")
        ttk.Button(frame, text="Close", command=window.destroy).grid(row=len(SHORTCUTS), column=1, sticky="e",
                                                                       pady=(10, 0))
        window.bind("<Escape>", lambda _: window.destroy())
        window.focus_set()

    def show_who(self) -> None:
        """The Who's who panel, once; it follows the game while it is open."""
        if self.who is None or not self.who.winfo_exists():
            self.who = WhosWho(self)
        self.who.lift()

    def toggle_talk(self) -> None:
        self.talking.set(not self.talking.get())
        if not self.talking.get():
            self.bubbles.silence()

    def new_game(self) -> None:
        if self.session and not self.session.over:
            if not messagebox.askyesno("Harbor Sim", "Abandon the current game?", parent=self.root):
                return
        dialog = SetupDialog(self.root, self.evolved is not None, self.evolved_note, self.config)
        self.root.wait_window(dialog)
        config = dialog.result
        if config is not None:
            if config.human_seat is not None and "house" in config.bots:
                config.record_dir = GAMES_DIR
            self.start(config)

    def start(self, config: GameConfig) -> None:
        self._cancel_tick()
        self._close_confirm()
        self.config = config
        session = GameSession(config, evolved=self.evolved)
        self.session, self.scene = None, None     # nothing draws until the new game's table is ready
        skin, note = resolve(self.skin_name, config.players)
        if note and skin is not self.skin:
            print(note, file=sys.stderr)
        if self.chrome is not None:
            self.chrome.message("")
        self.canvas.delete("all")
        if skin.art:
            self._use_chrome("strip")
            if not self.auto_close and not self.root.attributes("-fullscreen"):
                self.root.attributes("-fullscreen", True)   # 3x on a 1080p screen needs all of it
            scene = ArtScene(config.players, session.human, self._art_table(config, session.human))
            self.renderer.use(skin, ArtImages(self.canvas, (scene.assets, self.chrome.assets)))
        else:
            self._use_chrome("legacy")
            scene = TableScene(config.players, session.human)
            if skin is not self.skin:
                self.renderer.use(skin)
        self.skin = skin
        self.session, self.scene = session, scene
        self.chrome.start(self.scene)
        self.selection = Selection()
        self.renderer.set_table(self.scene.size)
        self.root.update_idletasks()
        self.renderer.fit(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.end_shown = self.holding = self.rushing = self.skipping = False
        self.told = self.thought = self.held = None
        self.fresh = self.seen_step = 0
        self.log_shown = self.talk_shown = 0
        self.chrome.log_clear()
        self.bubbles.start()
        self.refresh()
        self.ambience.start()
        self.canvas.focus_set()
        self._schedule_tick()

    def _art_table(self, config: GameConfig, focus: Optional[int]):
        """The seating's pixel table: from the cache, or drawn (a few seconds, once per seating)."""
        colours = config.colors or PLAYER_COLORS[:config.players]
        seats = ArtScene.seating(config.players, {i: c.value for i, c in enumerate(colours)}, focus)
        width, height = max(1, self.canvas.winfo_width()), max(1, self.canvas.winfo_height())
        self.canvas.configure(background=self.renderer.skin.sea)
        self.canvas.create_text(width / 2, height / 2, text="Preparing the table...", fill="#f6f0de",
                                font=("Segoe UI", 16, "bold"), tags=("preparing",))
        self.root.update_idletasks()
        table = load_table(seats)
        self.canvas.delete("preparing")
        return table

    def redraw(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        """Draws the table: the running flow's preview, else what the human may see, then the
        card's live parts and the running flow's places. Pieces move in `animation_ms`; a sailing
        ship (and everything with it) in `ship_ms`."""
        session = self.session
        if session is None or self.scene is None:
            return
        before = self.renderer.sprites
        flow = session.flow
        self.drawn_state = flow.preview if flow is not None else session.display_state()
        sprites = self.scene.layout(self.drawn_state, flow, session.sealed_bidders())
        sprites += self.chrome.sprites(self.drawn_state)
        self.animator.forget()
        self.drag.selected = None
        self.renderer.draw(sprites)
        self.chrome.place()
        self.ambience.place()
        self.marks.place()
        self.bubbles.place()
        catalog = None if session.spectating else session.catalog()
        state = self.drawn_state
        self.chrome.draw(catalog, None if state.game_over or state.pending is None else state.turn_state.stage)
        if catalog is not None and flow is not None:
            zones = catalog.flow_zones()
            self.renderer.highlight([quad for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones)
                                     if zone in zones], tag="flow", dash=FLOW_DASH)
        self.selection.refresh(self.renderer.sprites, flow if catalog is not None else None)
        chosen = self.selection.chosen
        if chosen:
            self.drag.selected = Selected(chosen[0].token, chosen[0].zone, tuple(self.selection.all_targets()))
        self.show_keys(panel=False)
        if events:
            tweens = plan(events, before, sprites, skip, getattr(self.scene, "payment", PAYMENT))
            self.animator.play(tweens, ship_ms if any(t.route for t in tweens) else animation_ms)

    def banner(self) -> str:
        session = self.session
        prefix = "Your turn: " if session.human_to_move else ""
        return prefix + session.status()

    def refresh(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        session = self.session
        if session is None:
            return
        if not self.holding:
            self._start_answer()
        self.redraw(events, skip, animation_ms, ship_ms)
        state = session.state
        self.root.title(f"Harbor Sim - seed {session.config.seed}, turn {state.turn}, {session.moves_played} moves, "
                        f"loan cards left {state.supply.loan_cards}, auction tokens left {state.bank.auction_tokens}"
                        + (" (spectating: every card is shown)" if session.spectating else ""))
        self.chrome.refresh()
        self._append_log()
        self.bubbles.listen()
        if self.who is not None and self.who.winfo_exists():
            self.who.update_rows()
        self._refresh_confirm()

    def _start_answer(self) -> None:
        """An answer to another player's decision (a bid, reshelving...) opens its flow at once,
        unless it would finish without the human choosing anything."""
        session = self.session
        if (not session.human_to_move or session.pending_commit or session.flow is not None
                or isinstance(session.state.pending, ChooseAction)):
            return
        catalog = session.catalog()
        entries = [entry for entry in catalog.entries() if entry.flow is not None]
        if len(entries) == 1 and not catalog.run(entries[0]).complete:
            session.start_flow(entries[0])

    def picked_text(self) -> str:
        """The selection, for the controls: how many containers, and what buying them costs."""
        chosen = self.selection.chosen
        if not chosen:
            return ""
        flow = self.session.flow if self.session else None
        cost = 0
        if flow is not None and not self.selection.pricing():
            cost = sum(item.zone.key for item in chosen if isinstance(item.zone.key, int)
                       and item.zone.owner != self.session.human)
        return f"{len(chosen)} selected" + (f" (${cost})" if cost else "")

    def show_keys(self, panel: bool = True) -> None:
        """Draws the keyboard's and the selection's marks: the highlighted container (white), the
        selected ones (blue), where they may go (yellow, each price lot with its key), or the
        highlighted option's places; then the panel's prompt, options and key hint."""
        canvas = self.canvas
        canvas.delete("keys")
        mode = self.keys.mode()
        selection = self.selection
        ui = self.renderer.ui
        if mode is Mode.PICK:                  # each container a number: its digit selects it
            for number, item in enumerate(selection.items[:10], start=1):
                self._badge(item, str(number % 10))
        if mode in (Mode.PRICE, Mode.PICK):
            for item in selection.chosen:
                self._mark(item, CHOSEN, ui(3), max(2, round(ui(3))))
            if selection.cursor is not None:
                self._mark(selection.cursor, CURSOR, ui(6), max(2, round(ui(3))))
            targets = selection.all_targets()
            me = self.session.human
            badge = max(14, ui(20))
            for zone, quad, _ in self.scene.zone_rects(self.drawn_state, targets):
                if zone not in targets:
                    continue
                canvas.create_polygon(*self.renderer._points(quad), fill="", outline=HIGHLIGHT,
                                      width=max(2, round(ui(3))), tags=("keys",))
                if mode is Mode.PRICE and zone.owner == me and isinstance(zone.key, int):
                    x, y = self.renderer.to_canvas(quad.bbox.x0, quad.bbox.y0)
                    canvas.create_rectangle(x, y, x + badge, y + badge, fill=HIGHLIGHT, outline="", tags=("keys",))
                    canvas.create_text(x + badge / 2, y + badge / 2, text=str(zone.key), font=self.renderer.font(17),
                                       fill="#1d2a38", tags=("keys",))
        elif mode is Mode.CHOOSE:
            flow = self.session.flow
            options = list(flow.options())
            if options:
                value = options[min(self.keys.option, len(options) - 1)]
                zones = set(flow.step.zones(flow, value))
                for zone, quad, _ in self.scene.zone_rects(self.drawn_state, zones):
                    if zone in zones:
                        canvas.create_polygon(*self.renderer._points(quad), fill="", outline=CURSOR,
                                              width=max(2, round(ui(4))), tags=("keys",))
        if panel and self.session is not None:
            self.chrome.refresh()

    def _badge(self, item: Item, text: str) -> None:
        """A small number plate on a container's top-left corner."""
        index = self.selection.sprite_of.get(item)
        if index is None:
            return
        box = self.renderer.sprites[index].quad.bbox
        x, y = self.renderer.to_canvas(box.x0, box.y0)
        size = max(12, self.renderer.ui(16))
        self.canvas.create_rectangle(x - size / 2, y - size / 2, x + size / 2, y + size / 2, fill=HIGHLIGHT,
                                     outline="#1d2a38", tags=("keys",))
        self.canvas.create_text(x, y, text=text, font=self.renderer.font(13), fill="#1d2a38", tags=("keys",))

    def _mark(self, item: Item, colour: str, pad: float, width: int) -> None:
        index = self.selection.sprite_of.get(item)
        if index is None:
            return
        box = self.renderer.sprites[index].quad.bbox
        x0, y0 = self.renderer.to_canvas(box.x0, box.y0)
        x1, y1 = self.renderer.to_canvas(box.x1, box.y1)
        self.canvas.create_rectangle(x0 - pad, y0 - pad, x1 + pad, y1 + pad, outline=colour, width=width,
                                     tags=("keys",))

    def start_action(self, action: CardAction) -> Verdict:
        """Starts an action by name (a key; the same entries as the card's panel)."""
        catalog = self.session.catalog()
        found = catalog.by_action().get(action)
        if found is not None and not found.available:
            self.message(f"{action.value}: {found.reason}.")
            return Verdict(False, found.reason)
        if action is CardAction.END_TURN:
            return self.end_turn()
        entries = [entry for entry in catalog.entries() if entry.action is action]
        if not entries:
            self.message(f"{action.value}: not possible now.")
            return Verdict(False, "not possible now")
        return self.start_entry(entries[0])

    def move_selection(self, dst=None, price: Optional[int] = None) -> Verdict:
        """Moves the selected containers (else the highlighted one) to a place, or each onto the
        lot of `price` in its own store, as one step; refused as a whole, with the reason."""
        selection = self.selection
        items = selection.moving()
        if not items:
            self.message("Nothing to move here now.")
            return Verdict(False, "nothing to move")
        if price is not None and price not in set(selection.prices()) | {item.zone.key for item in items}:
            reason = (f"no ${price} lot for {'these containers' if len(items) > 1 else 'this container'}: "
                      f"use {_spans(selection.prices())}")
            self.message(reason[:1].upper() + reason[1:] + ".")
            return Verdict(False, reason)
        return self.flow_op("group", selection.moves(items, dst, price))

    def done(self) -> Verdict:
        """The Done button: in a picking step the selection is the pick, so it is taken first."""
        if self.keys.mode() is Mode.PICK and self.selection.chosen:
            return self.take_selection()
        return self.flow_op("done")

    def drop_group(self, dst) -> Verdict:
        return self.move_selection(dst)

    def take_selection(self) -> Verdict:
        """Enter in a picking step: takes the selected containers (or, if nothing is selected and
        the step still needs one, the highlighted one) to where they go, then finishes the step."""
        flow = self.session.flow
        selection = self.selection
        items = list(selection.chosen)
        minimum = flow.step.minimum(flow) if callable(flow.step.minimum) else flow.step.minimum
        if not items and flow.moved < minimum and selection.cursor is not None:
            items = [selection.cursor]
        if items:
            verdict = self.flow_op("group", selection.moves(items))
            if not verdict or self.session.flow is not flow:
                return verdict
        return self.flow_op("done")

    def band(self, x0: float, y0: float, x1: float, y1: float, state: int = 0) -> None:
        """A box drawn on empty table selects the movable containers whose centres lie in it
        (with Ctrl, adds them to the selection)."""
        box = Rect(min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1))
        inside = [item for item, k in self.selection.sprite_of.items()
                  if box.contains(self.renderer.sprites[k].x, self.renderer.sprites[k].y)]
        if not state & CTRL:
            self.selection.clear()
        self.selection.add(inside)
        if inside:
            self.selection.set_cursor(inside[0])
        self.sync_held()

    def sync_held(self) -> None:
        """Keeps click-to-place's held piece in step with the selection, and redraws the marks."""
        chosen = self.selection.chosen
        self.drag.select(Selected(chosen[0].token, chosen[0].zone, tuple(self.selection.all_targets()))
                         if chosen else None)
        self.show_keys()

    def start_entry(self, entry: Entry) -> Verdict:
        """Starts an entry from the card, a board menu or the panel (a free move plays at once)."""
        session = self.session
        played = session.moves_played
        if session.flow is not None and session.flow._history and not entry.current:
            verdict = Verdict(False, "finish or cancel the current action first")
        else:
            verdict = session.start_flow(entry)
        self._after_human(verdict, played)
        return verdict

    def flow_op(self, op: str, *args) -> Verdict:
        played = self.session.moves_played
        verdict = self.session.flow_step(op, *args)
        self._after_human(verdict, played)
        return verdict

    def end_turn(self) -> Verdict:
        """End turn: always confirmed in the dialog that follows."""
        played = self.session.moves_played
        verdict = self.session.request_end_turn()
        self._after_human(verdict, played)
        return verdict

    def confirm(self) -> Verdict:
        """Confirms the turn at a commit point; the bots then carry on."""
        if self.session is None:
            return Verdict(False, "no game")
        verdict = self.session.confirm_commit()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def back(self) -> Verdict:
        """The confirm dialog's Back: reopens the latest action at its last step."""
        verdict = self.session.back()
        self._after_human(verdict, self.session.moves_played)
        return verdict

    def drop(self, token, src, dst) -> Verdict:
        """A piece placed by click-to-place: the same drop as a drag."""
        played = self.session.moves_played
        verdict = self.session.drop(token, src, dst)
        self._after_human(verdict, played)
        return verdict

    def _after_human(self, verdict: Verdict, played: int) -> None:
        self.holding = False
        if not verdict:
            self.message(verdict.reason[:1].upper() + verdict.reason[1:] + ".")
            self.refresh()
            return
        self.message("")
        self.selection.clear()  # what was selected has moved
        self._hold()                                          # your answer may have moved a rival's turn on
        animate = self.delay.get() > 0
        self.refresh(self.session.last_events if self.session.moves_played > played else (),
                     animation_ms=HUMAN_ANIMATION_MS if animate else 0, ship_ms=HUMAN_SHIP_MS if animate else 0)
        self._go_on()

    def after_drop(self, played: int) -> None:
        self._after_human(Verdict(True), played)

    def undo(self) -> None:
        """Cancels the running action, or takes back the turn's latest move (also the dialog's Undo last)."""
        if self.session and self.session.undo():
            self.message("")
            self.refresh()

    def _refresh_confirm(self) -> None:
        """Opens the confirm dialog at a commit point, and closes it once the turn is confirmed or undone."""
        session = self.session
        if not session.pending_commit:
            self._close_confirm()
            return
        if self.confirm_dialog is not None:
            return
        shown = session.display_state()
        actions = [describe.option_text(move, shown, session.human, session.names) for move in session.turn_moves()]
        self.confirm_dialog = ConfirmDialog(self.root, session.pending_commit, actions, self.confirm,
                                            self.undo, self.back if session.can_back else None)

    def _close_confirm(self) -> None:
        dialog, self.confirm_dialog = self.confirm_dialog, None
        if dialog is not None:
            dialog.destroy()

    def click(self, x: float, y: float, piece: Optional[int], state: int = 0) -> None:
        """A click on the table (no drag): the card, a piece to place, an option's place, or a
        board place's menu of what can be done there. Ctrl+click adds a container to the
        selection or takes it out; Shift+click selects the run from the highlighted one."""
        session = self.session
        if session is None:
            return
        hotspot = self.chrome.hotspot_at(x, y)
        on_piece = piece is not None and self.renderer.sprites[piece].token is not None
        if hotspot is not None and not on_piece:
            self.chrome.click(hotspot, (x, y))
            return
        if getattr(self.scene, "controls", None) is not None and self.scene.controls.contains(x, y) and not on_piece:
            return                                   # the strip, between its buttons
        if self.holding:                             # a click anywhere on the table goes on, like Space
            self.next()
            return
        if not session.human_to_move:
            self.message("Watching the bots." if session.spectating else "Wait for your turn.")
            return
        if session.pending_commit:
            self.message("Confirm or undo your turn first.")
            return
        sprite = self.renderer.sprites[piece] if piece is not None else None
        item = self.selection.item_at(piece)
        if item is not None and state & (CTRL | SHIFT):
            if state & CTRL:
                self.selection.toggle(item)
                self.selection.set_cursor(item)
            else:
                self.selection.range_to(item)
            self.sync_held()
            return
        selected = self.drag.selected
        group = len(self.selection.chosen) > 1
        if selected is not None:
            self.drag.select(None)
            zones = self.scene.zones_at(x, y, self.drawn_state, selected.targets)
            dst = next((zone for zone in zones if zone in selected.targets), None)
            if dst is not None:
                if group:
                    self.move_selection(dst)
                else:
                    self.drop(selected.token, selected.src, dst)
                return
            self.selection.clear()
            if sprite is not None and (sprite.token, sprite.zone) == (selected.token, selected.src):
                self.message("")
                self.show_keys()
                return
        flow = session.flow
        if sprite is not None and flow is not None and flow.targets(sprite.token, sprite.zone):
            self._select(sprite, flow.targets(sprite.token, sprite.zone), item)
            return
        zone = sprite.zone if sprite is not None else self.scene.zone_at(
            x, y, self.drawn_state, list(flow.staged) if flow is not None else ())
        if zone is None:
            return
        if flow is not None and isinstance(flow.step, Choose) and not isinstance(flow.options(), range):
            step = flow.step
            options = [value for value in flow.options() if zone in step.zones(flow, value)]
            if options:
                self.offer([(step.text(flow, v), lambda v=v: self.flow_op("choose", v)) for v in options], (x, y))
                return
        if flow is not None and flow._history:
            self.message("Finish or cancel the current action first, or click a piece to place it.")
            return
        entries = [entry for entry in session.catalog().at_zone(zone) if not entry.current]
        if not entries and sprite is not None:
            targets = session.drag_targets(sprite.token, sprite.zone)
            if targets:
                self._select(sprite, targets)
                return
        if not entries:
            self.message("Nothing to do there now.")
            return
        self.offer([(menu_label(entry), lambda e=entry: self.start_entry(e)) for entry in entries], (x, y))

    def _select(self, sprite, targets, item: Optional[Item] = None) -> None:
        self.selection.only(item)
        self.drag.select(Selected(sprite.token, sprite.zone, tuple(targets)))
        self.message("Now click where it goes.")
        if item is not None:
            self.show_keys()

    def offer(self, rows: list, at: tuple[float, float], force_menu: bool = False) -> None:
        """Runs a single choice at once, or pops up a menu of (label, command) rows at a table point."""
        if len(rows) == 1 and not force_menu:
            rows[0][1]()
            return
        menu = tk.Menu(self.root, tearoff=0)
        for label, command in rows:
            menu.add_command(label=label, command=command)
        self.menu, self.menu_entries = menu, rows
        x, y = self.renderer.to_canvas(*at)
        self.post_menu(menu, self.canvas.winfo_rootx() + int(x - self.canvas.canvasx(0)),
                       self.canvas.winfo_rooty() + int(y - self.canvas.canvasy(0)))

    def post_menu(self, menu: tk.Menu, x: int, y: int) -> None:
        menu.tk_popup(x, y)

    def _hover(self, event) -> None:
        if self.chrome is None or self.drag.drag is not None:
            return
        x, y = self.renderer.to_table(self.canvas.canvasx(event.x), self.canvas.canvasy(event.y))
        self._show_tip(self.chrome.hotspot_at(x, y), (x, y))

    def _show_tip(self, hotspot, at: tuple[float, float] = (0, 0)) -> None:
        if hotspot is None:
            if self.hovered is not None:
                self.renderer.tooltip(0, 0, "")
            self.hovered = None
            return
        if hotspot == self.hovered:
            return
        self.hovered = hotspot
        self.renderer.tooltip(*at, self.chrome.tooltip(hotspot))

    def _append_log(self) -> None:
        log, speeches = self.session.log, self.session.talk.speeches
        if len(log) < self.log_shown:  # undone moves leave the log
            self.chrome.log_clear()
            self.log_shown = self.talk_shown = 0
        me, rows = self._human_name(), []
        for index in range(self.log_shown, len(log) + 1):
            while self.talk_shown < len(speeches) and speeches[self.talk_shown][0] <= index:
                speech = speeches[self.talk_shown][1]
                rows.append((f"{speech.name}: \"{speech.text}\"", "talk"))
                self.talk_shown += 1
            if index < len(log):
                line = log[index]
                rows.append((line, "turn" if line.startswith("---") else ("you" if line.startswith(me) else "")))
        self.log_shown = len(log)
        if rows:
            self.chrome.log_append(rows)

    def _human_name(self) -> str:
        session = self.session
        return session.names[session.human] if session.human is not None else "\0"

    def toggle_pause(self) -> None:
        self.paused.set(not self.paused.get())
        if self.chrome is not None:
            self.chrome.paused_changed()
        if self.paused.get():
            self._cancel_tick()
        elif self.holding:
            self._go_on()                                   # (what is on show gets its reading time again)
        else:
            self._schedule_tick(0)

    def _schedule_tick(self, delay: Optional[int] = None) -> None:
        self._cancel_tick()
        self.after_id = self.root.after(self.delay.get() if delay is None else delay, self._tick)

    def _cancel_tick(self) -> None:
        if self.after_id is not None:
            self.root.after_cancel(self.after_id)
            self.after_id = None

    # --- turn by turn ----------------------------------------------------------------------------
    @property
    def watching(self) -> bool:
        """Whether a rival's turn is on show: one is being played, or has ended and waits to be read."""
        session = self.session
        return session is not None and not session.over and (self.holding or not session.human_to_move)

    @property
    def recap(self):
        """The rival's turn on show, or None."""
        if not self.watching:
            return None
        return self.held if self.holding else self.session.recaps.current

    def _hold(self) -> None:
        """What a rival has just done stays on show until Next: every move, or the whole turn once it is over.
        If rivals play on by themselves every move stays too, long enough to read (`_reading_ms`); only at a
        very short bot delay is the game being skimmed, and nothing waits."""
        session, last, now = self.session, self.session.recaps.last, self.session.recaps.current
        skimming = self.stepping.get() == "off" and self.delay.get() < MIN_DELAY
        by_move = self.stepping.get() != "turn" and not skimming
        if last is not None and last is not self.told:                     # a turn has just ended
            self.skipping = False
            if last.seat == session.human or session.over or skimming or by_move and last.steps and not self._news(last):
                self.told = last
                self.rushing = False
            else:
                self._show_until_next(last)
        elif (by_move and not self.skipping and not session.over and not session.human_to_move
              and now.seat != session.human and self._news(now)):
            self._show_until_next(now)

    def _news(self, recap) -> list:
        """The steps that no stop has shown yet."""
        return [step for step in recap.steps if step.number > self.seen_step]

    def _show_until_next(self, recap) -> None:
        news = self._news(recap)
        self.holding, self.rushing = True, False
        self.held, self.fresh = recap, len(recap.steps) - len(news)
        self.seen_step = max([self.seen_step, *(step.number for step in news)])

    def _go_on(self, wait: Optional[int] = None) -> None:
        """After a move is shown: the next bot starts thinking at once, and plays when this has been seen."""
        session, delay = self.session, self.delay.get()
        self._think_ahead()
        if not self.holding:
            if session.over or session.bots_may_act:
                self._schedule_tick(0 if self.rushing else delay if wait is None else wait)
        elif self.stepping.get() == "off" and not self.paused.get():
            self._cancel_tick()
            self.after_id = self.root.after((wait or 0) + self._reading_ms(), self.next)

    def _reading_ms(self) -> int:
        """How long what is on show takes to read, with what is being said about it."""
        words = sum(len(step.text(self.session.names)) for step in self.held.steps[self.fresh:])
        return int(self.pace.get() * min(READ_MAX_MS, max(READ_MS + READ_LETTER_MS * words, self.bubbles.time_left())))

    def next(self, whole_turn: bool = False) -> None:
        """The Next key or button: on from what is on show; while a rival is playing, straight to the next stop.
        `whole_turn`: no stop before the turn is over."""
        session = self.session
        if session is None or not self.watching:
            return
        if self.paused.get():
            self.paused.set(False)
        self.skipping = whole_turn and self.recap is session.recaps.current
        if not self.holding:
            self.rushing = True
            self.animator.finish()
            self._schedule_tick(0)
            return
        self.holding, self.told = False, session.recaps.last      # (what a turn's end shows ends that turn)
        self.rushing = self.skipping
        self.bubbles.silence()
        self.animator.finish()
        self.refresh()
        if session.bots_may_act:
            self._schedule_tick(0)

    def stepping_changed(self) -> None:
        """The menu's choice: what is already on show goes on once rivals no longer wait."""
        if self.holding:
            self._go_on()

    def _think_ahead(self) -> None:
        session = self.session
        if not session.over and session.bot_is_slow and (self.thought is None or not self.thought.fits(session)):
            self.thought = Thought(session)

    def _tick(self) -> None:
        self.after_id = None
        session = self.session
        if session is None:
            return
        if session.over:
            self._finish()
            return
        if self.paused.get() or self.holding or not session.bots_may_act:
            return
        if session.bot_is_slow:                               # it thinks while the window keeps running
            self._think_ahead()
            if not self.thought.ready:
                self.after_id = self.root.after(THINK_POLL_MS, self._tick)
                return
            thought, self.thought = self.thought, None
            session.bot_play(thought.move())
        else:
            session.bot_step()
        self._after_bot()

    def _after_bot(self) -> None:
        self._hold()
        delay = 0 if self.rushing else self.delay.get()
        ship_ms = min(SHIP_ANIMATION_MS, int(delay * 1.4))
        sailed = any(isinstance(event, ShipMoved) for event in self.session.last_events)
        self.refresh(self.session.last_events, animation_ms=min(MAX_ANIMATION_MS, int(delay * 0.8)), ship_ms=ship_ms)
        self._go_on(max(delay, ship_ms + 80) if sailed and delay else delay)

    def _finish(self) -> None:
        if self.end_shown:
            return
        self.end_shown = True
        self.refresh()
        EndDialog(self.root, self.session, self.new_game)
        if self.postscript:
            _, _, right, bottom = (float(v) for v in self.canvas.cget("scrollregion").split())
            self.canvas.postscript(file=self.postscript, colormode="color", x=0, y=0, width=right, height=bottom)
        if self.auto_close:
            print(self._summary())
            self.root.after(800, self.root.destroy)

    def _summary(self) -> str:
        session = self.session
        rows = describe.score_rows(session.scores(), session.names)
        lines = [f"game {'finished' if session.finished else 'stalled'} after {session.state.turn} turns, "
                 f"{session.moves_played} moves; winners: {[session.names[w] for w in session.winners()]}"]
        lines += ["  " + "  ".join(row) for row in rows]
        if self.renderer.images.missing:
            lines.append(f"missing images: {sorted(self.renderer.images.missing)}")
        return "\n".join(lines)

    def on_error(self, kind, value, trace) -> None:
        text = "".join(traceback.format_exception(kind, value, trace))
        self.errors.append(text)
        print(text, file=sys.stderr)
        if self.auto_close:
            self.root.destroy()
        else:
            messagebox.showerror("Harbor Sim error", str(value), parent=self.root)


def _spans(prices: list[int]) -> str:
    return "/".join(f"${p}" for p in prices) if prices else "another lot"


def parse_args(argv: Optional[Sequence[str]]) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m harbor_sim.gui", description="Play Harbor Sim against bots.")
    parser.add_argument("--demo", action="store_true", help="all seats are bots; play to the end automatically")
    parser.add_argument("--auto-close", action="store_true", help="close the window when the game ends")
    parser.add_argument("--players", type=int, default=4, choices=(3, 4, 5), help="players in a --demo game")
    parser.add_argument("--seed", type=int, default=None, help="seed for a --demo game")
    parser.add_argument("--bot", choices=tuple(BOT_KINDS), default="heuristic", help="who plays a --demo game")
    parser.add_argument("--delay", type=int, default=None, help="bot delay in ms (default 450, or 15 with --demo)")
    parser.add_argument("--postscript", help="save the table as PostScript at the end of the game")
    parser.add_argument("--skin", choices=tuple(SKINS), default=DEFAULT_SKIN,
                        help=f"the table's look (default {DEFAULT_SKIN}; photo if its images are not built)")
    return parser.parse_args(argv)


def use_screen_pixels() -> None:
    """On Windows, draw at the screen's real resolution instead of being scaled up and blurred."""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    use_screen_pixels()
    root = tk.Tk()
    delay = args.delay if args.delay is not None else (DEMO_DELAY_MS if args.demo else 450)
    app = HarborApp(root, delay_ms=delay, auto_close=args.auto_close, postscript=args.postscript, skin=args.skin,
                    stepping="off" if args.demo else "move", lively=True)
    if args.demo:
        config = GameConfig(players=args.players, human_seat=None, bots=[args.bot] * args.players, seed=args.seed)
        root.after(50, lambda: app.start(config))
    else:
        root.after(50, app.new_game)
    root.mainloop()
    return 1 if app.errors else 0
