"""A file record of a game: every committed move, with what the house bot was thinking, and every offer, answer and
claim, for later review."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Optional

from ..arena.codec import encode_move
from ..moves import Move
from ..parley import Message, to_json
from ..state import GameState

GAMES_DIR = Path(__file__).resolve().parents[1] / "runs" / "ai" / "human_games"   # games against the house bot


class GameRecord:
    """One JSON line per move or message in `path`. Nothing is written when the game's config names no folder."""

    def __init__(self, config):
        self.path: Optional[Path] = None
        if config.record_dir is None:
            return
        Path(config.record_dir).mkdir(parents=True, exist_ok=True)
        self.path = Path(config.record_dir) / f"{time.strftime('%Y%m%d-%H%M%S')}-seed{config.seed}.jsonl"
        self._write({"players": config.players, "length": config.length, "seed": config.seed, "human": config.human_seat,
                     "humans": config.humans,
                     "bots": [config.bot_kind(seat) for seat in range(config.players)]})

    def add(self, before: GameState, actor: int, move: Move, agent) -> None:
        if self.path is None:
            return
        row = {"turn": before.turn, "actor": actor, "move": encode_move(move), "cash": [p.cash for p in before.players]}
        thoughts = getattr(agent, "last", None) or {}
        if thoughts:
            row["thoughts"] = {**thoughts, "top": [(encode_move(m), v, n) for m, v, n in thoughts.get("top", ())]}
        self._write(row)

    def say(self, message: Message) -> None:
        if self.path is not None:
            self._write({"turn": message.turn, "speaker": message.speaker, "number": message.number, "said": to_json(message)})

    def _write(self, row: dict) -> None:
        with open(self.path, "a", encoding="utf-8") as file:
            file.write(json.dumps(row) + "\n")
