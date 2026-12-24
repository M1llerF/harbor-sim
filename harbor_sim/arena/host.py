"""Runs one bot in its own process: `python -I host.py ENGINE_ROOT BOT_DIR [LIBRARY_DIR ...]`.

Talks to the referee over stdin/stdout in length-prefixed frames. The referee sends pickles
(init, decide, talk, quit), the bot answers in JSON. `print` in a bot goes to stderr."""

from __future__ import annotations

import importlib.util
import os
import pickle
import struct
import sys
import traceback


def read_frame(stream) -> bytes | None:
    header = stream.read(4)
    if len(header) < 4:
        return None
    (size,) = struct.unpack("<I", header)
    data = stream.read(size)
    return data if len(data) == size else None


def write_frame(stream, data: bytes) -> None:
    stream.write(struct.pack("<I", len(data)) + data)
    stream.flush()


def load_bot_module(bot_dir: str):
    spec = importlib.util.spec_from_file_location("bot", os.path.join(bot_dir, "bot.py"))
    module = importlib.util.module_from_spec(spec)
    sys.modules["bot"] = module
    spec.loader.exec_module(module)
    return module


def main() -> None:
    engine_root, bot_dir, libraries = sys.argv[1], sys.argv[2], sys.argv[3:]
    sys.path[:0] = [engine_root, bot_dir]
    sys.path.extend(libraries)  # isolated mode skips the user site, where numpy is installed
    channel_in, channel_out = sys.stdin.buffer, sys.stdout.buffer
    sys.stdout = sys.stderr
    sys.stdin = open(os.devnull)

    from harbor_sim.arena.codec import dumps, encode_move
    from harbor_sim.parley import to_json

    bot = None
    while True:
        frame = read_frame(channel_in)
        if frame is None:
            return
        message = pickle.loads(frame)
        kind = message[0]
        if kind == "quit":
            return
        try:
            if kind == "init":
                _, info, seed = message
                bot = load_bot_module(bot_dir).make_bot(seed, info)
                reply = {"ready": True, "talks": callable(getattr(bot, "talk", None))}
            elif kind == "decide":
                _, seq, observation = message
                reply = {"seq": seq, "move": encode_move(bot.choose(observation))}
            elif kind == "talk":
                _, seq, observation = message
                reply = {"seq": seq, "talk": [to_json(said) for said in bot.talk(observation)]}
            else:
                reply = {"error": f"unknown message {kind!r}"}
        except Exception:
            reply = {"seq": message[1] if kind in ("decide", "talk") else None,
                     "error": traceback.format_exc(limit=8)[-2000:]}
        write_frame(channel_out, dumps(reply))


if __name__ == "__main__":
    main()
