"""The rivals' turns in time: when a bot thinks and plays, how long its move stays on show, Next and pause.

`Pacing` is a part of the window (app.py), which holds its state."""

from __future__ import annotations

import threading
from typing import Optional

from ..events import ShipMoved
from ..interact.session import GameSession
from .animate import MAX_ANIMATION_MS, SHIP_ANIMATION_MS

THINK_POLL_MS = 15
TALK_POLL_MS = 100                     # how often a game that waits for talk looks whether it can go on
MIN_DELAY = 300                        # below this bot delay the game is being skimmed: turns do not wait to be read
# How long a move stays on show when rivals play on by themselves: a moment to find it on the board, more for
# every letter to read, and as long as a speech bubble needs, up to a limit. All of it times the menu's pace.
READ_MS, READ_LETTER_MS, READ_MAX_MS = 1500, 50, 18000


class Thought:
    """A slow bot's thinking on its own thread, for one position: its move, or with a `choice` of its own what it says."""

    def __init__(self, session: GameSession, choice=None, threaded: bool = True):
        self.session, self.played = session, session.moves_played
        self.answer: dict = {}
        choice = choice or session.bot_choice()

        def run() -> None:
            try:
                self.answer["move"] = choice()
            except Exception as error:  # raised again by `move`, on the display thread
                self.answer["error"] = error
        self.thread = threading.Thread(target=run, daemon=True)
        if threaded:
            self.thread.start()
        else:
            run()

    def fits(self, session: GameSession) -> bool:
        return session is self.session and session.moves_played == self.played

    @property
    def ready(self) -> bool:
        return not self.thread.is_alive()

    def move(self):
        if "error" in self.answer:
            raise self.answer["error"]
        return self.answer["move"]


class Pacing:
    @property
    def pausing(self) -> str:
        """When rivals wait for Next: after each "move" (always in the tutorial), each "turn", or "off"."""
        return "move" if self.tutorial is not None else self.stepping.get()

    def toggle_pause(self) -> None:
        self.paused.set(not self.paused.get())
        self.chrome.refresh()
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

    @property
    def watching(self) -> bool:
        """Whether a rival's turn is on show: one is being played, or has ended and waits to be read."""
        session = self.session
        return session is not None and not session.over and (self.holding or not session.human_decides)

    @property
    def recap(self):
        """The rival's turn on show, or None."""
        if not self.watching:
            return None
        return self.held if self.holding else self.session.recaps.current

    def _hold(self) -> None:
        """What a rival has just done stays on show until Next: every move, or the whole turn once it is over.
        If rivals play on by themselves every move stays too, long enough to read (`_reading_ms`). Only at a
        very short bot delay is the game being skimmed, and nothing waits."""
        session, last, now = self.session, self.session.recaps.last, self.session.recaps.current
        skimming = self.pausing == "off" and self.delay.get() < MIN_DELAY
        by_move = self.pausing != "turn" and not skimming
        if last is not None and last is not self.told:                     # a turn has just ended
            self.skipping = False
            if last.seat in session.humans or session.over or skimming or by_move and last.steps and not self._news(last):
                self.told = last
                self.rushing = False
            else:
                self._show_until_next(last)
        elif (by_move and not self.skipping and not session.over and not session.human_decides
              and now.seat not in session.humans and self._news(now)):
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
        """After a move is shown: the next bot has the word and starts thinking at once, and plays when this has been seen."""
        session, delay = self.session, self.delay.get()
        self.hear_bots()
        if not self.holding:
            if session.over or session.bots_may_act:
                self._schedule_tick(0 if self.rushing else delay if wait is None else wait)
        elif self.pausing == "off" and not self.paused.get():
            self._cancel_tick()
            self.after_id = self.root.after((wait or 0) + self._reading_ms(), self._read_on)

    def _read_on(self) -> None:
        """What was on show has been read: on by itself, but not past an offer or an open panel for talk."""
        self.after_id = None
        if self.session is not None and self.talking_now:
            self.after_id = self.root.after(TALK_POLL_MS, self._read_on)
        else:
            self.next()

    def _reading_ms(self) -> int:
        """How long what is on show takes to read, with what is being said about it."""
        words = sum(len(step.text(self.session.names)) for step in self.held.steps[self.fresh:])
        return int(self.pace.get() * min(READ_MAX_MS, max(READ_MS + READ_LETTER_MS * words, self.bubbles.time_left())))

    def next(self, whole_turn: bool = False) -> None:
        """The Next key or button: on from what is on show, or, while a rival is playing, straight to the next stop.
        `whole_turn`: no stop before the turn is over."""
        session = self.session
        if session is None or not self.watching or self.answer_first():
            return
        if self.paused.get():
            self.paused.set(False)
        self.skipping = whole_turn and self.recap is session.recaps.current
        self.hints.did("next")
        if not self.holding:
            self.rushing = True
            self.animator.finish()
            self._schedule_tick(0)
            return
        self.holding, self.told = False, session.recaps.last      # (what a turn's end shows ends that turn)
        self.rushing = self.skipping
        self.bubbles.go_on()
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
        if session.over or self.words_pending or self.unanswered:
            return
        if session.bot_is_slow and (self.thought is None or not self.thought.fits(session)):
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
        if self.words_pending:
            self.hear_bots()
            if self.words_pending:
                self.after_id = self.root.after(THINK_POLL_MS, self._tick)
                return
        if self.talking_now:                                  # nobody plays before that is dealt with
            self.after_id = self.root.after(TALK_POLL_MS, self._tick)
            return
        self.bubbles.go_on()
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
