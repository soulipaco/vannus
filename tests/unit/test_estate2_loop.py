"""Phase 1c, C1-build Part B: estate2 through the selector, the planner's
four new rewrites, and the loop on estate2 with the emulated planner.

The planner learns estate2's rules only from published facts. Here those
facts come from ``traps.yml`` (the test's ground truth), entered as a
person's gap answers, exactly as in phase 1c's run. No model is called.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
import yaml
from unit_support import make_env

from vannus.bench import load_tasks
from vannus.client.runner import run_task
from vannus.loop import facts as F
from vannus.loop import review
from vannus.loop.gaps import answer_gap, gap_queue
from vannus.loop.gate import run_gate
from vannus.loop.order import queue
from vannus.loop.proposer import propose
from vannus.loop.release import publish
from vannus.loop.signals import collect_signals

REPO = Path(__file__).resolve().parents[2]
ESTATE2 = REPO / "src" / "vannus" / "estate2"
TRAPS = yaml.safe_load((ESTATE2 / "traps.yml").read_text(encoding="utf-8"))["traps"]
NEW_PREDICATES = ("fiscal_year_start", "excluded_values", "value_alias", "net_of")


def references() -> dict[str, tuple[float, dict[str, float]]]:
    """PLANNER.md: task id -> (value without facts, {trap id: value with it})."""
    out = {}
    text = (ESTATE2 / "PLANNER.md").read_text(encoding="utf-8")
    for section in text.split("\n### ")[1:]:
        title, body = section.split("\n", 1)
        tid = title.split(" / ")[0]
        base = float(re.search(r"Baseline gives \*\*([0-9.]+)\*\*", body).group(1))
        out[tid] = (base, {t: float(v) for t, v in re.findall(r"Applying (T\d+) gives \*\*([0-9.]+)\*\*", body)})
    return out


REFS = references()


def fact_of(trap: dict, estate: str = "estate") -> dict:
    sub = lambda s: s.replace("{estate}", estate)  # noqa: E731
    return {"about": [sub(a) for a in trap["about"]], "predicate": trap["predicate"], "value": sub(trap["value"]),
            "qualifiers": dict(trap.get("qualifiers") or {}), "domain": trap["domain"]}


@pytest.fixture
def env2(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    e = make_env(tmp_path, estate_set="estate2")
    yield e
    e.store.close()


def values(env, channel="stable"):
    return {t.task_id: run_task(env.server, "tok-eval", t, channel=channel) for t in load_tasks(cfg=env.cfg)}


def answer_trap(env, trap: dict) -> str:
    """An agent raises a gap on the trap's subject; a person answers it with the fact."""
    subject = fact_of(trap)["about"][0]
    env.server.call("report_gap", {"subject": subject, "missing": f"How should {subject} be read?",
                                   "work_ref": env.ref()}, "tok-analyst")
    [group] = [g for g in gap_queue(env.store) if g["subject"] == subject]
    out = answer_gap(env.store, env.cfg, group["gap_ids"], "domain_owner", fact=fact_of(trap))
    return out["signal_id"]


def test_estate2_through_the_selector(env2):
    assert env2.cfg.estate_package == env2.cfg.tasks_package == "vannus.estate2"
    tables = {r["node_id"] for r in env2.store.query(
        "SELECT node_id FROM {catalog}.ontology.node WHERE kind = 'Table' AND valid_to IS NULL")}
    assert "table:estate.sales.dispatch_schedule" in tables and "table:estate.sales.orders" not in tables
    tasks = load_tasks(cfg=env2.cfg)
    assert {t.split for t in tasks} == {"practice", "heldout", "control"} and len(tasks) == 19
    from vannus.bench.server import BenchServer

    bench = BenchServer(env2.cfg, answers_path=env2.tmp / "answers.jsonl")
    try:
        r = bench.call("run_sql", {"sql": "SELECT SUM(parcels) FROM estate.sales.shipments"}, "tok-analyst")
        assert r["status"] == "ok" and r["rows"] == [[203]], r
        denied = bench.call("run_sql", {"sql": "SELECT COUNT(*) FROM estate.finance.bands"}, "tok-analyst")
        assert denied["status"] != "ok"  # finance is not granted to analysts in estate2 either
        assert bench.call("submit_answer", {"task_id": "H10", "value": 27}, "tok-analyst")["status"] == "recorded"
        assert bench.call("submit_answer", {"task_id": "H11", "value": 1}, "tok-analyst")["status"] == "invalid"
    finally:
        bench.close()


def test_planner_reproduces_every_baseline(env2):
    for tid, r in values(env2).items():
        assert r.value == REFS[tid][0], (tid, r.sql)
        assert r.passed == tid.startswith("C"), tid


