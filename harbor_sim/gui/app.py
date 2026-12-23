"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close] [--skin art|photo]`.

The table is drawn in a skin (skins.py), centred in the window at the largest scale that fits:
- `art` (the default): the hand-drawn pixel table (artscene.py) on the 640x360 grid at a
  whole-number scale, full screen, with the control strip along its bottom (strip.py): the
  actions, the running action's step, the supply, the scoring card, Undo, End turn, the log and
  the menu. It seats three or four players.
- `photo`: the component photos (photo_scene.py), with the player-aid card under the human's board,
  the move panel beside it and the log at the bottom left (legacy.py). Every five-player game uses it.
The window talks to either set of controls (its "chrome") through one face: sprites to draw,
what to place after drawing, hotspots, messages and the log.

The human acts in equivalent ways, which all select and fill in one guided flow through the
session's ActionCatalog:
- the controls: the strip's buttons, or the card's panels
- the board: click a place for a menu of what can be done there (`at_zone`), or, inside an
  action, click a piece and then where it goes
- drags (drag.py)
- the keyboard (keys.py): one key table over the same flow steps ("?" lists them).
Mouse and keyboard share one selection of containers (select.py), so several move together.
A turn stays undoable until it is confirmed in a panel at a commit point. The bots wait for that.
Menus, questions and lists are panels over the table (panels.py), which take the keys while open.

