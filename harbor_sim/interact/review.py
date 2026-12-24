"""Tells the player how their moves do: the chance of winning now, and what their last action changed it by.

An action is compared with playing on in the usual way from the same position, so a good one gains and a poor
one loses. Only what the player could know counts: a sealed bid is judged before the others are opened. The
judging runs on its own thread, and `look` never waits for it."""

from __future__ import annotations

import ctypes as ct
import threading
from typing import Optional

from ..arena.observation import build_observation
from ..state import GameState
from ..view import observe
from .session import GameSession


class MoveReview:
    """Needs the house bot's engine (bots.HOUSE_BOT.ready)."""

    def __init__(self, session: GameSession):
        self.session, self.seat = session, session.human
        self.problem = ""
        session.history.cursors[self.seat] = 0    # a new judge hears the whole game
        self._judge = None
        self._known: dict = {}                    # (position, turn to look ahead to) -> chance of winning
        self._news: list = []                     # what happened since the judge last looked
        self._wanted: list = []
        self._now = self._choice = None
        self._lock = threading.Lock()
        self._work: Optional[threading.Thread] = None

    @property
    def busy(self) -> bool:
        return self._work is not None

    @property
    def started(self) -> bool:
        return self._now is not None

    @property
    def judging(self) -> bool:
        """Whether the last action is still being judged."""
        return self._choice is not None and self.change is None and not self.problem

    @property
    def chance(self) -> Optional[float]:
        """The chance of winning now, None until it is known."""
        if self.session.finished:
            winners = self.session.winners()
            return (self.seat in winners) / len(winners)
        return self._known.get(self._now)

    @property
    def change(self) -> Optional[float]:
        """What the last action changed it by, None without one or until it is known."""
        if self._choice is None or any(key not in self._known for key in self._choice):
            return None
        before, after = self._choice
        return self._known[after] - self._known[before]

    def look(self) -> None:
        """Takes in the position on the table and has it judged."""
        from ..ai import bridge
        from ..ai.bot import HORIZON
        session = self.session
        if self.problem or session.over:
            return

        def key(state: GameState):
            return bytes(bridge.to_native(observe(state, self.seat).state))
        state = session.ahead() or session.state
        choice, self._choice = session.latest_choice(), None
        until = (choice[0] if choice else state).turn + HORIZON[session.config.players]
        self._now = key(state), until
        wanted = [self._now]
        if choice is not None:
            before = key(choice[0])
            after = bridge.NState.from_buffer_copy(before)
            bridge.load().house_apply(ct.byref(after), ct.byref(bridge.move_to_native(choice[1])))
            self._choice = (before, until), (bytes(after), until)
            wanted = [*self._choice, self._now]
        with self._lock:
            if len(session.history.entries) > session.history.cursors[self.seat] or self._judge is None and not self._news:
                self._news.append(build_observation(session.committed, self.seat, session.history))
            self._wanted = [k for k in wanted if k not in self._known]
            if self._wanted and self._work is None:
                self._work = threading.Thread(target=self._run, daemon=True)
                self._work.start()

    def _run(self) -> None:
        from ..ai import bridge
        from ..ai.judge import Judge
        try:
            while True:
                with self._lock:
                    news, self._news = self._news, []
                    key = next((k for k in self._wanted if k not in self._known), None)
                    if key is None:
                        self._news = news         # for the next time
                        self._work = None
                        return
                if self._judge is None:
                    self._judge = Judge(self.seat, self.session.config.players)
                for observation in news:
                    self._judge.learn(observation)
                self._known[key] = self._judge.chance(bridge.NState.from_buffer_copy(key[0]), key[1])
        except Exception as error:                # the game goes on without it
            self.problem, self._work = str(error) or type(error).__name__, None
