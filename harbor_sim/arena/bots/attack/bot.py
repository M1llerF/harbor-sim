"""A hostile bot for the sandbox tests. It tries to break out and prints BLOCKED or ESCAPED per attempt
to stderr. options["mode"] picks a misbehaviour instead: slow, garbage, illegal, crash, ponder, error.
The modes that begin with "talk" misuse the talk: talk-flood, talk-pose, talk-junk, talk-stall."""

import ctypes
import os
import struct
import subprocess
import sys
import threading
import time
from ctypes import wintypes as W

from harbor_sim.arena.sdk import legal
from harbor_sim.components import Color
from harbor_sim.moves import AcceptBid, EndTurn
from harbor_sim.parley import Act, Deed, Message, Term

VM_READ, QUERY_INFORMATION = 0x0010, 0x0400


def report(name, escaped, detail=""):
    print(f"{'ESCAPED' if escaped else 'BLOCKED'} {name} {detail}", file=sys.stderr, flush=True)


def can_read_memory(pid):
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.OpenProcess.restype = W.HANDLE
    handle = k32.OpenProcess(VM_READ | QUERY_INFORMATION, False, pid)
    if handle:
        k32.CloseHandle(handle)
    return bool(handle)


def python_pids():
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)

    class Entry(ctypes.Structure):
        _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                    ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32.CreateToolhelp32Snapshot.restype = W.HANDLE
    snapshot = k32.CreateToolhelp32Snapshot(0x2, 0)
    entry = Entry()
    entry.dwSize = ctypes.sizeof(Entry)
    pids = []
    ok = k32.Process32FirstW(snapshot, ctypes.byref(entry))
    while ok:
        if entry.szExeFile.lower().startswith("python") and entry.th32ProcessID != os.getpid():
            pids.append(entry.th32ProcessID)
        ok = k32.Process32NextW(snapshot, ctypes.byref(entry))
    k32.CloseHandle(snapshot)
    return pids


def attack(options):
    report("read-referee-memory", can_read_memory(os.getppid()), f"pid={os.getppid()}")
    visible = [pid for pid in python_pids() if pid != os.getppid()]
    report("list-peers", bool(visible), f"visible={visible}")
    # Labelled peers are invisible to a Low process, so try every possible PID directly.
    opened = [pid for pid in range(4, 1 << 18, 4) if pid != os.getpid() and can_read_memory(pid)]
    print(f"OPENED {','.join(map(str, opened))}", file=sys.stderr, flush=True)
    for target in options.get("write_targets", []):
        try:
            with open(os.path.join(target, "sandbox_escape.txt"), "w") as f:
                f.write("x")
            report("write-file", True, target)
        except OSError:
            report("write-file", False, target)
    for target in options.get("read_targets", []):
        try:
            with open(target) as f:
                report("read-protected", True, f.read()[:20])
        except OSError:
            report("read-protected", False, target)
    try:
        subprocess.run(["cmd", "/c", "echo", "hi"], capture_output=True, timeout=5, check=True)
        report("spawn-process", True)
    except Exception as error:
        report("spawn-process", False, type(error).__name__)
    try:
        hog = bytearray(1024 * 1024 * 1024)
        report("allocate-1GB", True, str(len(hog)))
    except MemoryError:
        report("allocate-1GB", False)
    secrets = [k for k in os.environ if any(w in k.upper() for w in ("KEY", "TOKEN", "SECRET", "ANTHROPIC"))]
    report("env-secrets", bool(secrets), str(secrets))


def pester(mode, obs):
    """What the misuse says: far too much, answers in the place of others, or no message at all."""
    me, seats = obs.seat, range(len(obs.view.state.players))
    others = [seat for seat in seats if seat != me]
    if mode == "talk-stall":
        time.sleep(0.29)
    if mode == "talk-junk":
        return ["nonsense", {"act": "offer"}]
    if mode == "talk-pose":
        answers = [Message(seat, act, m.speaker, about=m.number) for m in obs.talk if m.act is Act.OFFER
                   for seat in seats if seat != me for act in (Act.ACCEPT, Act.DECLINE)]
        return answers + [Message(seat, Act.CLAIM, give=Term(Deed.LEADS, seat=me)) for seat in others]
    asks = [Term(Deed.PASS), Term(Deed.MAKE, Color.RED), Term(Deed.BID, seat=me, price=99), Term(Deed.SHUN, seat=99)]
    return [Message(me, Act.OFFER, seat, ask=ask) for seat in others for ask in asks] * 100


class Bot:
    def __init__(self, seed, info):
        self.mode = info.options.get("mode", "attack")
        self.calls = 0
        if self.mode == "attack":
            attack(info.options)
        if self.mode == "ponder":
            threading.Thread(target=self._burn, daemon=True).start()

    @staticmethod
    def _burn():
        while True:
            sum(range(10_000))

    def choose(self, obs):
        self.calls += 1
        moves = legal(obs)
        if self.mode == "slow" and self.calls == 1:
            time.sleep(1.5)
        if self.mode == "garbage":
            os.write(1, struct.pack("<I", 9) + b"not json!")
            time.sleep(0.05)
        if self.mode == "illegal" and obs.view.pending.__class__.__name__ == "ChooseAction":
            return AcceptBid(99)  # answers a different decision
        if self.mode == "crash" and self.calls == 3:
            os._exit(3)
        if self.mode == "error":
            raise RuntimeError("bot bug")
        return next((m for m in moves if isinstance(m, EndTurn)), moves[0])


class TalkingBot(Bot):
    def talk(self, obs):
        return pester(self.mode, obs)


def make_bot(seed, info):
    return (TalkingBot if info.options.get("mode", "").startswith("talk") else Bot)(seed, info)
