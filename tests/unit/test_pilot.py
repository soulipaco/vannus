"""Deliverables 3, 4 and 6 of B2-prepare: plain-language questions, the plugin,
and the pilot runner. No model is called: the CLI is replaced by a stub that
plays the agent against the real servers, started as child processes."""

from __future__ import annotations

import asyncio
import json
import re
from pathlib import Path

import pytest
from http_support import free_port, session
from unit_support import AMOUNT, claim

from vannus.bench import load_tasks
from vannus.config import load_config
from vannus.errors import ConfigError, ValidationError
from vannus.pilot import (
    ALLOWED_TOOLS,
    LaunchResult,
    PilotOptions,
    build_command,
    build_prompt,
    default_plugin_dir,
    format_dry_run,
    mcp_config,
    plan_pilot,
    read_skill,
    run_pilot,
    select_tasks,
)

PLUGIN = default_plugin_dir()
# Words that would name a trap or hint at its fix (DESIGN §7.8).
TRAP_WORDS = ("cent", "delet", "duplicat", "distinct", "v1", "supersed", "replac", "deprecat", "customer_key",
              "exists", "soft", "unique", "fan", "double", "twice", "once per", "t1", "t2", "t3", "t4", "t5")
ISOLATION_FLAGS = ("--strict-mcp-config", "--restricted", "--disable-slash-commands", "--no-session-persistence")


# -- questions (deliverable 3) ------------------------------------------------------------

def test_every_task_has_a_question_that_names_no_trap():
    for t in load_tasks():
        q = t.question.lower()
        assert 10 < len(q) <= 200 and q.count("?") >= 1, t.task_id
        assert len(re.findall(r"[.?!](\s|$)", t.question)) <= 2, t.task_id
        for w in TRAP_WORDS:
            assert not re.search(rf"\b{re.escape(w)}", q), (t.task_id, w)
        for v in map(str, t.params.values()):
            assert v.lower() in q, (t.task_id, v)


def test_prompt_carries_visible_fields_only():
    for t in load_tasks():
        p = build_prompt(t, "wr-test")
        assert t.question in p and "wr-test" in p and f'task_id "{t.task_id}"' in p
        assert "expected" not in p and "depends_on" not in p
        assert not re.search(r"\bT[1-5]\b", p)
        for src in t.sources:
            assert src in p


# -- plugin (deliverable 4) ---------------------------------------------------------------

