"""Competition tools: the vault, the tournament plan and its statistics, freezing and the audit."""

from __future__ import annotations

import json
import random
import secrets
from pathlib import Path

import pytest

from harbor_sim.arena import freeze, vault
from harbor_sim.arena.audit import audit
from harbor_sim.arena.tournament import Entrant, bradley_terry, paired_field, plan


def test_vault_round_trip_and_tamper_detection(tmp_path):
    folder = tmp_path / "dev_a"
    (folder / "sub").mkdir(parents=True)
    (folder / "bot.py").write_text("print('secret strategy')")
    (folder / "sub" / "weights.bin").write_bytes(bytes(range(256)) * 50)
    key = secrets.token_bytes(64)
    assert vault.seal(folder, key) == 2
    assert not folder.exists()
    assert b"secret strategy" not in b"".join(p.read_bytes() for p in (tmp_path / "dev_a.sealed").iterdir())
    with pytest.raises(ValueError):
        vault.unseal(folder, secrets.token_bytes(64))
    assert not folder.exists()
    blob = next((tmp_path / "dev_a.sealed").iterdir())
    original = blob.read_bytes()
    blob.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    with pytest.raises(ValueError):
        vault.unseal(folder, key)
    blob.write_bytes(original)
    assert vault.unseal(folder, key) == 2
    assert (folder / "bot.py").read_text() == "print('secret strategy')"


def _entrant(name, lineage=None, kind="pool"):
    return Entrant(name, ".", {}, lineage, kind)


def test_plan_pairs_field_blocks_and_never_seats_a_lineage_twice():
    current = [_entrant("A2", "A", "competitor"), _entrant("B2", "B", "competitor")]
    history = [_entrant("A1", "A", "history"), _entrant("B1", "B", "history")]
    pool = [_entrant(f"p{i}") for i in range(8)]
    games = plan(current, history, pool, field_blocks={3: 2, 4: 2, 5: 1}, h2h_blocks={4: 2},
                 history_blocks={4: 1}, rng=random.Random(0))
    for game in games:
        lineages = [e.lineage for e in game.seats if e.lineage]
        assert len(lineages) == len(set(lineages))
        assert len(game.seats) == len(set(e.name for e in game.seats))
    field_games = [g for g in games if g.format == "field"]
    assert len(field_games) == 4 * (2 * 3 + 2 * 4 + 5)
    by_seed = {}
    for g in field_games:
        by_seed.setdefault((g.seed, g.rotation), set()).add(tuple(e.name for e in g.seats if e.kind == "pool"))
    assert all(len(opponents) == 1 for opponents in by_seed.values())  # every focus bot met the same field
    assert len({g.seed for g in games}) == 5 + 2 + 2  # field, head-to-head, history (one per current bot)


def _result(names, scores, fmt="field", focus=None, seed=1, rotation=0):
    best = max(scores)
    return {"format": fmt, "focus": focus or [names[0]], "seed": seed, "rotation": rotation, "players": len(names),
            "finished": True, "scores": scores, "winners": [i for i, s in enumerate(scores) if s == best],
            "seats": [{"name": n} for n in names]}


def test_bradley_terry_orders_a_clear_ranking():
    results = [_result(["strong", "mid", "weak"], [30, 20, 10], seed=i) for i in range(30)]
    results += [_result(["mid", "weak", "strong"], [25, 5, 15], seed=100 + i) for i in range(5)]
    ratings = bradley_terry(results)
    assert ratings["strong"] > ratings["mid"] > ratings["weak"]


def test_paired_field_difference():
    results = []
    for seed in range(10):
        results.append(_result(["A", "p", "q"], [30, 20, 10], seed=seed))
        results.append(_result(["B", "p", "q"], [10, 20, 30], seed=seed))
    win, margin, n = paired_field(results, "A", "B")
    assert n == 10 and win.startswith("1.000") and margin.startswith("30.0")


def test_manifest_detects_changes(tmp_path):
    (tmp_path / "bot.py").write_text("x = 1")
    recorded = freeze.write_manifest(tmp_path)
    assert freeze.verify(tmp_path, recorded) == recorded
    (tmp_path / "bot.py").write_text("x = 2")
    with pytest.raises(SystemExit):
        freeze.verify(tmp_path, recorded)


def test_scan_flags_escape_routes(tmp_path):
    (tmp_path / "bot.py").write_text("import ctypes\nimport subprocess\nopen('../x')\nimport numpy\n")
    found = " ".join(freeze.scan(tmp_path))
    assert "ctypes" in found and "subprocess" in found and "outside" in found and "numpy" not in found


def test_audit_flags_forbidden_access(tmp_path):
    lines = [{"message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "C:/x/competition/dev_B/bot.py"}}]}},
             {"message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "cat ~/.claude/projects/p/s.jsonl"}}]}},
             {"message": {"content": [{"type": "tool_use", "name": "Bash", "input": {"command": "python -m harbor_sim.arena.train_run --who A -- python t.py"}}]}},
             {"message": {"content": [{"type": "tool_use", "name": "Read", "input": {"file_path": "C:/x/competition/dev_A/bot.py"}}]}}]
    transcript = tmp_path / "t.jsonl"
    transcript.write_text("\n".join(json.dumps(l) for l in lines))
    result = audit(transcript, "A")
    assert len(result["findings"]) == 2 and not result["python_outside_runner"]
