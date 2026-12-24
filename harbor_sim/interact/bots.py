"""Who can sit at the table: the kinds of bot, how each is made, and the parameters of the Evolved bot."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from typing import Optional

from ..agents import HeuristicAgent, HeuristicParams, RandomAgent
from ..arena.observation import GameInfo
from ..feelings import Feelings
from .small_talker import SmallTalker

EVOLVED_DIR = Path(__file__).resolve().parents[1] / "agents" / "evolved"   # what the strategy search found, unrounded
BOT_KINDS = {"house": "Strongest", "evolved": "Strong", "heuristic": "Good", "random": "Plays at random"}   # as a player reads them
PERSON = "person"    # in place of a bot: another person at this computer
HOUSE_SECONDS = 0.5  # the house bot's thinking time per decision
QUICK_CHECK = 0.4    # long enough to load an engine that is already compiled, too short to be felt


def load_evolved_params(folder: Path = EVOLVED_DIR) -> tuple[Optional[HeuristicParams], str]:
    """The parameters in `folder`'s best_params.json (the file the search writes) and where they came from, or
    (None, reason) when there is no usable file."""
    path = folder / "best_params.json"
    if not path.is_file():
        return None, f"no best_params.json in {folder.name}/"
    try:
        return HeuristicParams(**json.loads(path.read_text())), str(path)
    except (OSError, ValueError, TypeError) as error:
        return None, f"{path.name} could not be loaded: {error}"


def house_bot_problem() -> str:
    """Why the house bot cannot play here, or "" if it can: it needs its compiled engine."""
    try:
        from ..ai import bridge
        bridge.load()
    except Exception as error:  # no compiler, a blocked library, no numpy: any of them only hides this bot
        return str(error) or type(error).__name__
    return ""


class HouseBotCheck:
    """Whether the house bot can play here, without making anyone wait: its engine is compiled in the background."""

    def __init__(self) -> None:
        self.problem = ""
        self._work: Optional[threading.Thread] = None

    def start(self) -> None:
        """Begins once. Later calls change nothing."""
        if self._work is None:
            self._work = threading.Thread(target=self._check, daemon=True)
            self._work.start()
            self._work.join(QUICK_CHECK)

    def _check(self) -> None:
        self.problem = house_bot_problem()

    @property
    def preparing(self) -> bool:
        return self._work is not None and self._work.is_alive()

    @property
    def ready(self) -> bool:
        return self._work is not None and not self.preparing and not self.problem


HOUSE_BOT = HouseBotCheck()   # one for the whole program, as the engine is


def make_bot(kind: str, seed: int, evolved: Optional[HeuristicParams], seat: int = 0, players: int = 4,
             length: str = "standard", persona=None, feelings: Optional[Feelings] = None):
    """A bot that can bargain in the manner of its character, or the silent one without a `persona`."""
    if kind == "house":
        info = GameInfo(seat, players, length, 0.0, 0.0, {"seconds": HOUSE_SECONDS})
        if persona is None:
            from ..ai.bot import HouseBot
            return HouseBot(seed, info)
        from ..ai.brain import Policy
        from ..ai.talker import TalkingBot
        manner = Policy(trust=persona.word, lie=1 - persona.honest, claim=0.3 * persona.chatty)
        return TalkingBot(seed, info, manner, feelings)
    if kind == "random":
        return RandomAgent(seed)
    if kind == "evolved":
        if evolved is None:
            raise ValueError("evolved parameters are not available")
        return _voiced(HeuristicAgent(evolved, seed), seat, seed, persona, feelings)
    if kind == "heuristic":
        return _voiced(HeuristicAgent(HeuristicParams(), seed), seat, seed, persona, feelings)
    raise ValueError(f"unknown bot kind {kind!r}")


def _voiced(agent: HeuristicAgent, seat: int, seed: int, persona, feelings: Optional[Feelings]):
    return agent if persona is None else SmallTalker(agent, seat, persona, seed, feelings)
