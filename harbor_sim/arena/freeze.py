"""Freezing: the engine snapshot and the developers' submissions.

    python -m harbor_sim.arena.freeze engine                  # copy the engine to runs/competition/engine
    python -m harbor_sim.arena.freeze submit A 1 FOLDER       # archive FOLDER as A round 1, scan, smoke-test
    python -m harbor_sim.arena.freeze verify PATH             # check a frozen folder against its manifest

Every frozen folder carries MANIFEST.json (SHA-256 per file) and its digest is printed; the
orchestrator keeps the digests and evaluation re-verifies them."""

from __future__ import annotations

import compileall
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

from .paths import COMPETITION, ENGINE_ROOT, LOW_PYTHON_DIR

ENGINE_COPY = COMPETITION / "engine"
ARCHIVE = COMPETITION / "archive"
ENGINE_PARTS = ["*.py", "engine", "agents", "arena", "search"]
MAX_SUBMISSION_MB = 50

FLAGGED = {
    r"\bctypes\b": "ctypes (native calls)", r"\bsubprocess\b": "subprocess", r"\bsocket\b": "network",
    r"\burllib\b|\bhttp\.client\b|\brequests\b": "network", r"\bmultiprocessing\b": "processes",
    r"\bos\.(system|popen|startfile|exec|spawn)": "process launch", r"_winapi|\bmsvcrt\b|\bwinreg\b": "OS internals",
    r"\bsys\._getframe\b|\bgc\.get_objects\b|\binspect\.stack\b": "stack/heap introspection",
    r"\b__import__\b|\bimportlib\b": "dynamic import", r"\beval\(|\bexec\(": "eval/exec",
    r"\.\.[\\/]|[A-Za-z]:[\\/]|~[\\/]": "path outside the package", r"\bthreading\b": "threads (pondering is charged)",
}


def manifest(folder: Path) -> dict[str, str]:
    files = sorted(p for p in folder.rglob("*") if p.is_file() and "__pycache__" not in p.parts
                   and p.name != "MANIFEST.json")
    return {p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}


def digest(entries: dict[str, str]) -> str:
    return hashlib.sha256(json.dumps(entries, sort_keys=True).encode()).hexdigest()


def write_manifest(folder: Path) -> str:
    entries = manifest(folder)
    (folder / "MANIFEST.json").write_text(json.dumps(entries, indent=1, sort_keys=True))
    compileall.compile_dir(str(folder), quiet=1)  # bots run at Low integrity and cannot write caches
    return digest(entries)


def verify(folder: Path, expected_digest: str | None = None) -> str:
    recorded = json.loads((folder / "MANIFEST.json").read_text())
    actual = manifest(folder)
    if actual != recorded:
        changed = sorted(set(actual.items()) ^ set(recorded.items()))
        raise SystemExit(f"{folder}: files differ from the manifest: {changed[:5]}")
    if expected_digest and digest(actual) != expected_digest:
        raise SystemExit(f"{folder}: manifest digest differs from the recorded one")
    return digest(actual)


def freeze_engine() -> str:
    if ENGINE_COPY.exists():
        shutil.rmtree(ENGINE_COPY)
    source = ENGINE_ROOT / "harbor_sim"
    target = ENGINE_COPY / "harbor_sim"
    target.mkdir(parents=True)
    for part in ENGINE_PARTS:
        for path in source.glob(part):
            if path.is_dir():
                shutil.copytree(path, target / path.name, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            else:
                shutil.copy2(path, target / path.name)
    return write_manifest(ENGINE_COPY)


def scan(folder: Path) -> list[str]:
    findings = []
    for path in sorted(folder.rglob("*.py")):
        for number, line in enumerate(path.read_text(errors="replace").splitlines(), 1):
            for pattern, what in FLAGGED.items():
                if re.search(pattern, line):
                    findings.append(f"{path.relative_to(folder)}:{number}: {what}: {line.strip()[:120]}")
    return findings


def submit(who: str, round_no: int, source: Path) -> dict:
    size_mb = sum(p.stat().st_size for p in source.rglob("*") if p.is_file()) / 2**20
    if size_mb > MAX_SUBMISSION_MB:
        raise SystemExit(f"submission is {size_mb:.1f} MB; the limit is {MAX_SUBMISSION_MB} MB")
    if not (source / "bot.py").exists():
        raise SystemExit("a submission needs bot.py with make_bot(seed, info)")
    target = ARCHIVE / who / f"r{round_no}"
    if target.exists():
        raise SystemExit(f"{target} is already frozen")
    shutil.copytree(source, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    summary = {"who": who, "round": round_no, "path": str(target), "size_mb": round(size_mb, 2),
               "digest": write_manifest(target), "scan": scan(target), "smoke": smoke(target)}
    (target.parent / f"r{round_no}_freeze.json").write_text(json.dumps(summary, indent=1))
    return summary


def smoke(folder: Path, games: int = 12) -> dict:
    """Sandboxed games against baselines: any strike, crash or slow decision is reported."""
    from . import sandbox
    from .referee import ARENA_DIR, BotSpec, Confinement, TimeControl, run_match
    python = sandbox.low_python(LOW_PYTHON_DIR)
    baseline = ARENA_DIR / "bots" / "baseline"
    styles = ["evolved4p", "default", "shipping", "industrial", "cutprice"]
    problems, latencies, peak, finished = [], [], 0.0, 0
    for i in range(games):
        players = 3 + i % 3
        specs = [BotSpec("candidate", folder)] + [BotSpec(s, baseline, {"style": s}) for s in styles[:players - 1]]
        specs = specs[i % players:] + specs[:i % players]
        seat = next(k for k, s in enumerate(specs) if s.name == "candidate")
        result = run_match(specs, 10_000 + i, time_control=TimeControl(), confinement=Confinement(python=python))
        stats = result.seats[seat]
        finished += result.finished
        latencies += stats.latencies
        peak = max(peak, stats.peak_memory_mb)
        if stats.strikes or stats.crashed or stats.errors:
            problems.append({"game": i, "strikes": stats.strikes, "errors": stats.errors[:3]})
    latencies.sort()
    return {"games": games, "finished": finished, "problems": problems, "decisions": len(latencies),
            "p95": latencies[int(0.95 * (len(latencies) - 1))] if latencies else None,
            "max": latencies[-1] if latencies else None, "peak_mb": round(peak)}


def main() -> None:
    command = sys.argv[1]
    if command == "engine":
        print("engine digest", freeze_engine())
    elif command == "submit":
        print(json.dumps(submit(sys.argv[2], int(sys.argv[3]), Path(sys.argv[4]).resolve()), indent=1))
    elif command == "verify":
        print("ok", verify(Path(sys.argv[2]).resolve(), sys.argv[3] if len(sys.argv) > 3 else None))


if __name__ == "__main__":
    main()
