"""The main window: `python -m harbor_sim.gui [--demo] [--auto-close]`.

The table is hand-drawn pixel art for three or four players (artscene.py) on the 640x360 grid. It is centred in
the window at the largest whole-number scale that fits, full screen, with the control strip along its bottom
(strip.py): the actions, the running action's step, the supply, the scoring card, Undo, End turn, the log and the
menu.

The human acts in equivalent ways, which all select and fill in one guided flow through the
session's ActionCatalog:
- the strip's buttons
- the board: click a place for a menu of what can be done there (`at_zone`), or, inside an
  action, click a piece and then where it goes
- drags (drag.py)
- the keyboard (keys.py): one key table over the same flow steps ("?" lists them).
Mouse and keyboard share one selection of containers (select.py), so several move together.
A turn stays undoable until it is confirmed in a panel at a commit point. The bots wait for that.
Menus, questions and lists are panels over the table (panels.py), which take the keys while open.

The window is put together from parts: `HumanPlay` (human_play.py) for the human's moves, `Pacing`
(pacing.py) for the rivals', `HandOver` (handover.py) for several people at one screen and `Highlights` (highlights.py) for the marks on the table. This file
keeps the window itself, the start of a game, the drawing order and the log. launch.py starts it."""

from __future__ import annotations

import sys
import tkinter as tk
import traceback
from tkinter import ttk
from typing import Callable, Optional

from ..components import PLAYER_COLORS
from ..interact import describe
from ..interact.bots import HOUSE_BOT, load_evolved_params
from ..interact.game_record import GAMES_DIR
from ..interact.session import GameConfig, GameSession
from ..state import GameState
from ..zones import purse
from .ambient import Ambience
from .animate import play_events
from .art_layout import SEATS, SEATS_ONLY
from .artimages import load_table
from .artscene import ArtScene
from .bargaining import Bargaining
from .dialogs import Setup, final_scores, message, question, shortcuts
from .drag import DragController, Selected
from .gauge import Gauge
from .handover import HandOver
from .highlights import Highlights
from .hints import Hints
from .hours import Hours
from .human_play import HumanPlay
from .keys import KeyboardController
from .marks import TurnMarks
from .pacing import Pacing, Thought
from .panels import Panel, Panels, Words
from .renderer import Renderer
from .room import counts
from .rules_page import rules
from .select import Selection
from .settings import Settings
from .strip import StripChrome
from .talk import TalkBubbles
from .tutorial import Tutorial, lesson_config
from .whos_who import whos_who


HOUSE_LOOK_MS = 300
REST_MS = 600                                               # how long the pointer rests before a place says why


