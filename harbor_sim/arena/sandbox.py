"""OS-level confinement for bot processes (Windows, no admin rights needed).

- A bot runs on a copy of the interpreter whose file carries a Low integrity label, so the process
  runs at Low integrity. It cannot write medium-labelled files (the whole user profile), and it cannot
  open the medium-integrity referee to read its memory.
- The process starts suspended. Its process object gets a Medium no-read-up/no-write-up label before
  it runs anything, so other Low bots cannot open it either. The referee still can.
- It joins a job object: a memory cap, a hard CPU cap, one process at most (no children), and it is
  killed when the job handle closes.

On other platforms `spawn` falls back to a plain subprocess, with no confinement (development only)."""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
from ctypes import wintypes as W
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

WINDOWS = sys.platform == "win32"
CREATE_SUSPENDED = 0x4
CREATE_NO_WINDOW = 0x08000000

_PROCESS_SDDL = "S:(ML;;NRNWNX;;;ME)"     # medium label, no read/write/execute up
_FOLDER_SDDL = "S:(ML;OICI;NRNWNX;;;ME)"  # the same, inherited by everything inside


@dataclass(frozen=True)
class Limits:
    memory_mb: int = 512
    cpu_percent: float = 100 / max(1, os.cpu_count() or 1)  # one logical CPU of the machine
    processes: int = 1
    affinity: Optional[int] = None  # CPU mask, None leaves the default


if WINDOWS:
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _adv = ctypes.WinDLL("advapi32", use_last_error=True)
    _nt = ctypes.WinDLL("ntdll")

    class _IoCounters(ctypes.Structure):
        _fields_ = [(n, ctypes.c_ulonglong) for n in (
            "ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
            "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]

    class _BasicLimit(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
                    ("LimitFlags", W.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", W.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", W.DWORD), ("SchedulingClass", W.DWORD)]

    class _ExtendedLimit(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", _BasicLimit), ("IoInfo", _IoCounters),
                    ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]

    class _CpuRate(ctypes.Structure):
        _fields_ = [("ControlFlags", W.DWORD), ("CpuRate", W.DWORD)]

    class _Accounting(ctypes.Structure):
        _fields_ = [("TotalUserTime", ctypes.c_longlong), ("TotalKernelTime", ctypes.c_longlong),
                    ("ThisPeriodTotalUserTime", ctypes.c_longlong), ("ThisPeriodTotalKernelTime", ctypes.c_longlong),
                    ("TotalPageFaultCount", W.DWORD), ("TotalProcesses", W.DWORD),
                    ("ActiveProcesses", W.DWORD), ("TotalTerminatedProcesses", W.DWORD)]

    _k32.CreateJobObjectW.restype = W.HANDLE
    _k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, W.LPCWSTR]
    _k32.SetInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD]
    _k32.QueryInformationJobObject.argtypes = [W.HANDLE, ctypes.c_int, ctypes.c_void_p, W.DWORD, ctypes.c_void_p]
    _k32.AssignProcessToJobObject.argtypes = [W.HANDLE, W.HANDLE]
    _k32.TerminateJobObject.argtypes = [W.HANDLE, W.UINT]
    _k32.CloseHandle.argtypes = [W.HANDLE]
    _k32.QueryUnbiasedInterruptTime.argtypes = [ctypes.POINTER(ctypes.c_ulonglong)]
    _adv.SetSecurityInfo.argtypes = [W.HANDLE, ctypes.c_int, W.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                     ctypes.c_void_p, ctypes.c_void_p]
    _adv.SetNamedSecurityInfoW.argtypes = [W.LPWSTR, ctypes.c_int, W.DWORD, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_void_p, ctypes.c_void_p]
    _nt.NtResumeProcess.argtypes = [W.HANDLE]
    _nt.NtSuspendProcess.argtypes = [W.HANDLE]


def _check(ok, what: str) -> None:
    if not ok:
        raise OSError(f"{what} failed: {ctypes.WinError(ctypes.get_last_error())}")


def _sacl(sddl: str):
    descriptor = ctypes.c_void_p()
    _check(_adv.ConvertStringSecurityDescriptorToSecurityDescriptorW(sddl, 1, ctypes.byref(descriptor), None),
           "ConvertStringSecurityDescriptor")
    present, defaulted, sacl = W.BOOL(), W.BOOL(), ctypes.c_void_p()
    _check(_adv.GetSecurityDescriptorSacl(descriptor, ctypes.byref(present), ctypes.byref(sacl),
                                          ctypes.byref(defaulted)), "GetSecurityDescriptorSacl")
    return descriptor, sacl


LABEL_SECURITY_INFORMATION = 0x10


def protect_folder(path: Path) -> None:
    """Low-integrity processes can no longer read, write or run anything under `path`."""
    _descriptor, sacl = _sacl(_FOLDER_SDDL)
    error = _adv.SetNamedSecurityInfoW(str(path), 1, LABEL_SECURITY_INFORMATION, None, None, None, sacl)
    if error:
        raise OSError(f"labelling {path} failed: {ctypes.WinError(error)}")


