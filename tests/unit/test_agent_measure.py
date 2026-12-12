"""B3-fix deliverables 3, 4 and 5: a real agent in ``vannus measure``
(``client = "agent"``) against operator-pinned releases, gate and measurement
traffic kept apart, and the client version in every session record.

No model is called: the CLI is replaced by a stub that plays the agent
against the real servers, started as child processes."""

from __future__ import annotations

import asyncio
import json
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx2
import pytest
from http_support import free_port, serve_in_thread, session
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from unit_support import AMOUNT, ORDERS, claim, learn, make_env, submit_trap

from vannus._util import utc_now
from vannus.agent_measure import ARMS, dry_run, run_agent_measure, tasks_moved
from vannus.bench import load_tasks
from vannus.errors import HeldOutConsumed, PlanChanged, ValidationError
from vannus.loop import facts as F
from vannus.loop.gate import run_gate
from vannus.loop.measure import mark_consumed, measure
from vannus.loop.proposer import propose
from vannus.loop.signals import collect_signals
from vannus.pilot import LaunchResult, PilotOptions, read_client_version, search_gaps_between, server_commands
from vannus.server.auth import EVAL_TEAM, LocalAuth
from vannus.server.mcp_app import build_app
from vannus.server.tools import ContextServer

REPO = Path(__file__).resolve().parents[2]
EXPECTED = {t.task_id: t.expected for t in load_tasks()}
AGENT_PLAN = 'tasks = ["H1", "H4"]\nruns_per_task = {r}\nmin_gain = 2\nclient = "agent"\n'


def opts(**kw) -> PilotOptions:
    base = dict(tasks=("H1", "H4"), model="model-x", agent_cli="stub-claude", run_id="m1",
                context_port=free_port(), bench_port=free_port(), timeout_seconds=30)
    base.update(kw)
    return PilotOptions(**base)


# -- serve --release: the operator pins the release (deliverable 3) ------------------------

def test_pinned_release_is_served_and_no_argument_changes_it(env):
    learn(env, "T4")
    genesis, stable = F.genesis_release(env.store), F.current_release(env.store)
    assert genesis != stable
    with serve_in_thread(build_app(env.store, env.cfg, release=genesis)) as url:
        pinned = asyncio.run(session(url, "tok-eval", [("get_asset", {"node_id": ORDERS})]))["results"][0]
        tried = asyncio.run(_raw_call(url, "tok-eval", "get_asset", {"node_id": ORDERS, "release": stable}))
        tried2 = asyncio.run(_raw_call(url, "tok-eval", "get_asset", {"node_id": ORDERS, "channel": "stable"}))
    with serve_in_thread(build_app(env.store, env.cfg)) as url:
        on_stable = asyncio.run(session(url, "tok-eval", [("get_asset", {"node_id": ORDERS})]))["results"][0]
    assert pinned["release_id"] == genesis and pinned["facts"] == []
    assert on_stable["release_id"] == stable and on_stable["facts"]
    for text in (tried, tried2):  # refused, or ignored: never served from stable
        assert stable not in text and "fact:" not in text
    for name in ("release", "channel"):
        with pytest.raises(ValidationError):
            env.server.call("get_asset", {"node_id": ORDERS, name: stable}, "tok-analyst")
        with pytest.raises(ValidationError):
            env.server.view(f"release:{genesis}").call("get_asset", {"node_id": ORDERS, name: stable}, "tok-eval")
    with pytest.raises(ValidationError):
        build_app(env.store, env.cfg, release="rel-does-not-exist")


async def _raw_call(url: str, token: str, tool: str, args: dict) -> str:
    async with httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as http:
        async with Client(streamable_http_client(url, http_client=http)) as client:
            try:
                r = await client.call_tool(tool, args)
            except Exception as exc:  # noqa: BLE001 - a refusal is an acceptable outcome
                return f"refused: {exc}"
            return " ".join(getattr(c, "text", "") for c in r.content)


def test_serve_has_the_operator_option_and_runner_uses_it(tmp_path):
    from vannus.cli import _parser
    from vannus.config import load_config

    args = _parser().parse_args(["serve", "--release", "rel-x"])
    assert args.release == "rel-x"
    cfg = load_config(None, data_dir=tmp_path / "d")
    cmd = server_commands(cfg, opts(), tmp_path / "a.jsonl", release="rel-x")["context"]
    assert cmd[-2:] == ["--release", "rel-x"]
    assert "--release" not in server_commands(cfg, opts(), tmp_path / "a.jsonl")["context"]


# -- dry run (deliverable 3) ------------------------------------------------------------------

