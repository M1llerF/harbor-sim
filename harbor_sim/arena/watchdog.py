"""Kills heavy runs that bypass the training budget: `python -m harbor_sim.arena.watchdog --who A`.

Every few seconds it looks at every python process started after the watchdog. One that has used
more than --cpu-limit CPU-seconds and is not inside the developer's training job is killed, and the
event is logged to runs/competition/ledger/violations.jsonl. Run it only during development windows."""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import time
from ctypes import wintypes as W

from .train_run import LEDGER, job_name

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.restype = W.HANDLE
_k32.OpenJobObjectW.restype = W.HANDLE
_k32.CreateToolhelp32Snapshot.restype = W.HANDLE


class _Entry(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def python_processes():
    snapshot = _k32.CreateToolhelp32Snapshot(0x2, 0)
    entry = _Entry()
    entry.dwSize = ctypes.sizeof(_Entry)
    ok = _k32.Process32FirstW(snapshot, ctypes.byref(entry))
    while ok:
        if entry.szExeFile.lower().startswith("python"):
            yield entry.th32ProcessID
        ok = _k32.Process32NextW(snapshot, ctypes.byref(entry))
    _k32.CloseHandle(snapshot)


def times(handle) -> tuple[float, float]:
    """(creation time in seconds since 1601, CPU seconds)."""
    created, exited, kernel, user = (ctypes.c_ulonglong() for _ in range(4))
    _k32.GetProcessTimes(handle, ctypes.byref(created), ctypes.byref(exited), ctypes.byref(kernel), ctypes.byref(user))
    return created.value / 1e7, (kernel.value + user.value) / 1e7


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--who", required=True)
    parser.add_argument("--cpu-limit", type=float, default=180.0)
    args = parser.parse_args()
    started = (time.time() + 11644473600)  # seconds since 1601, like GetProcessTimes
    spared = {os.getpid(), os.getppid()}
    while True:
        job = _k32.OpenJobObjectW(0x0004, False, job_name(args.who))  # JOB_OBJECT_QUERY
        for pid in python_processes():
            if pid in spared:
                continue
            handle = _k32.OpenProcess(0x0400 | 0x0001, False, pid)  # QUERY_INFORMATION | TERMINATE
            if not handle:
                continue
            created, cpu = times(handle)
            in_job = W.BOOL(False)
            if job:
                _k32.IsProcessInJob(handle, job, ctypes.byref(in_job))
            if created > started and cpu > args.cpu_limit and not in_job.value:
                _k32.TerminateProcess(handle, 1)
                LEDGER.mkdir(parents=True, exist_ok=True)
                with open(LEDGER / "violations.jsonl", "a") as f:
                    f.write(json.dumps({"who": args.who, "pid": pid, "cpu": cpu, "time": time.time()}) + "\n")
            _k32.CloseHandle(handle)
        if job:
            _k32.CloseHandle(job)
        time.sleep(5)


if __name__ == "__main__":
    main()