def _protect_process(handle: int) -> None:
    _descriptor, sacl = _sacl(_PROCESS_SDDL)
    error = _adv.SetSecurityInfo(handle, 6, LABEL_SECURITY_INFORMATION, None, None, None, sacl)
    if error:
        raise OSError(f"labelling the bot process failed: {ctypes.WinError(error)}")


def unbiased_seconds() -> float:
    """Seconds since boot, not counting sleep or hibernation."""
    if not WINDOWS:
        import time
        return time.monotonic()
    value = ctypes.c_ulonglong()
    _k32.QueryUnbiasedInterruptTime(ctypes.byref(value))
    return value.value / 1e7


def low_python(folder: Path) -> Path:
    """A copy of this interpreter labelled Low, made once in `folder`. Every process started from it
    runs at Low integrity."""
    exe = folder / "Scripts" / "python.exe"
    if exe.exists():
        return exe
    base = Path(sys.base_prefix)
    exe.parent.mkdir(parents=True, exist_ok=True)
    for dll in [base / "python.exe", *base.glob("python*.dll"), *base.glob("vcruntime*.dll")]:
        shutil.copy2(dll, exe.parent / dll.name)
    version = ".".join(map(str, sys.version_info[:3]))
    (folder / "pyvenv.cfg").write_text(
        f"home = {base}\ninclude-system-site-packages = true\nversion = {version}\n")
    subprocess.run(["icacls", str(exe), "/setintegritylevel", "Low"], check=True, capture_output=True)
    return exe


class Job:
    """A Windows job object holding one confined process tree."""

    def __init__(self, limits: Limits, name: Optional[str] = None):
        self.handle = _k32.CreateJobObjectW(None, name)
        _check(self.handle, "CreateJobObject")
        info = _ExtendedLimit()
        flags = 0x2000 | 0x400 | 0x100 | 0x8  # kill on close, die on unhandled exception, memory, process count
        if limits.affinity is not None:
            flags |= 0x10
            info.BasicLimitInformation.Affinity = limits.affinity
        info.BasicLimitInformation.LimitFlags = flags
        info.BasicLimitInformation.ActiveProcessLimit = limits.processes
        info.ProcessMemoryLimit = limits.memory_mb * 1024 * 1024
        _check(_k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)),
               "SetInformationJobObject(limits)")
        if limits.cpu_percent < 100:
            rate = _CpuRate(0x1 | 0x4, max(1, int(limits.cpu_percent * 100)))  # enable + hard cap
            _check(_k32.SetInformationJobObject(self.handle, 15, ctypes.byref(rate), ctypes.sizeof(rate)),
                   "SetInformationJobObject(cpu rate)")

    def assign(self, process_handle: int) -> None:
        _check(_k32.AssignProcessToJobObject(self.handle, process_handle), "AssignProcessToJobObject")

    def cpu_seconds(self) -> float:
        info = _Accounting()
        _check(_k32.QueryInformationJobObject(self.handle, 1, ctypes.byref(info), ctypes.sizeof(info), None),
               "QueryInformationJobObject(accounting)")
        return (info.TotalUserTime + info.TotalKernelTime) / 1e7

    def peak_memory_mb(self) -> float:
        info = _ExtendedLimit()
        _check(_k32.QueryInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info), None),
               "QueryInformationJobObject(limits)")
        return info.PeakJobMemoryUsed / (1024 * 1024)

    def terminate(self) -> None:
        if self.handle:
            _k32.TerminateJobObject(self.handle, 1)

    def close(self) -> None:
        if self.handle:
            _k32.CloseHandle(self.handle)
            self.handle = None


@dataclass
class Confined:
    process: subprocess.Popen
    job: Optional[Job]

    def cpu_seconds(self) -> float:
        return self.job.cpu_seconds() if self.job else 0.0

    def peak_memory_mb(self) -> float:
        return self.job.peak_memory_mb() if self.job else 0.0

    def kill(self) -> None:
        if self.job:
            self.job.terminate()
            self.job.close()
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=10)


def spawn(args: list[str], *, python: Optional[Path], limits: Limits, cwd: Path,
          stderr=subprocess.DEVNULL, env: Optional[dict] = None) -> Confined:
    """Starts `python args...` confined. `python=None` runs unconfined on this interpreter (dev only)."""
    clean_env = {k: os.environ[k] for k in ("SYSTEMROOT", "TEMP", "TMP", "PATH") if k in os.environ}
    # One thread for numerical libraries: fair CPU use, and far less reserved memory per process.
    clean_env.update({"OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "1", "MKL_NUM_THREADS": "1"})
    clean_env.update(env or {})
    command = [str(python or sys.executable), "-I", "-X", "utf8", "-W", "ignore", *args]
    if python is None or not WINDOWS:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr,
                                   cwd=cwd, env=clean_env)
        return Confined(process, None)
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=stderr, cwd=cwd,
                               env=clean_env, creationflags=CREATE_SUSPENDED | CREATE_NO_WINDOW)
    handle = int(process._handle)
    job = Job(limits)
    try:
        _protect_process(handle)
        job.assign(handle)
    except Exception:
        process.kill()
        job.close()
        raise
    _nt.NtResumeProcess(handle)
    return Confined(process, job)