def test_dry_run_without_store_lists_every_session(tmp_path, capsys):
    from vannus.cli import run

    plan = tmp_path / "plan.toml"
    plan.write_text(AGENT_PLAN.format(r=2), encoding="utf-8")
    data = tmp_path / "never"
    code = run(["--data-dir", str(data), "measure", "--plan", str(plan), "--model", "model-x", "--dry-run",
                "--agent-cli", "C:/tools/claude.exe"])
    out = capsys.readouterr().out
    assert code == 0 and not data.exists()
    rows = re.findall(r"^\s+(\d+)\s+(\d+)\s+(baseline|release)\s+(H\d)\s+(.+)$", out, re.M)
    assert len(rows) == 8
    assert [(r[1], r[2], r[3]) for r in rows] == [
        (str(rep), arm, t) for rep in (1, 2) for arm in ARMS for t in ("H1", "H4")]
    assert "Total: 8 sessions = 2 tasks x 2 arms x 2 runs per task" in out
    assert "<genesis release id" in out and "DRY RUN" in out
    assert out.count("--release") >= 4  # one context server per block


def test_dry_run_with_store_reads_releases_and_writes_nothing(env):
    learn(env, "T1")
    genesis, stable = F.genesis_release(env.store), F.current_release(env.store)
    refs = env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest_restricted.work")
    plan = env.tmp / "plan.toml"
    plan.write_text(AGENT_PLAN.format(r=1), encoding="utf-8")
    env.store.close()
    cfg = env.cfg
    text = dry_run(cfg, plan, opts())
    for arm, rel in (("baseline", genesis), ("release", stable)):
        assert len(re.findall(rf"\s{arm}\s+H\d\s+{rel}$", text, re.M)) == 2
    assert "Total: 4 sessions" in text and "<work_ref, issued when the run starts>" in text
    assert not (cfg.data_path / "measure").exists()
    from vannus.store import open_store

    store = open_store(cfg)
    try:
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.loop.measure_plan") == 0
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.harvest_restricted.work") == refs
    finally:
        store.close()


def test_full_plan_waits_for_the_owner_then_dry_runs(tmp_path, capsys):
    from vannus.cli import run

    draft = (REPO / "bench" / "plan.full.toml").read_text(encoding="utf-8")
    assert re.search(r"^# runs_per_task", draft, re.M) and not re.search(r"^runs_per_task", draft, re.M)
    with pytest.raises(ValidationError, match="runs_per_task"):
        run(["--data-dir", str(tmp_path / "d"), "measure", "--plan", str(REPO / "bench" / "plan.full.toml"),
             "--model", "m", "--dry-run"])
    filled = tmp_path / "plan.full.toml"
    filled.write_text(draft.replace("# runs_per_task = <owner sets this>", "runs_per_task = 1"), encoding="utf-8")
    code = run(["--data-dir", str(tmp_path / "d"), "measure", "--plan", str(filled), "--model", "m",
                "--dry-run", "--agent-cli", "claude"])
    out = capsys.readouterr().out
    assert code == 0 and "Total: 12 sessions = 6 tasks x 2 arms x 1 runs per task" in out
    for t in ("H1", "H2", "H3", "H4", "H5", "H6"):
        assert len(re.findall(rf"\s(baseline|release)\s+{t}\s", out)) == 2


def test_deterministic_measure_refuses_an_agent_plan(env):
    plan = env.tmp / "plan.toml"
    plan.write_text(AGENT_PLAN.format(r=1), encoding="utf-8")
    with pytest.raises(ValidationError, match="agent"):
        measure(env.store, env.cfg, plan)


def test_tasks_moved_uses_the_majority_of_runs():
    def rec(t, rep, arm, ok):
        return {"task_id": t, "repeat": rep, "arm": arm, "passed": ok}

    plan = {"tasks": ["H1", "H2", "H3"], "runs_per_task": 3}
    records = ([rec("H1", i, "baseline", False) for i in (1, 2, 3)] + [rec("H1", i, "release", i != 3) for i in (1, 2, 3)]
               + [rec("H2", i, "baseline", i == 1) for i in (1, 2, 3)] + [rec("H2", i, "release", i == 1) for i in (1, 2, 3)]
               + [rec("H3", i, "baseline", True) for i in (1, 2, 3)] + [rec("H3", i, "release", True) for i in (1, 2, 3)])
    assert tasks_moved(records, plan) == ["H1"]


# -- end to end with a stub agent (deliverables 3, 4, 5) ---------------------------------------