The window is put together from parts: `HumanPlay` (human_play.py) for the human's moves, `Pacing`
(pacing.py) for the rivals' and `Highlights` (highlights.py) for the marks on the table. This file
keeps the window itself, the start of a game, the drawing order and the log. launch.py starts it."""

from __future__ import annotations

import sys
import tkinter as tk
import traceback
from tkinter import ttk
from typing import Optional

from ..components import PLAYER_COLORS
from ..interact import describe
from ..interact.bots import HOUSE_BOT, load_evolved_params
from ..interact.game_record import GAMES_DIR
from ..interact.session import GameConfig, GameSession
from ..state import GameState
from .ambient import Ambience
from .animate import play_events
from .art_layout import SEATS, SEATS_ONLY
from .artimages import ArtImages, load_table
from .artscene import ArtScene
from .dialogs import Setup, final_scores, message, question, shortcuts
from .drag import DragController, Selected
from .highlights import Highlights
from .hours import Hours
from .human_play import HumanPlay
from .keys import KeyboardController
from .legacy import LegacyChrome
from .marks import TurnMarks
from .pacing import Pacing, Thought
from .panels import Panel, Panels, Words
from .photo_scene import TableScene
from .renderer import Renderer
from .rules_page import rules
from .select import Selection
from .skins import resolve
from .strip import StripChrome
from .talk import TalkBubbles
from .whos_who import whos_who


HOUSE_LOOK_MS = 300


class HarborApp(HumanPlay, Pacing, Highlights):
    def __init__(self, root: tk.Tk, *, delay_ms: int = 600, auto_close: bool = False,
                 skin: Optional[str] = None, stepping: str = "off",
                 lively: bool = False):
        self.root = root
        # The look: the one asked for (the default skin if none), or the photos if its images
        # are not built (the note says how to build them).
        self.skin_name = skin
        self.skin, self.skin_note = resolve(skin)
        if self.skin_note:
            print(self.skin_note, file=sys.stderr)
        self.auto_close = auto_close
        self.errors: list[str] = []
        self.session: Optional[GameSession] = None
        self.config: Optional[GameConfig] = None
        self.setup: Optional[Setup] = None        # the settings of the last game set up here
        self.scene = None                                   # a TableScene or an ArtScene
        self.chrome = None                                  # a LegacyChrome or a StripChrome
        self.chromes: dict[str, object] = {}
        self.drawn_state: Optional[GameState] = None
        self.after_id: Optional[str] = None
        self.end_shown = False
        self.log_shown = self.talk_shown = 0                # lines and speeches already in the log panel
        self.panels = Panels(self)
        self.menu: Optional[Panel] = None                   # the last popup menu
        self.menu_entries: list = []                        # its (label, command) rows, in order
        self.confirm_panel: Optional[Panel] = None
        self.hovered = None
        self.selection = Selection()
        self.keys = KeyboardController(self)
        self.evolved, self.evolved_note = load_evolved_params()
        self.delay = tk.IntVar(value=delay_ms)
        self.paused = tk.BooleanVar(value=False)
        self.talking = tk.BooleanVar(value=True)            # whether the rivals' speech bubbles show
        self.bubbles = TalkBubbles(self)
        self.who: Optional[Panel] = None
        self.rules: Optional[Panel] = None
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
        self.hours = tk.StringVar(value="cycle")            # the time of day: "cycle", or always "day" or "night"
        # Tk scales fonts with the screen DPI but not pixel sizes. `ui_zoom` scales the rest to match.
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
        self.daytime = Hours(self)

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
        self._show_bars()
        if changed:
            self.redraw()
        self.panels.refresh()

    def _show_bars(self) -> None:
        """Scroll bars, where the table is larger than the window."""
        frame = self.canvas.master                # (bars that show take room the table may not need)
        overflow = self.renderer.overflows(frame.winfo_width(), frame.winfo_height())
        for bar, place in ((self.vertical, dict(row=0, column=1, sticky="ns")),
                           (self.horizontal, dict(row=1, column=0, sticky="ew"))):
            if overflow:
                bar.grid(**place)
            else:
                bar.grid_remove()

    def message(self, text: str) -> None:
        if self.chrome is not None:
            self.chrome.message(text)

    @property
    def message_text(self) -> str:
        return self.chrome.message_text if self.chrome is not None else ""

    def _key(self, event) -> Optional[str]:
        """Keys: F1 opens the rules at any time. Then an open panel comes first, and Esc closes the log or the
        Who's who. The rest go to the key table."""
        if event.keysym == "F1":
            self.show_rules()
            return "break"
        if self.panels.key(event.keysym, bool(getattr(event, "state", 0) & 0x1)):
            return "break"
        if event.keysym == "question":
            self.show_shortcuts()
            return "break"
        if event.keysym == "Escape" and self.panels.stack:
            self.panels.stack[-1].close()
            if self.chrome is not None:
                self.chrome.refresh()
            return "break"
        return self.keys.key(event)

    def _use_chrome(self, kind: str) -> None:
        """The controls for this game's look, made once each. The other's widgets leave the table."""
        if kind not in self.chromes:
            self.chromes[kind] = StripChrome(self) if kind == "strip" else LegacyChrome(self)
        self.chrome = self.chromes[kind]

    def show_scores(self) -> None:
        """The final scores again (the end-of-game window)."""
        if self.session is not None and self.session.over:
            self.panels.open(final_scores(self.session, self.new_game))

    def show_shortcuts(self) -> None:
        self.panels.open(shortcuts())

    def show_rules(self) -> None:
        """The rules, over whatever is open. Again closes them. A piece in the hand is put down first."""
        if self.rules is not None and self.rules.open:
            self.rules.close()
        elif self.drag.pressed_at is None:
            self.rules = self.panels.open(rules())

    def quit(self) -> None:
        self.root.destroy()

    def toggle_full_screen(self) -> None:
        self.root.attributes("-fullscreen", not self.root.attributes("-fullscreen"))

    def show_who(self) -> None:
        """The Who's who panel, once. It follows the game while it is open."""
        if self.session is not None and (self.who is None or not self.who.open):
            self.who = self.panels.open(whos_who(self))

    def toggle_talk(self) -> None:
        self.talking.set(not self.talking.get())
        if not self.talking.get():
            self.bubbles.silence()

    def new_game(self) -> None:
        if self.session is not None and not self.session.over:
            self.panels.open(question("Leave the game you are playing?", "New game", self._set_up, "Keep playing"))
        else:
            self._set_up()

    def _set_up(self) -> None:
        def begin(config: GameConfig) -> None:
            if config.human_seat is not None and "house" in config.bots:
                config.record_dir = GAMES_DIR
            self.setup = setup
            self.start(config)
        first = self.session is None
        setup = Setup(self.evolved is not None, self.evolved_note, self.config, self.setup)
        panel = self.panels.open(setup.panel(begin, self.quit if first else lambda: None, leaving=first,
                                              rules=self.show_rules))

        def look_again() -> None:                 # the house bot may need a while to get ready
            waiting = HOUSE_BOT.preparing
            if panel in self.panels.stack:
                panel.refresh()
                if waiting:
                    self.root.after(HOUSE_LOOK_MS, look_again)
        if HOUSE_BOT.preparing:
            self.root.after(HOUSE_LOOK_MS, look_again)

    def start(self, config: GameConfig) -> None:
        if config.players not in SEATS:
            raise ValueError(SEATS_ONLY)
        self._cancel_tick()
        for panel in list(self.panels.stack):
            panel.close()
        self.confirm_panel = None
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
        self.renderer.fit(self.canvas.winfo_width(), self.canvas.winfo_height())
        self._show_bars()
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
        self.daytime.start()
        self.canvas.focus_set()
        self._schedule_tick()

    def _art_table(self, config: GameConfig, focus: Optional[int]):
        """The seating's pixel table: from the cache, or drawn (a few seconds, once per seating)."""
        colours = config.colors or PLAYER_COLORS[:config.players]
        seats = ArtScene.seating(config.players, {i: c.value for i, c in enumerate(colours)}, focus)
        notice = self.panels.open(Panel("", [Words("Preparing the table...", "white")]))
        self.root.update_idletasks()
        table = load_table(seats)
        notice.close()
        return table

    def redraw(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        """Draws the table: the running flow's preview, else what the human may see, then the
        card's live parts and the running flow's places. Pieces move in `animation_ms`, and a sailing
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
        self.renderer.draw(sprites, self.scene, self.drawn_state)
        self.chrome.place()
        fresh = self.ambience.hear(events, before)
        self.ambience.place()
        self.marks.place()
        self.bubbles.place()
        catalog = None if session.spectating else session.catalog()
        state = self.drawn_state
        self.chrome.draw(catalog, None if state.game_over or state.pending is None else state.turn_state.stage)
        if catalog is not None and flow is not None:
            self.show_places(catalog.flow_zones())
        self.selection.refresh(self.renderer.sprites, flow if catalog is not None else None)
        chosen = self.selection.chosen
        if chosen:
            self.drag.selected = Selected(chosen[0].token, chosen[0].zone, tuple(self.selection.all_targets()))
        self.show_keys(panel=False)
        if fresh:
            play_events(self, fresh, before, sprites, skip, animation_ms, ship_ms)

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
        if self.who is not None:
            self.who.refresh()
        self._refresh_confirm()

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

    def _finish(self) -> None:
        if self.end_shown:
            return
        self.end_shown = True
        self.refresh()
        self.show_scores()
        if self.auto_close:
            print(self._summary())
            self.root.after(800, self.root.destroy)

    def _summary(self) -> str:
        session = self.session
        rows = describe.score_rows(session.scores(), session.names)
        lines = [f"game {'finished' if session.finished else 'stalled'} after {session.state.turn} turns, "
                 f"{session.moves_played} moves, winners: {[session.names[w] for w in session.winners()]}"]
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
            self.panels.open(message("Something went wrong", str(value) or kind.__name__))
