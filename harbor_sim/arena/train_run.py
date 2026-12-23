"""Runs a developer's training command inside its budget:

    python -m harbor_sim.arena.train_run --who A -- python my_training.py --resume

- The command runs in a named Windows job: pinned to the training CPUs, a memory cap, a process cap.
- Time is charged by QueryUnbiasedInterruptTime, so machine sleep or hibernation is never charged.
- The round's budget is kept in runs/competition/ledger/<who>.json. When it is spent the job is
  killed, and new jobs are refused. Only one job per developer runs at a time.
- No job starts on battery below 25%.
Your training must checkpoint: a killed job keeps only what it wrote."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from . import sandbox
from .paths import COMPETITION

LEDGER = COMPETITION / "ledger"
TRAINING_CPUS = 0b11111100  # logical CPUs 2-7; 0-1 stay free for the user
MEMORY_MB = 4096
PROCESSES = 64


def job_name(who: str) -> str:
    return f"harbor_train_{who}"


def battery() -> tuple[bool, int]:
    """(on AC, percent)."""
    class Status(ctypes.Structure):
        _fields_ = [("ACLineStatus", ctypes.c_byte), ("BatteryFlag", ctypes.c_byte),
                    ("BatteryLifePercent", ctypes.c_byte), ("SystemStatusFlag", ctypes.c_byte),
                    ("BatteryLifeTime", ctypes.c_ulong), ("BatteryFullLifeTime", ctypes.c_ulong)]
    status = Status()
    ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(status))
    percent = status.BatteryLifePercent & 0xFF
    return status.ACLineStatus == 1, 100 if percent == 255 else percent


def load_ledger(who: str) -> dict:
    path = LEDGER / f"{who}.json"
    return json.loads(path.read_text()) if path.exists() else {}


def save_ledger(who: str, ledger: dict) -> None:
    LEDGER.mkdir(parents=True, exist_ok=True)
    (LEDGER / f"{who}.json").write_text(json.dumps(ledger, indent=1))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--who", required=True, choices=["A", "B"])
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args()
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        sys.exit("give the command after --")

    ledger = load_ledger(args.who)
    budget, used = ledger.get("budget_seconds", 0.0), ledger.get("used_seconds", 0.0)
    if ledger.get("running"):
        sys.exit(f"a job is already running for {args.who} (pid {ledger['running']}); one at a time")
    if used >= budget:
        sys.exit(f"training budget spent: {used / 60:.1f} of {budget / 60:.1f} min")
    on_ac, percent = battery()
    if not on_ac and percent < 25:
        sys.exit(f"on battery at {percent}%: not starting a job")

    job = sandbox.Job(sandbox.Limits(memory_mb=MEMORY_MB, cpu_percent=100, processes=PROCESSES,
                                     affinity=TRAINING_CPUS), name=job_name(args.who))
    process = subprocess.Popen(command, creationflags=sandbox.CREATE_SUSPENDED)
    job.assign(int(process._handle))
    sandbox._nt.NtResumeProcess(int(process._handle))
    ledger["running"] = process.pid
    save_ledger(args.who, ledger)
    left = budget - used
    print(f"[train_run] {args.who}: started pid {process.pid}; {left / 60:.1f} min of budget left", flush=True)

    last = sandbox.unbiased_seconds()
    killed = False
    try:
        while process.poll() is None:
            time.sleep(1.0)
            now = sandbox.unbiased_seconds()
            used += now - last
            last = now
            ledger["used_seconds"] = used
            save_ledger(args.who, ledger)
            if used >= budget:
                print("[train_run] budget spent: killing the job", flush=True)
                job.terminate()
                killed = True
                process.wait()
    finally:
        job.terminate()
        job.close()
        ledger = load_ledger(args.who)
        ledger["used_seconds"] = used
        ledger.pop("running", None)
        ledger.setdefault("jobs", []).append({"command": " ".join(command)[:300], "end": time.time(),
                                              "exit": process.returncode, "killed": killed})
        save_ledger(args.who, ledger)
    print(f"[train_run] done: exit {process.returncode}; used {used / 60:.1f} of {budget / 60:.1f} min",
          flush=True)
    sys.exit(process.returncode or 0)


if __name__ == "__main__":
    main()