class MeasureStub:
    """Plays a session: looks the orders table up through the context server
    it was given, leaves a gap and a note, and answers right only if an
    approved fact was served."""

    def __init__(self):
        self.calls: list[list[str]] = []
        self.version_calls = 0
        self.seen: dict[str, str] = {}

    def __call__(self, argv, cwd, env, timeout):
        if argv[1:] == ["--version"]:
            self.version_calls += 1
            return LaunchResult(0, "9.9.9 (Claude Code stub)\n", "")
        self.calls.append(argv)
        assert Path(cwd).is_dir() and not any(Path(cwd).iterdir())
        prompt = argv[2]
        task_id = re.search(r'task_id "(\w+)"', prompt).group(1)
        ref = re.search(r"Work reference for this request: (\S+)", prompt).group(1)
        servers = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text(encoding="utf-8"))["mcpServers"]
        token = env["VANNUS_TOKEN"]
        out = asyncio.run(session(servers["vannus"]["url"], token, [
            ("get_asset", {"node_id": ORDERS}),
            ("search_context", {"query": "zzz unknown words"}),
            ("report_gap", {"subject": ORDERS, "missing": "held-out question", "work_ref": ref}),
            ("submit_note", {"note_version": 1, "purpose": "analysis", "work_ref": ref,
                             "claims": [claim([AMOUNT], "unit", "pack_12")],
                             "gaps": [{"subject": ORDERS, "missing": "held-out gap"}]}),
        ]))
        asset = out["results"][0]
        self.seen[ref] = asset["release_id"]
        value = EXPECTED[task_id] if asset["facts"] else EXPECTED[task_id] + 1
        asyncio.run(session(servers["vannus_bench"]["url"], token,
                            [("submit_answer", {"task_id": task_id, "value": value, "work_ref": ref})]))
        body = {"type": "result", "subtype": "success", "is_error": False, "session_id": f"s-{ref}",
                "num_turns": 4, "duration_ms": 10, "duration_api_ms": 8, "total_cost_usd": 0.01,
                "result": "done", "permission_denials": [],
                "usage": {"input_tokens": 100, "output_tokens": 10, "cache_creation_input_tokens": 0,
                          "cache_read_input_tokens": 0}}
        return LaunchResult(0, json.dumps(body), "")


def test_agent_measure_end_to_end_with_stub(tmp_path):
    env = make_env(tmp_path, note_preview="none", usage_source="client_output")
    learn(env, "T1", "T4")
    genesis, stable = F.genesis_release(env.store), F.current_release(env.store)
    open_before = collect_signals(env.store, env.cfg)
    env.store.close()
    plan = tmp_path / "plan.toml"
    plan.write_text(AGENT_PLAN.format(r=1), encoding="utf-8")
    stub = MeasureStub()
    o = opts()
    summary = run_agent_measure(env.cfg, plan, o, launcher=stub)

    # four sessions, two arms, each against the release the operator pinned
    assert len(stub.calls) == 4 and stub.version_calls == 1
    run_dir = env.cfg.data_path / "measure" / "m1"
    recs = [json.loads(x) for x in (run_dir / "sessions.jsonl").read_text(encoding="utf-8").splitlines()]
    assert [(r["repeat"], r["arm"], r["task_id"]) for r in recs] == [
        (1, "baseline", "H1"), (1, "baseline", "H4"), (1, "release", "H1"), (1, "release", "H4")]
    for r in recs:
        want = genesis if r["arm"] == "baseline" else stable
        assert r["release_id"] == want and stub.seen[r["work_ref"]] == want
        assert r["client_version"] == "9.9.9 (Claude Code stub)" and r["failures"] == []
        assert r["passed"] == (r["arm"] == "release")
    assert summary["report"] == {"n_tasks": 2, "runs": 2, "baseline_passed": 0, "release_passed": 2,
                                 "wrong_to_right": 2, "right_to_wrong": 0}
    assert summary["tasks_moved_fail_to_pass"] == ["H1", "H4"] and summary["min_gain_met"]
    assert summary["client_version"] == "9.9.9 (Claude Code stub)"
    assert summary["releases"] == {"baseline": genesis, "release": stable}
    for block, rel in (("r1-baseline", genesis), ("r1-release", stable)):
        log = (run_dir / block / "context-server.log").read_text(encoding="utf-8")
        assert f"serving release {rel}" in log
    assert "tok-" not in (run_dir / "mcp.json").read_text(encoding="utf-8")

    from vannus.store import open_store

    store = open_store(env.cfg)
    try:
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.loop.eval_case WHERE eval_run_id = 'm1' "
                            "AND purpose = 'measure'") == 4
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.loop.effect WHERE metric = "
                            "'heldout_pass_rate_agent'") == 1
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.loop.measure_plan") == 1
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.harvest_restricted.usage_request") == 4
        # every call and note of the measurement is recorded under the evaluation team ...
        start = utc_now(min(datetime.fromisoformat(r["started_at"]) for r in recs))
        teams = {r["team"] for r in store.query(
            "SELECT DISTINCT team FROM {catalog}.harvest.note WHERE received_at >= ?", [start])}
        assert teams == {EVAL_TEAM}
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.note WHERE received_at >= ?", [start]) == 4
        call_teams = {r["team"] for r in store.query(
            "SELECT DISTINCT team FROM {catalog}.harvest.context_call WHERE called_at >= ?", [start])}
        assert call_teams == {EVAL_TEAM}
        # ... so the loop gets no signal from held-out work
        assert collect_signals(store, env.cfg) == open_before == []
        assert search_gaps_between(store, start, datetime.now(timezone.utc)) == 0
    finally:
        store.close()

    # held-out discipline, before any session starts
    plan.write_text(AGENT_PLAN.format(r=1).replace("min_gain = 2", "min_gain = 1"), encoding="utf-8")
    with pytest.raises(PlanChanged):
        run_agent_measure(env.cfg, plan, opts(run_id="m2"), launcher=stub)
    plan.write_text(AGENT_PLAN.format(r=1), encoding="utf-8")
    store = open_store(env.cfg)
    mark_consumed(store, "H4", "informed a revision")
    store.close()
    with pytest.raises(HeldOutConsumed):
        run_agent_measure(env.cfg, plan, opts(run_id="m3"), launcher=stub)
    assert len(stub.calls) == 4
    with pytest.raises(FileExistsError):
        run_agent_measure(env.cfg, plan, opts(run_id="m1"), launcher=stub)