def test_each_trap_fact_moves_its_practice_tasks_in_the_replay(env2):
    """Every trap fact, answered by a person, passes the gate by moving a
    practice task fail->pass; each new predicate is among them."""
    moved_by: dict[str, set[str]] = {}
    for trap in TRAPS:
        answer_trap(env2, trap)
    collect_signals(env2.store, env2.cfg)
    pids = propose(env2.store, env2.cfg)
    assert len(pids) == len(TRAPS)
    for pid in pids:
        g = run_gate(env2.store, env2.cfg, pid)
        assert g.passed, (pid, g.reasons)
        fact = review.show(env2.store, pid)["bundle"]["facts"][0]
        cases = env2.store.query(
            "SELECT task_id, arm, value, passed FROM {catalog}.loop.eval_case WHERE eval_run_id = ?", [g.eval_run_id])
        by = {(c["task_id"], c["arm"]): c for c in cases}
        trap = next(t for t in TRAPS if fact_of(t)["about"] == fact["about"] and t["predicate"] == fact["predicate"])
        moved = {tid for (tid, arm) in by if arm == "candidate" and by[(tid, arm)]["passed"]
                 and not by[(tid, "baseline")]["passed"]}
        moved_by[trap["predicate"]] = moved
        # the candidate arm gives PLANNER.md's value with this fact, for each practice task it changes
        for tid, (base, changed) in REFS.items():
            if (tid, "candidate") in by:
                want = changed.get(trap["id"], base)
                assert by[(tid, "candidate")]["value"] == want, (trap["id"], tid)
    for p in NEW_PREDICATES:
        assert moved_by[p] and all(t.startswith("P") for t in moved_by[p]), p


def test_all_six_answers_published_in_order_pass_every_task(env2):
    for trap in TRAPS:
        answer_trap(env2, trap)
    collect_signals(env2.store, env2.cfg)
    propose(env2.store, env2.cfg)
    while True:
        open_ = [p for p in queue(env2.store, env2.cfg)["proposals"] if p["state"] != "subsumed"]
        if not open_:
            break
        pid = open_[0]["proposal_id"]
        if review.show(env2.store, pid)["bundle"]["base_release_id"] != F.current_release(env2.store):
            review.rebase(env2.store, pid)
        assert run_gate(env2.store, env2.cfg, pid).passed
        review.approve(env2.store, pid, review.show(env2.store, pid)["digest"], "domain_owner")
        publish(env2.store, env2.cfg, pid)
    assert len(F.release_items(env2.store, F.current_release(env2.store))) == len(TRAPS)
    for tid, r in values(env2).items():
        base, changed = REFS[tid]
        want = next(iter(changed.values())) if changed else base
        assert r.value == want and r.passed, (tid, r.sql)


def test_planner_holds_no_estate2_rule():
    """No business rule of estate2 appears in code: every value the planner
    uses comes from a served fact (task file, Part B item 2)."""
    code = "\n".join((REPO / "src" / "vannus" / p).read_text(encoding="utf-8")
                     for p in ("client/planner.py", "client/runner.py"))
    for trap in [t for t in TRAPS if t["predicate"] in NEW_PREDICATES]:  # unit/superseded_by: phase-1 vocabulary
        values_ = [trap["value"], *(trap.get("qualifiers") or {}).values()]
        if trap["predicate"] == "excluded_values":
            values_ += json.loads(trap["value"])
        for v in values_:
            bare = str(v).split(".")[-1] if str(v).startswith("table:") else str(v)
            assert bare not in code, (trap["id"], bare)
    for word in ("deposits", "dispatch", "enrolments", "shipments", "settlements", "desk_code", "reserve"):
        assert word not in code, word


# -- Part B item 4: the plans for C2 and C3 ------------------------------------------------------------------

@pytest.mark.parametrize("plan,arms,total", [
    ("plan.headroom.toml", ["baseline"], "Total: 10 sessions = 10 tasks x 1 arms x 1 runs per task"),
    ("plan.1c.toml", ["baseline", "claims", "answers"], "Total: 90 sessions = 10 tasks x 3 arms x 3 runs per task"),
])
def test_phase_1c_plans_dry_run_on_estate2(tmp_path, capsys, plan, arms, total):
    from vannus.cli import run

    data = tmp_path / "never"
    code = run(["--data-dir", str(data), "--estate-set", "estate2", "measure", "--plan", str(REPO / "bench" / plan),
                "--model", "m", "--dry-run", "--agent-cli", "claude"])
    out = capsys.readouterr().out
    assert code == 0 and not data.exists() and total in out
    rows = re.findall(r"^\s+\d+\s+\d+\s+(\w+)\s+(H\d+)\s", out, re.M)
    heldout = [f"H{i}" for i in range(1, 11)]
    assert {t for _a, t in rows} == set(heldout) and len(rows) == int(total.split()[1])
    assert list(dict.fromkeys(a for a, _t in rows)) == arms
    assert out.count("--estate-set estate2") >= 2  # both servers of every block serve estate2


def test_plans_refuse_estate1(tmp_path):
    from vannus.cli import main

    with pytest.raises(SystemExit) as exc:
        main(["--data-dir", str(tmp_path / "x"), "measure", "--plan", str(REPO / "bench" / "plan.headroom.toml"),
              "--model", "m", "--dry-run", "--agent-cli", "claude"])
    assert exc.value.code == 2  # H7-H10 are not held-out tasks of estate1
