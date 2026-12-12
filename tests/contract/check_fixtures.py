"""Offline preflight for contract data and the negative-control index."""

import ast
import json
import re
import tomllib
from pathlib import Path


HERE = Path(__file__).resolve().parent


def read(path):
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".jsonl":
        return [json.loads(line) for line in text.splitlines()]
    if path.suffix == ".json":
        return json.loads(text)
    if path.suffix == ".toml":
        return tomllib.loads(text)
    raise ValueError(f"Unknown fixture format: {path.name}")


def main():
    data = {}
    for path in sorted((HERE / "fixtures").iterdir()):
        data[path.name] = read(path)
        print(f"{path.name} parsed")

    oracle = data["expected.json"]
    heldout = {f"H{i}" for i in range(1, 7)}
    tasks = heldout | {f"P{i}" for i in range(1, 6)} | {"C1"}
    assert tasks == oracle["baseline"].keys() == oracle["expected"].keys()

    receipts = data["receipts.jsonl"]
    fail, review, passed, duplicate, unmatched = receipts
    assert [r["outcome"] for r in receipts[:3]] == ["fail", "accepted", "pass"]
    assert {r["work_ref"] for r in receipts[:4]} == {"{work_ref:1}"}
    assert fail["plan"]["strategy"] == "join"
    assert passed["plan"] == dict(fail["plan"], strategy="exists")
    assert duplicate == passed and unmatched["work_ref"] == "never-issued"
    assert len({r["receipt_id"] for r in receipts}) == 4

    notes = data["notes.json"]
    assert set(notes) == {"T1", "T2", "T3", "T5", "inventory", "finance", "conflict"}
    used = {"{work_ref:1}"}
    for name, group in notes.items():
        checked = name in ("T3", "T5")
        assert len(group) == (1 if checked else 2)
        for note in group:
            ref = note["work_ref"]
            assert re.fullmatch(r"\{work_ref:\d+\}", ref) and ref not in used
            used.add(ref)
            [claim] = note["claims"]
            assert bool(claim.get("check_sql")) == checked
            assert 1 <= len(claim["statement"]) <= 300

    usage = data["usage.jsonl"]
    assert [set(row) & {"prompt", "response"} for row in usage] == [set(), {"prompt"}, {"response"}]
    plan = data["plan.toml"]
    assert set(plan["tasks"]) == heldout and plan["client"] == "deterministic"
    assert plan["runs_per_task"] >= 1 and plan["min_gain"] == 1
    assert data["invalid-plan.toml"]["runs_per_task"] == 0
    print("Fixture structure checked, including the invalid run count")

    tree = ast.parse((HERE / "test_contract.py").read_text(encoding="utf-8"))
    tests = [f.name for f in tree.body if isinstance(f, ast.FunctionDef) and f.name.startswith("test_")]
    readme = (HERE / "README.md").read_text(encoding="utf-8")
    rows = re.findall(r"^\| B(\d\d) \| `(\w+)` \| .+ \|$", readme, re.M)
    assert len(tests) == len(rows) == 26
    for i, (name, (number, documented)) in enumerate(zip(tests, rows), 1):
        assert number == f"{i:02}" and name.startswith(f"test_b{number}_") and name == documented
    print("26 test names match 26 README rows in order")


if __name__ == "__main__":
    main()
