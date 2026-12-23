"""The photo table's controls: the player-aid card under the human's board, the move panel right of it,
and the log with the game's buttons at the bottom left.

The window keeps this for the photo skin and for five players, which the pixel table does not seat yet.
It is the control strip (strip.StripChrome) with another face: the same commands, log, menu and messages,
painted on two sheets that lie on the table."""

from __future__ import annotations

from typing import Optional, Union

from ..decisions import ChooseAction
from ..interact.flow_run import CardAction, Choose
from . import lettering
from .aid import AidCard, Hotspot, availability, hotspot_entries, menu_label
from .game_log import INK
from .geometry import Rect
from .sheet import BUTTON_H, Hot, Sheet
from .strip import StripChrome
from .strip_view import page_of

PAD, LINE = 5, lettering.LINE
STEP = BUTTON_H + 3                               # from one row of buttons to the next


class LegacyChrome(StripChrome):
    def __init__(self, app):
        super().__init__(app)
        self.aid: Optional[AidCard] = None
        self.hot: list[Hot] = []                  # the sheets' hotspots, in table units

    # --- the window's face -----------------------------------------------------------------------
    def start(self, scene) -> None:
        self.aid = AidCard(self.app.renderer, scene.card)
        self.message("")

    def sprites(self, state) -> list:
        return self.aid.sprites(state, self.app.session.human)

    def draw(self, catalog, stage) -> None:
        self.aid.draw(catalog, stage)

    def place(self) -> None:
        """Paints the move panel and the log, and lays them on the table at their places."""
        app = self.app
        app.renderer.clear("panel")
        self.hot = []
        if app.scene is None or app.session is None:
            return
        self._lay(self._paint_side, app.scene.side)
        self._lay(self._paint_move, app.scene.panel)

    refresh = place

    def _place_message(self) -> None:
        self.place()                              # the move panel has a line for it

    def _lay(self, paint, rect: Rect) -> None:
        renderer = self.app.renderer
        unit = renderer.grid / renderer.scale     # table units to one pixel of the sheet
        sheet = Sheet(int(rect.w / unit), int(rect.h / unit), "ink")
        sheet.box(1, 1, sheet.w - 1, sheet.h - 1, "asphalt_dk")
        paint(sheet)
        renderer.stamp(sheet.rgba, *renderer.to_canvas(rect.x0, rect.y0), "panel")
        for hot in sheet.hot:
            r = hot.rect
            self.hot.append(Hot(hot.name, Rect(r.x0 * unit, r.y0 * unit, r.x1 * unit, r.y1 * unit).moved(rect.x0, rect.y0),
                                hot.action, hot.command, hot.value, hot.tip, hot.enabled))

    def hotspot_at(self, x: float, y: float) -> Union[Hot, Hotspot, None]:
        hot = next((h for h in reversed(self.hot) if h.rect.contains(x, y)), None)
        return hot or (self.aid.hotspot_at(x, y) if self.aid is not None else None)

    def tooltip(self, hotspot) -> str:
        return hotspot.tip if isinstance(hotspot, Hot) else self.aid.tooltip(hotspot)

    def click(self, hotspot, at) -> None:
        """A button of the sheets does what the strip's does, and a panel of the card starts its action
        (a menu when it stands for several entries)."""
        app = self.app
        session = app.session
        if isinstance(hotspot, Hot):
            if hotspot.command == "pause":
                app.toggle_pause()
            else:
                super().click(hotspot, at)
            return
        if session.spectating:
            app.message("Watching the bots.")
            return
        catalog = session.catalog_ahead()
        found = availability(catalog, catalog.by_action(), hotspot)
        if not found.available:
            app.message(f"{hotspot.name}: {found.reason}.")
        elif hotspot.action is CardAction.END_TURN:
            app.end_turn()
        else:
            app.offer([(menu_label(entry), lambda e=entry: app.start_entry(e))
                       for entry in hotspot_entries(catalog, hotspot)], at)

    # --- the log and the game's buttons ----------------------------------------------------------
    def _paint_side(self, sheet: Sheet) -> None:
        sheet.words("Game log", PAD, 4, "yellow")
        room, foot = sheet.w - 2 * PAD, sheet.h - BUTTON_H - 5
        lines = [(words, INK.get(tag, "grey1")) for line, tag in self.log_panel.lines[-40:]
                 for words in lettering.fill(line, room)]
        for k, (words, ink) in enumerate(lines[-((foot - 20) // LINE):]):
            sheet.words(words, PAD, 17 + k * LINE, ink)
        x = PAD
        for label, command, tip in (("Resume" if self.app.paused.get() else "Pause", "pause", "Stop or go on"),
                                    ("Log", "log", "The whole log"), ("Menu", "menu", "Speed, new game, rules")):
            x = sheet.button(x, foot, label, "hot" if command == "log" and self.log_open else "on", command=command,
                             tip=tip) + 4

    # --- the move panel --------------------------------------------------------------------------
    def _paint_move(self, sheet: Sheet) -> None:
        """Whose turn, what to do now, the step's options and buttons, Undo and End turn, and the keys."""
        app = self.app
        session, room = app.session, sheet.w - 2 * PAD
        flow = session.flow
        ahead = session.ahead()
        foot = sheet.h - BUTTON_H - 5

        def say(words: str, y: int, colour: str) -> int:
            for line in lettering.fill(words, room) if words else ():
                sheet.words(line, PAD, y, colour)
                y += LINE
            return y

        y = say(app.banner(), 4, "yellow")
        y = say(self._summary(), y + 2, "white")
        y = say(app.picked_text(), y, "shallow_lt")
        y = say(self.message_text or app.going_on_text(), y, "orange") + 2
        if app.watching and app.holding:
            sheet.button(PAD, y, "Next", "go", "Space", command="next", tip="On to the next move")
            y += STEP
        elif session.human_to_move and not session.pending_commit:
            y = self._answers(sheet, y, foot)
        open_turn = (session.turn is not None or flow is not None) and not app.must_answer
        free = not session.pending_commit
        can_end = (session.human_to_move and free and (flow is None or ahead is not None)
                   and isinstance(session.state.pending, ChooseAction))
        x = sheet.button(PAD, foot, "Undo", "on" if open_turn and free else "off", command="undo", tip="Backspace")
        sheet.button(x + 4, foot, "End turn", "on" if can_end else "off", "E", action=CardAction.END_TURN)
        hint = lettering.fill(app.keys.hint(), room)
        if y + len(hint) * LINE <= foot - 3:
            say(app.keys.hint(), foot - 3 - len(hint) * LINE, "grey2")

    def _summary(self) -> str:
        session = self.app.session
        if session.pending_commit:
            return "Is this right? Confirm your turn."
        if not session.human_to_move:
            return "Game over." if session.over else ("Watching the bots." if session.spectating
                                                     else "Waiting for the bots...")
        flow = session.flow
        if flow is not None:
            cost = f" Cost ${flow.draft.cost}." if flow.draft.cost else ""
            if self.app.buying_on:
                return ""                         # (the message line says how it goes on)
            return f"{flow.describe_step()}:" if isinstance(flow.step, Choose) else f"{flow.describe_step()}.{cost}"
        return ("Choose an action: a key, the card under your board, a place on the table, or drag a piece."
                if isinstance(session.state.pending, ChooseAction) else "")

    def _answers(self, sheet: Sheet, y: int, foot: int) -> int:
        """The options one to a line (one button for a menu of them where they do not fit), then the
        step's own buttons."""
        app = self.app
        flow, room = app.session.flow, sheet.w - 2 * PAD
        rows: list[tuple] = []                    # label, state, command, value
        fixed: list[tuple] = []
        if flow is None:
            if not isinstance(app.session.state.pending, ChooseAction):
                rows = [(menu_label(entry), "on", "entry", entry) for entry in app.session.catalog().entries()]
        else:
            step = flow.step
            if isinstance(step, Choose):
                options = flow.options()
                if isinstance(options, range):
                    value = int(app.keys.amount) if app.keys.amount else options[0]
                    fixed += [("-", "on", "amount", -1), (f"Set {step.text(flow, value)}", "go", "choose", value), ("+", "on", "amount", 1)]
                else:
                    options = list(options)
                    cursor = min(app.keys.option, len(options) - 1)
                    texts = [step.text(flow, value) for value in options]
                    texts = [text if sheet.button_width(f"{k}  {text}") <= room else flow.short(value)
                             for k, (text, value) in enumerate(zip(texts, options), start=1)]
                    rows = [(f"{k + 1}  {texts[k]}", "go" if k == cursor else "on", "choose", value)
                            for k, value in enumerate(options)]
                    lines = max(1, int(foot - y) // STEP - 1)
                    if len(rows) > lines:
                        page = page_of(cursor, len(rows), lambda a, b: b - a < lines)
                        rows = [*rows[page.start:page.stop], (f"{len(rows) - len(page)} more...", "on", "options", None)]
            if not isinstance(step, Choose) or step.default:
                fixed.append(("Done", "go", "done", None))
            if flow._history:
                fixed.append(("Back", "on", "back", None))
            fixed.append(("Cancel", "off" if app.must_answer else "on", "cancel", None))
        for label, state, command, value in rows:
            sheet.button(PAD, y, lettering.clip(label, room - 9), state, command=command, value=value, tip=label)
            y += STEP
        x = PAD
        for label, state, command, value in fixed:
            if x > PAD and x + sheet.button_width(label) > sheet.w - PAD:
                x, y = PAD, y + STEP
            x = sheet.button(x, y, label, state, command=command, value=value) + 4
        return y + STEP if fixed else y