class HarborApp(HumanPlay, Pacing, HandOver, Bargaining, Highlights):
    def __init__(self, root: tk.Tk, *, delay_ms: int = 600, auto_close: bool = False,
                 stepping: str = "off", lively: bool = False, settings: Optional[Settings] = None):
        self.root = root
        self.settings = settings or Settings()              # what is remembered from one start to the next
        self.hints = Hints(self)
        self.begun: Optional[int] = None                    # the own turn that was announced last (handover.py)
        self.beginning = None                               # its band is on show, and END TURN rests
        self.tutorial: Optional[Tutorial] = None            # the lesson that is running
        self.auto_close = auto_close
        self.errors: list[str] = []
        self.session: Optional[GameSession] = None
        self.config: Optional[GameConfig] = None
        self.setup: Optional[Setup] = None        # the settings of the last game set up here
        self.scene: Optional[ArtScene] = None
        self.drawn_state: Optional[GameState] = None
        self.after_id: Optional[str] = None
        self.end_shown = False
        self.log_shown = self.talk_shown = 0                # lines and speeches already in the log panel
        self.panels = Panels(self)
        self.chrome = StripChrome(self)
        self.menu: Optional[Panel] = None                   # the last popup menu
        self.move_menu: Optional[Panel] = None              # the last one with moves to choose from
        self.menu_entries: list = []                        # its (label, command) rows, in order
        self.confirm_panel: Optional[Panel] = None
        self.hovered = None
        self.resting: Optional[str] = None                  # runs while the pointer rests on the table
        self.selection = Selection()
        self.keys = KeyboardController(self)
        self.evolved, self.evolved_note = load_evolved_params()
        self.delay = tk.IntVar(value=delay_ms)
        self.paused = tk.BooleanVar(value=False)
        self.talking = tk.BooleanVar(value=True)            # whether the rivals' speech bubbles show
        self.bubbles = TalkBubbles(self)
        self.bargaining = tk.BooleanVar(value=True)         # whether players make each other offers
        self.bargain_panel: Optional[Panel] = None          # the menu of offers, to `partner`
        self.answers_shown: Optional[Panel] = None          # the panel with several answers at once
        self.caught_up: dict[int, int] = {}                 # by seat: the turn in which it heard what it had missed
        self.unfolded: set[int] = set()                     # negotiations that show what was said, by their number
        self.asked: dict[int, object] = {}                  # by seat: its last offer to several
        self.not_asked: dict[int, str] = {}                 # and who of them could not hear it
        self.partner, self.dialled = None, {}               # `dialled`: its lines with another price or colour
        self.words: Optional[Thought] = None                # what a slow rival is about to say
        self.words_after: Optional[str] = None
        self.who: Optional[Panel] = None
        self.rules: Optional[Panel] = None
        self.leaving: Optional[Panel] = None                # asks whether the game may be left
        self.stepping = tk.StringVar(value=stepping)        # rivals wait for Next: after each "move", each "turn", or "off"
        self.holding = False                                # a rival's move or turn stays on show until Next
        self.pace = tk.DoubleVar(value=1.0)                 # reading time when rivals play on by themselves
        self.held = None                                    # the recap it belongs to
        self.fresh = 0                                      # how many of its steps had been seen before
        self.rushing = False                                # Next was pressed while a rival still plays
        self.skipping = False                               # Shift+Next: no stop before this turn is over
        self.seen_step = 0                                  # the number of the last step that was on show
        self.hand_panel: Optional[Panel] = None             # asks the next person to take the controls
        self.asked_at: Optional[str] = None                 # runs while it has only just been opened
        self.told = None                                    # the last recap that was shown to its end
        self.thought: Optional[Thought] = None
        self.marks = TurnMarks(self)
        self.judging = tk.BooleanVar(value=True)            # whether the win bar shows
        self.gauge = Gauge(self)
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
        root.protocol("WM_DELETE_WINDOW", self.quit)
        self._build()
        root.bind("<Key>", self._key)
        root.bind("<F11>", lambda _: self.toggle_full_screen())
        self.daytime = Hours(self)
        self.settings.follow(self)

    def px(self, pixels: float) -> int:
        return int(pixels * self.ui_zoom)

    def _build(self) -> None:
        self._build_table(self.root).grid(row=0, column=0, sticky="nsew")
        self.root.rowconfigure(0, weight=1)
        self.root.columnconfigure(0, weight=1)

    def _build_table(self, master: tk.Misc) -> ttk.Frame:
        frame = ttk.Frame(master)
        self.canvas = tk.Canvas(frame, highlightthickness=0, takefocus=1)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        frame.rowconfigure(0, weight=1)
        frame.columnconfigure(0, weight=1)
        self.canvas.bind("<Configure>", self._fit_table)
        self.canvas.bind("<Motion>", self._hover)
        self.canvas.bind("<Leave>", self._leave)
        self.canvas.bind("<Button-3>", lambda _: self.step_back())
        self.renderer = Renderer(self.canvas)
        self.drag = DragController(self.renderer, self)
        self.animator = self.drag.animator
        return frame

    def _fit_table(self, event) -> None:
        if self.renderer.fit(event.width, event.height):
            self.redraw()
        self.panels.refresh()

    def message(self, text: str) -> None:
        self.chrome.message(text)

    @property
    def message_text(self) -> str:
        return self.chrome.message_text

    def _key(self, event) -> Optional[str]:
        """Keys: F1 opens the rules at any time. Then an open panel comes first, and Esc closes the log or the
        Who's who. The rest go to the key table."""
        if event.keysym == "F1":
            self.show_rules()
            return "break"
        if self.panels.key(event.keysym, bool(getattr(event, "state", 0) & 0x1)):
            return "break"
        if self.tutorial is not None and self.tutorial.key(event.keysym):
            return "break"
        if event.keysym == "question":
            self.show_shortcuts()
            return "break"
        if event.keysym == "Escape" and self.panels.stack:
            self.panels.stack[-1].close()
            self.chrome.refresh()
            return "break"
        return self.keys.key(event)

    def show_scores(self) -> None:
        """The final scores again (the end-of-game window)."""
        if self.session is not None and self.session.over:
            self.panels.open(final_scores(self.session, self.new_game, self.learn))

    def show_shortcuts(self) -> None:
        self.panels.open(shortcuts())

    def show_rules(self) -> None:
        """The rules, over whatever is open. Again closes them. A piece in the hand is put down first."""
        if self.rules is not None and self.rules.open:
            self.rules.close()
        elif self.drag.pressed_at is None:
            self.rules = self.panels.open(rules())

    def _ask_first(self, yes: str, then: Callable[[], object]) -> None:
        """A game that runs is lost by this, so it asks. The question comes once, however often the window is closed."""
        if self.session is None or self.session.over:
            then()
        elif self.leaving is None or not self.leaving.open:
            text = "Leave the lesson? You can start it again from the menu." if self.tutorial is not None else (
                "Leave this game? It is not saved.")
            self.leaving = self.panels.open(question(text, yes, then))

    def quit(self) -> None:
        self._ask_first("Quit", self.root.destroy)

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
        self._ask_first("New game", self._set_up)

    def learn(self) -> None:
        """Starts the tutorial."""
        self.start(lesson_config())

    def start_lesson(self) -> None:
        self._ask_first("Learn to play", self.learn)

    def _set_up(self) -> None:
        def begin(config: GameConfig) -> None:
            if config.humans and "house" in config.bots:
                config.record_dir = GAMES_DIR
            self.setup = setup
            self.start(config)
        first = self.session is None
        setup = Setup(self.evolved is not None, self.evolved_note, self.config, self.setup)
        panel = self.panels.open(setup.panel(begin, self.quit if first else lambda: None, leaving=first,
                                              rules=self.show_rules, learn=self.learn, new=not self.settings.chosen.get("played")))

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
        self.confirm_panel = self.leaving = None
        self._begin_over()
        self.begun = None
        self.settings.choose("played", True)
        if config.lesson is None:                 # (the next game starts from the settings of the last real one)
            self.config = config
        if self.tutorial is not None:
            self.tutorial.stop()
        self.tutorial = Tutorial(self) if config.lesson is not None else None
        config.bargaining = config.bargaining and self.bargaining.get()
        session = GameSession(config, evolved=self.evolved)
        session.asks = True
        self.session, self.scene = None, None     # nothing draws until the new game's table is ready
        self.chrome.message("")
        self.canvas.delete("all")
        if not self.auto_close and not self.root.attributes("-fullscreen"):
            self.root.attributes("-fullscreen", True)       # 3x on a 1080p screen needs all of it
        scene = ArtScene(config.players, session.human, self._art_table(config, session.human))
        self.renderer.use(scene.assets, self.chrome.assets)
        self.session, self.scene = session, scene
        self.selection = Selection()
        self.root.update_idletasks()
        self.renderer.fit(self.canvas.winfo_width(), self.canvas.winfo_height())
        self.end_shown = self.holding = self.rushing = self.skipping = False
        self.asked, self.unfolded, self.caught_up, self.not_asked = {}, set(), {}, {}
        self.told = self.thought = self.held = self.hand_panel = self.words = None
        self.fresh = self.seen_step = 0
        self.log_shown = self.talk_shown = 0
        self.chrome.log_clear()
        self.gauge.start()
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
        running flow's places. Pieces move in `animation_ms`, and a sailing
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
        self.renderer.draw(sprites, self.scene)
        self.chrome.place()
        fresh = self.ambience.hear(events, before)
        self.ambience.place()
        self.marks.place()
        self.gauge.place()
        self.bubbles.place()
        self.place_deal_marks()
        self.hints.place()
        self._place_begin()
        if self.tutorial is not None:
            self.tutorial.place()
        catalog = None if session.spectating else session.catalog()
        if catalog is not None and flow is not None:
            self.show_places(catalog.flow_zones())
        self.selection.refresh(self.renderer.sprites, flow if catalog is not None else None)
        chosen = self.selection.chosen
        if chosen:
            self.drag.selected = Selected(chosen[0].token, chosen[0].zone, tuple(self.selection.all_targets()))
        self.show_keys(panel=False)
        if fresh:
            play_events(self, fresh, before, sprites, skip, animation_ms, ship_ms)

    def refresh(self, events=(), skip=(), animation_ms: int = 0, ship_ms: int = 0) -> None:
        session = self.session
        if session is None:
            return
        if not self.holding:
            self._start_answer()
            self._call()
        self._begin_turn()
        self.redraw(events, skip, animation_ms, ship_ms)
        state = session.display_state()
        self.root.title(f"Harbor Sim - seed {session.config.seed}, turn {state.turn}, {session.moves_played} moves, "
                        f"loan cards left {state.supply.loan_cards}, auction tokens left {state.bank.auction_tokens}"
                        + (" (spectating: every card is shown)" if session.spectating else ""))
        self.chrome.refresh()
        self.gauge.look()
        self._append_log()
        self.bubbles.listen()
        if self.bargain_panel is not None:
            self.bargain_panel.refresh()
        if self.answers_shown is not None:
            self.answers_shown.refresh()
        if self.who is not None:
            self.who.refresh()
        self._refresh_confirm()
        self.hints.look()

    def _hover(self, event) -> None:
        if self.drag.drag is not None:
            return
        x, y = self.renderer.to_table(event.x, event.y)
        found = self.chrome.hotspot_at(x, y) or self._panel_tip(x, y) or self.gauge.tip(x, y) or None
        self._show_tip(found, (x, y))
        if self.resting is not None:
            self.root.after_cancel(self.resting)
        self.resting = self.root.after(REST_MS, lambda: self._rest(x, y)) if found is None else None

    def _rest(self, x: float, y: float) -> None:
        """The pointer rests on the table: a place where nothing can be done says why."""
        self.resting = None
        if self.drag.drag is None:
            self._show_tip(self.why_here(x, y) or None, (x, y))

    def _leave(self, event) -> None:
        if self.resting is not None:
            self.root.after_cancel(self.resting)
            self.resting = None
        self._show_tip(None)

    def _panel_tip(self, x: float, y: float) -> str:
        """On a company panel: what its counts mean, and that you can talk to a rival there."""
        said = self.bubbles.tip(x, y)
        if self.scene is None or self.drawn_state is None or self.session is None:
            return said
        seat = next((s for s in self.scene.cell_of if self.scene.rect_of(purse(s), self.drawn_state).contains(x, y)), None)
        return said if seat is None else f"{counts(self.drawn_state, seat)} {said}".strip()

    def _show_tip(self, hotspot, at: tuple[float, float] = (0, 0)) -> None:
        if hotspot is None:
            if self.hovered is not None:
                self.renderer.tooltip(0, 0, "")
            self.hovered = None
            return
        if hotspot == self.hovered:
            return
        self.hovered = hotspot
        self.renderer.tooltip(*at, hotspot if isinstance(hotspot, str) else self.chrome.tooltip(hotspot))

    def _append_log(self) -> None:
        log, speeches = self.session.settled_log, self.session.talk.speeches
        if len(log) < self.log_shown:  # undone moves leave the log
            self.chrome.log_clear()
            self.log_shown = self.talk_shown = 0
        people = tuple(self.session.names[seat] for seat in self.session.humans)
        rows = []
        for index in range(self.log_shown, len(log) + 1):
            while self.talk_shown < len(speeches) and speeches[self.talk_shown][0] <= index:
                speech = speeches[self.talk_shown][1]
                to = f" to {speech.whom or self.session.companies[speech.to]}" if speech.to is not None else ""
                person = speech.seat in self.session.humans
                name = speech.name if not person else self.session.companies[speech.seat] if self.session.shared else "You"
                rows.append((f"{name}{to}: \"{speech.text}\"", "deal" if speech.to is not None or speech.message else "talk"))
                self.talk_shown += 1
            if index < len(log):
                line = log[index]
                rows.append((line, "turn" if line.startswith("---") else ("you" if line.startswith(people) else "")))
        self.log_shown = len(log)
        if rows:
            self.chrome.log_append(rows)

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
            self.panels.open(message("Something went wrong", "That was a mistake in the game, not yours. The game goes on from "
                                     "where it was. If something looks odd, take a step back with Undo."))