# -- gate and measurement traffic kept apart (deliverable 4) ------------------------------------

def test_gate_calls_carry_the_evaluation_team(env):
    env.server.call("get_asset", {"node_id": ORDERS}, "tok-analyst")
    submit_trap(env, "T4")
    collect_signals(env.store, env.cfg)
    [pid] = propose(env.store, env.cfg)
    run_gate(env.store, env.cfg, pid)
    teams = {r["team"]: r["n"] for r in env.store.query(
        "SELECT team, COUNT(*) AS n FROM {catalog}.harvest.context_call GROUP BY team")}
    assert set(teams) == {"analyst", EVAL_TEAM} and teams[EVAL_TEAM] > teams["analyst"]
    auth = LocalAuth(env.cfg)
    assert auth.team(auth.resolve("tok-eval")) == EVAL_TEAM
    assert auth.schemas(auth.resolve("tok-eval")) == auth.schemas(auth.resolve("tok-analyst"))


def test_signals_ignore_evaluation_traffic(env):
    def leave_gaps(token):
        env.server.call("search_context", {"query": "qqq nothing like this"}, token)
        env.server.call("report_gap", {"subject": ORDERS, "missing": f"gap from {token}"}, token)
        env.server.call("submit_note", {"note_version": 1, "purpose": "analysis", "work_ref": env.ref(),
                                        "claims": [claim([AMOUNT], "unit", "pack_12")],
                                        "gaps": [{"subject": ORDERS, "missing": f"note gap from {token}"}]}, token)

    leave_gaps("tok-eval")
    assert collect_signals(env.store, env.cfg) == []
    leave_gaps("tok-analyst")
    kinds = sorted(s.kind for s in collect_signals(env.store, env.cfg))
    assert kinds == ["gap", "gap", "gap", "note_claim"]


def test_search_gaps_have_an_end_bound_and_skip_evaluation(env):
    t0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
    auth = LocalAuth(env.cfg)
    for minutes, token in ((0, "tok-analyst"), (10, "tok-analyst"), (10, "tok-eval"), (20, "tok-analyst")):
        s = ContextServer(env.store, env.cfg, auth, clock=lambda m=minutes: t0 + timedelta(minutes=m))
        assert s.call("search_context", {"query": "qqq nothing"}, token)["gap_logged"]
    assert search_gaps_between(env.store, t0 + timedelta(minutes=5), t0 + timedelta(minutes=15)) == 1
    assert search_gaps_between(env.store, t0, t0 + timedelta(minutes=20)) == 3


# -- client version (deliverable 5) -------------------------------------------------------------

def test_client_version_is_read_once_and_safely(tmp_path):
    seen = []

    def launch(out, code=0, timed_out=False):
        def f(argv, cwd, env, timeout):
            seen.append(argv)
            return LaunchResult(code, out, "", timed_out=timed_out)
        return f

    assert read_client_version(launch("2.1.346 (Claude Code)\n"), "claude", tmp_path / "v", {}) == \
        "2.1.346 (Claude Code)"
    assert seen[-1] == ["claude", "--version"]
    assert read_client_version(launch("", 0), "claude", tmp_path / "v", {}) is None
    assert read_client_version(launch("x", 1), "claude", tmp_path / "v", {}) is None
    assert read_client_version(launch("x", None, True), "claude", tmp_path / "v", {}) is None