def test_plugin_mcp_json_points_at_both_servers_without_a_token():
    text = (PLUGIN / ".mcp.json").read_text(encoding="utf-8")
    servers = json.loads(text)["mcpServers"]
    assert set(servers) == {"vannus", "vannus_bench"}
    for s in servers.values():
        assert s["type"] == "http" and "127.0.0.1" in s["url"]
        assert s["headers"] == {"Authorization": "Bearer ${VANNUS_TOKEN}"}
    assert "tok-" not in text
    manifest = json.loads((PLUGIN / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert manifest["name"] == "vannus"


def test_skill_is_written_for_any_analyst():
    raw = (PLUGIN / "skills" / "vannus" / "SKILL.md").read_text(encoding="utf-8")
    front = raw.split("---")[1]
    assert re.search(r"^name: vannus$", front, re.M) and re.search(r"^description: .+", front, re.M)
    body = read_skill(PLUGIN).lower()
    for tool in ("search_context", "get_asset", "submit_note", "report_gap"):
        assert tool in body
    # The shape table names every predicate; the agent sees the same names in
    # the tool's schema, so they are no hint. Everything else stays trap-free.
    from vannus.ontology.graph import PREDICATES

    for p in PREDICATES:
        assert f"| `{p}` |" in body, p
    body = re.sub(r"\b(" + "|".join(PREDICATES) + r")\b", " ", body)
    for w in TRAP_WORDS + ("orders", "order_lines", "customers", "amount", "color", "region"):
        assert not re.search(rf"\b{re.escape(w)}", body), w


# -- runner pieces (deliverable 6) --------------------------------------------------------

def test_select_tasks_refuses_what_the_pilot_must_not_run():
    assert [t.task_id for t in select_tasks(["P1", "P4"])] == ["P1", "P4"]
    for bad in (["H1"], ["C1"], ["P1", "P1"], ["P9"], [], ["P1", "P2", "P3", "P4", "P5", "H1"]):
        with pytest.raises(ValidationError):
            select_tasks(bad)


def test_command_isolates_the_session():
    argv = build_command("claude.exe", "model-x", Path("m.json"), "the prompt", "skill text", 20, 1.5)
    assert argv[:3] == ["claude.exe", "-p", "the prompt"]
    for flag in ISOLATION_FLAGS:
        assert flag in argv
    pairs = {argv[i]: argv[i + 1] for i in range(3, len(argv) - 1) if argv[i].startswith("--")}
    assert pairs["--tools"] == ""
    assert pairs["--permission-mode"] == "dontAsk"
    assert pairs["--output-format"] == "json"
    assert pairs["--model"] == "model-x" and pairs["--mcp-config"] == "m.json"
    assert pairs["--append-system-prompt"] == "skill text"
    assert pairs["--max-turns"] == "20" and pairs["--max-budget-usd"] == "1.5"
    assert pairs["--allowedTools"].split(",") == list(ALLOWED_TOOLS)
    assert len(ALLOWED_TOOLS) == 6 and all(t.startswith(("mcp__vannus__", "mcp__vannus_bench__"))
                                           for t in ALLOWED_TOOLS)
    assert "tok-" not in json.dumps(mcp_config(1, 2))
    literal = mcp_config(1, 2, literal_token="tok-analyst")["mcpServers"]["vannus"]["headers"]
    assert literal == {"Authorization": "Bearer tok-analyst"}


def test_dry_run_prints_everything_and_changes_nothing(tmp_path, capsys):
    from vannus.cli import run

    data = tmp_path / "never"
    code = run(["--data-dir", str(data), "pilot", "--tasks", "P1,P4", "--model", "model-x", "--dry-run",
                "--agent-cli", "C:/tools/claude.exe", "--run-id", "r1"])
    out = capsys.readouterr().out
    assert code == 0
    assert not data.exists()
    assert "DRY RUN" in out and "bench-serve" in out and " serve --port 8765 --note-preview none" in out
    for flag in ISOLATION_FLAGS + ("--tools", "--allowedTools", "--permission-mode", "dontAsk"):
        assert flag in out
    for t in select_tasks(["P1", "P4"]):
        assert f"## Session {t.task_id}" in out and t.question in out
    assert "CLAUDE_CODE_DISABLE_CLAUDE_MDS=1" in out and "CLAUDE_CODE_DISABLE_AUTO_MEMORY=1" in out


def test_run_needs_pilot_settings(tmp_path):
    cfg = load_config(None, data_dir=tmp_path / "d")
    with pytest.raises(ConfigError):
        run_pilot(cfg, PilotOptions(tasks=("P1",), model="m", agent_cli="x"))
    cfg = load_config(None, data_dir=tmp_path / "d", note_preview="none", usage_source="client_output")
    with pytest.raises(ConfigError):
        run_pilot(cfg, PilotOptions(tasks=("P1",), model="m"))


# -- end to end with a stub agent ---------------------------------------------------------

def _result_json(session_id: str, inp: int, out: int, turns: int) -> str:
    return json.dumps({
        "type": "result", "subtype": "success", "is_error": False, "session_id": session_id,
        "num_turns": turns, "duration_ms": 1000, "duration_api_ms": 800, "total_cost_usd": 0.01,
        "result": "stub answer text", "permission_denials": [],
        "usage": {"input_tokens": inp, "output_tokens": out, "cache_creation_input_tokens": 0,
                  "cache_read_input_tokens": 0},
    })


class StubAgent:
    """Plays a headless session: reads the argv the runner built and calls the
    two servers over HTTP with the token from the session's environment."""

    def __init__(self):
        self.calls: list[list[str]] = []

    def __call__(self, argv, cwd, env, timeout):
        if argv[1:] == ["--version"]:
            self.version_calls = getattr(self, "version_calls", 0) + 1
            return LaunchResult(0, "9.9.9 (Claude Code stub)\n", "")
        self.calls.append(argv)
        assert Path(cwd).is_dir() and not any(Path(cwd).iterdir())
        assert env["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
        prompt = argv[2]
        task_id = re.search(r'task_id "(\w+)"', prompt).group(1)
        ref = re.search(r"Work reference for this request: (\S+)", prompt).group(1)
        servers = json.loads(Path(argv[argv.index("--mcp-config") + 1]).read_text(encoding="utf-8"))["mcpServers"]
        token = env["VANNUS_TOKEN"]
        ctx, bench = servers["vannus"]["url"], servers["vannus_bench"]["url"]
        if task_id == "P5":
            return LaunchResult(None, "", "stopped", timed_out=True)
        if task_id == "P1":
            asyncio.run(session(ctx, token, [
                ("get_asset", {"node_id": "metric:order_value"}),
                ("submit_note", {"note_version": 1, "purpose": "analysis", "work_ref": ref,
                                 "claims": [claim([AMOUNT], "unit", "cents", statement="stored in cents")]}),
                ("report_gap", {"subject": "metric:order_value", "missing": "the unit of the result",
                                "work_ref": ref}),
            ]))
            out = asyncio.run(session(bench, token, [
                ("run_sql", {"sql": "SELECT ROUND(SUM(amount) / 100.0, 2) FROM sales.orders o WHERE EXISTS "
                                    "(SELECT 1 FROM sales.order_lines l WHERE l.order_id = o.order_id "
                                    "AND l.color = 'red')"}),
            ]))
            value = out["results"][0]["rows"][0][0]
            asyncio.run(session(bench, token, [("submit_answer", {"task_id": "P1", "value": value,
                                                                   "work_ref": ref})]))
            return LaunchResult(0, _result_json("s-p1", 100, 40, 5), "")
        asyncio.run(session(bench, token, [("submit_answer", {"task_id": task_id, "value": 3600})]))
        return LaunchResult(0, _result_json("s-" + task_id.lower(), 300, 60, 3), "")


def test_pilot_end_to_end_with_stub_agent(tmp_path):
    cfg = load_config(None, data_dir=tmp_path / "d", note_preview="none", usage_source="client_output")
    stub = StubAgent()
    opts = PilotOptions(tasks=("P1", "P4", "P5"), model="model-x", agent_cli="stub-claude", run_id="run1",
                        context_port=free_port(), bench_port=free_port(), timeout_seconds=30)
    summary = run_pilot(cfg, opts, launcher=stub)

    assert len(stub.calls) == 3 and all(c[0] == "stub-claude" for c in stub.calls)
    assert stub.version_calls == 1 and summary["client_version"] == "9.9.9 (Claude Code stub)"
    run_dir = cfg.data_path / "pilot" / "run1"
    recs = {r["task_id"]: r for r in map(json.loads, (run_dir / "sessions.jsonl").read_text().splitlines())}
    p1, p4, p5 = recs["P1"], recs["P4"], recs["P5"]

    assert {r["client_version"] for r in recs.values()} == {"9.9.9 (Claude Code stub)"}
    assert p1["answer"] == 3.0 and p1["passed"] and p1["answer_linked_by"] == "work_ref"
    assert (p1["notes"], p1["note_claims"], p1["reported_gaps"]) == (1, 1, 1)
    assert p1["usage"]["input_tokens"] == 100 and p1["usage"]["num_turns"] == 5 and p1["failures"] == []
    assert p4["answer"] == 3600 and not p4["passed"] and p4["answer_linked_by"] == "task_and_session_window"
    assert p5["timed_out"] and p5["usage"] is None and p5["answer"] is None
    assert any("timed out" in f for f in p5["failures"]) and "no answer recorded" in p5["failures"]

    assert summary["sessions"] == 3 and summary["sessions_with_usage"] == 2 and summary["passed"] == 1
    assert summary["totals"]["input_tokens"] == 400 and summary["totals"]["output_tokens"] == 100
    assert summary["mean_per_session"]["input_tokens"] == 200.0
    assert summary["usage_ingest"]["accepted"] == 2
    assert (run_dir / "context-server.log").is_file() and (run_dir / "bench-server.log").is_file()
    assert "tok-" not in (run_dir / "mcp.json").read_text(encoding="utf-8")

    from vannus.store import open_store

    store = open_store(cfg)
    try:
        rows = store.query("SELECT request_id, work_ref, coding_agent FROM {catalog}.harvest_restricted.usage_request "
                           "ORDER BY request_id")
        assert [r["request_id"] for r in rows] == ["s-p1", "s-p4"]
        assert {r["work_ref"] for r in rows} == {p1["work_ref"], p4["work_ref"]}
        assert not store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.note WHERE claims_json LIKE "
                                "'%stub answer text%'")
    finally:
        store.close()
    store = open_store(cfg)
    refs_before = store.scalar("SELECT COUNT(*) FROM {catalog}.harvest_restricted.work")
    store.close()
    with pytest.raises(FileExistsError):
        run_pilot(cfg, opts, launcher=stub)  # a run directory is never overwritten
    store = open_store(cfg)
    assert store.scalar("SELECT COUNT(*) FROM {catalog}.harvest_restricted.work") == refs_before
    store.close()


def test_dry_run_plan_has_no_work_ref(tmp_path):
    cfg = load_config(None, data_dir=tmp_path / "d", note_preview="none", usage_source="client_output")
    plan = plan_pilot(cfg, PilotOptions(tasks=("P2",), model="m", agent_cli="c"))
    text = format_dry_run(plan)
    assert "<work_ref, issued when the run starts>" in text and "wr-" not in text
    assert not (tmp_path / "d").exists()
