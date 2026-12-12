import asyncio
from pathlib import Path

import pytest
from unit_support import learn

from vannus.bench import get_task, load_tasks, reference_sql
from vannus.client.runner import passes, run_task
from vannus.errors import HeldOutConsumed, PlanChanged, PlanMissing, ValidationError
from vannus.loop.measure import mark_consumed, measure

PLAN = 'tasks = ["H1", "H4"]\nruns_per_task = 2\nmin_gain = 1\nclient = "deterministic"\n'
DESIGN_BASELINE = {"P1": 300, "H1": 250, "P2": 3500, "H2": 0, "P3": 4400, "H3": 1100, "P4": 3600,
                   "H4": 1000, "P5": 8, "H5": 2, "H6": 3600, "C1": 4}


def test_load_tasks():
    tasks = load_tasks()
    assert [t.task_id for t in tasks] == ["P1", "H1", "P2", "H2", "P3", "H3", "P4", "H4", "P5", "H5", "H6", "C1"]
    assert [t.task_id for t in load_tasks("control")] == ["C1"]
    p1 = get_task("P1")
    assert p1.output_unit == "currency" and p1.expected == 3.0 and p1.domain == "sales" and p1.depends_on == ["T1"]
    v = p1.visible()
    assert not hasattr(v, "expected") and not hasattr(v, "depends_on")
    with pytest.raises(ValidationError):
        load_tasks("training")


def test_pass_rule():
    assert passes(3.0, 3.00, "currency") and passes(3.004, 3.0, "currency") and not passes(3.01, 3.0, "currency")
    assert passes(0.0, 0, "stored") and not passes(None, 0, "stored") and not passes(1800.5, 1800, "stored")


def test_baseline_is_wrong(env):
    for tid, t in env.tasks().items():
        r = run_task(env.server, "tok-analyst", t)
        assert r.value == DESIGN_BASELINE[tid], tid
        assert r.passed == (tid == "C1")


def test_reference_sql_matches_expected(env):
    for t in load_tasks():
        rows = env.store.query(reference_sql(t), t.params or None)
        assert float(next(iter(rows[0].values()))) == t.expected, t.task_id


def test_measure_plan_discipline(env):
    plan = env.tmp / "plan.toml"
    with pytest.raises(PlanMissing):
        measure(env.store, env.cfg, plan)
    plan.write_text(PLAN, encoding="utf-8")
    learn(env, "T1", "T4")
    rep = measure(env.store, env.cfg, plan)
    assert (rep.n_tasks, rep.runs, rep.baseline_passed, rep.release_passed, rep.wrong_to_right, rep.right_to_wrong) == \
        (2, 4, 0, 4, 4, 0)
    assert measure(env.store, env.cfg, plan) == rep  # same file, same answer
    mark_consumed(env.store, "H4", "informed a revision")
    with pytest.raises(HeldOutConsumed):
        measure(env.store, env.cfg, plan)
    plan.write_text(PLAN.replace("min_gain = 1", "min_gain = 2"), encoding="utf-8")
    with pytest.raises(PlanChanged):
        measure(env.store, env.cfg, plan)
    other = env.tmp / "other.toml"
    other.write_text(PLAN.replace('"H1", "H4"', '"P1"'), encoding="utf-8")
    with pytest.raises(ValidationError):
        measure(env.store, env.cfg, other)
    other.write_text("tasks = [\"H1\"]\n", encoding="utf-8")
    with pytest.raises(ValidationError):
        measure(env.store, env.cfg, other)


def test_gate_never_runs_heldout(env):
    learn(env, "T4")
    rows = env.store.query("SELECT DISTINCT task_id FROM {catalog}.loop.eval_case WHERE purpose = 'gate'")
    assert not any(r["task_id"].startswith("H") for r in rows)


def test_mcp_listing_flag(env):
    from vannus.server.mcp_app import REQUIRES_USER_INTERACTION, build_app

    tools = {t.name: t for t in asyncio.run(build_app(env.store, env.cfg).list_tools())}
    assert set(tools) == {"search_context", "get_asset", "report_gap", "submit_note"}
    assert tools["submit_note"].meta == {REQUIRES_USER_INTERACTION: True}
    assert not tools["get_asset"].meta


def test_mcp_listing_without_preview(tmp_path):
    from unit_support import make_env

    from vannus.server.mcp_app import build_app

    e = make_env(tmp_path, note_preview="none")
    tools = {t.name: t for t in asyncio.run(build_app(e.store, e.cfg).list_tools())}
    assert not tools["submit_note"].meta
    e.store.close()


def test_demo_runs_and_is_deterministic(tmp_path):
    from vannus.demo import run_demo

    out1, out2 = tmp_path / "e1.md", tmp_path / "e2.md"
    r1 = run_demo(tmp_path / "d", out1, say=lambda s: None)
    assert r1.ok, [c for c in r1.checks if not c.holds]
    assert sorted(c.behaviour for c in r1.checks) == list(range(2, 19))
    r2 = run_demo(tmp_path / "d", out2, say=lambda s: None)  # reuses its own directory
    assert r2.ok and out1.read_text(encoding="utf-8") == out2.read_text(encoding="utf-8")
    text = out1.read_text(encoding="utf-8")
    assert "| 14 | every trap can be learned | yes |" in text and "rel-0003" in text


def test_demo_refuses_foreign_directory(tmp_path):
    from vannus.demo import run_demo

    d = tmp_path / "mine"
    d.mkdir()
    (d / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(FileExistsError):
        run_demo(d, None, say=lambda s: None)
    assert (d / "keep.txt").exists()


def test_cli_exit_codes(tmp_path, capsys):
    from vannus.cli import run

    cfg = tmp_path / "v.toml"
    cfg.write_text(f'data_dir = "{(tmp_path / "data").as_posix()}"\n', encoding="utf-8")
    assert run(["--config", str(cfg), "estate", "build"]) == 0
    assert run(["--config", str(cfg), "init"]) == 0
    assert run(["--config", str(cfg), "extract"]) == 0
    assert run(["--config", str(cfg), "loop", "signals"]) == 0
    from vannus.cli import main

    with pytest.raises(SystemExit) as e:
        main(["--config", str(cfg), "measure", "--plan", str(tmp_path / "nope.toml")])
    assert e.value.code == 3
    bad = tmp_path / "bad.toml"
    bad.write_text('catalog = "1bad"\n', encoding="utf-8")
    with pytest.raises(SystemExit) as e:
        main(["--config", str(bad), "init"])
    assert e.value.code == 2
