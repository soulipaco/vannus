"""The phase-1b pilot runner (DESIGN §7.10 step 2, decision #15).

``vannus pilot --tasks P1,P4 --model <id> [--dry-run]`` starts the context
server (``note_preview = "none"``) and the bench server, then one headless
Claude Code session per practice task, one after the other. Each session gets
the task's plain-language question and visible fields, an issued ``work_ref``,
the plugin's skill as appended system prompt, and only the six tools of the two
servers. Afterwards the runner stops the servers, ingests each session's token
counts from the client's own JSON output (``usage_source = "client_output"``),
reads the notes and gaps left under each ``work_ref``, scores the answer, and
writes one JSON line per session to ``<data_dir>/pilot/<run_id>/sessions.jsonl``.

``vannus measure`` with ``client = "agent"`` (``vannus.agent_measure``) reuses
the pieces below for its held-out sessions: the same command, prompt and
isolation, a context server pinned to a release by the operator, and the
same per-session record.

Each run reads the client's version once (``<agent_cli> --version``) and
stores it in every session record.

``--dry-run`` prints the server commands, every session's exact argument list,
environment additions and prompt, and changes nothing: no process is started,
no store is opened, no work ref is issued.

Isolation of each session from the owner's own Claude Code (each flag and
variable is listed with its documentation source in the B2 hand-off):

- ``--strict-mcp-config`` with ``--mcp-config``: only the two Vannus servers;
- ``--restricted``: user, project and local settings files are ignored;
- ``--tools ""``: no built-in tool (no shell, file read or edit, web);
- ``--allowedTools`` the six MCP tools, ``--permission-mode dontAsk``:
  anything else is denied, nothing prompts;
- ``--disable-slash-commands``: no skill or command is loaded (the Vannus
  skill arrives through ``--append-system-prompt`` instead);
- ``--no-session-persistence``: no transcript in the owner's history;
- ``CLAUDE_CODE_DISABLE_CLAUDE_MDS=1``, ``CLAUDE_CODE_DISABLE_AUTO_MEMORY=1``:
  no CLAUDE.md or memory files;
- an empty working directory per session under the run directory.

The child process inherits the rest of the environment, so the CLI finds the
owner's sign-in; the runner itself reads no configuration from it.
"""

from __future__ import annotations

import dataclasses
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from vannus._util import iso, utc_now
from vannus.bench import TaskSpec, load_tasks
from vannus.bench.server import DEFAULT_PORT as BENCH_DEFAULT_PORT
from vannus.bench.server import read_answers
from vannus.client.runner import passes
from vannus.config import Config
from vannus.errors import ConfigError, ValidationError
from vannus.server.auth import EVAL_TEAM, LocalAuth
from vannus.server.mcp_app import DEFAULT_PORT as CONTEXT_DEFAULT_PORT
from vannus.server.mcp_app import HOST

CONTEXT_SERVER = "vannus"
BENCH_SERVER = "vannus_bench"
CONTEXT_TOOLS = ("search_context", "get_asset", "report_gap", "submit_note")
BENCH_TOOLS = ("run_sql", "submit_answer")
ALLOWED_TOOLS = tuple(f"mcp__{CONTEXT_SERVER}__{t}" for t in CONTEXT_TOOLS) + tuple(
    f"mcp__{BENCH_SERVER}__{t}" for t in BENCH_TOOLS)
TOKEN_ENV = "VANNUS_TOKEN"
PILOT_TOKEN = "tok-analyst"          # synthetic principal from estate/principals.yml
MAX_SESSIONS = 5
WORK_REF_PLACEHOLDER = "<work_ref, issued when the run starts>"
SESSION_ENV = {"CLAUDE_CODE_DISABLE_CLAUDE_MDS": "1", "CLAUDE_CODE_DISABLE_AUTO_MEMORY": "1"}

UNIT_HELP = {
    "stored": "report the number in the unit the data stores it in",
    "currency": "report a currency amount, rounded to two decimals",
}


@dataclass(frozen=True)
class PilotOptions:
    tasks: tuple[str, ...]
    model: str
    agent_cli: str | None = None
    plugin_dir: Path | None = None
    max_turns: int = 20
    timeout_seconds: float = 600.0
    context_port: int = CONTEXT_DEFAULT_PORT
    bench_port: int = BENCH_DEFAULT_PORT
    max_budget_usd: float | None = None
    run_id: str | None = None
    config_path: str | None = None
    token_in_config: bool = False


@dataclass(frozen=True)
class LaunchResult:
    returncode: int | None
    stdout: str
    stderr: str
    timed_out: bool = False


Launcher = Callable[[list[str], Path, dict, float], LaunchResult]


@dataclass
class SessionPlan:
    task: TaskSpec
    work_ref: str
    cwd: Path
    prompt: str
    argv: list[str]
    arm: str | None = None       # measurement only: baseline | release
    release: str | None = None   # measurement only: the release the context server is pinned to
    repeat: int | None = None    # measurement only: 1..runs_per_task


@dataclass
class PilotPlan:
    run_id: str
    run_dir: Path
    mcp_config_path: Path
    mcp_config: dict
    server_commands: dict[str, list[str]]
    env_additions: dict[str, str]
    skill: str
    sessions: list[SessionPlan] = field(default_factory=list)


# -- pieces ------------------------------------------------------------------------------

def select_tasks(ids: list[str] | tuple[str, ...], cfg: Config | None = None) -> list[TaskSpec]:
    """Practice tasks only, at most five, no duplicates (from the estate ``cfg`` selects)."""
    ids = [i.strip() for i in ids if i and i.strip()]
    if not ids:
        raise ValidationError("no tasks given")
    if len(ids) != len(set(ids)):
        raise ValidationError("a task is listed twice")
    if len(ids) > MAX_SESSIONS:
        raise ValidationError(f"the pilot runs at most {MAX_SESSIONS} sessions")
    by_id = {t.task_id: t for t in load_tasks(cfg=cfg)}
    out = []
    for i in ids:
        t = by_id.get(i)
        if t is None:
            raise ValidationError(f"unknown task: {i}")
        if t.split != "practice":
            raise ValidationError(f"task {i} is {t.split}; the pilot runs practice tasks only")
        out.append(t)
    return out


def resolve_agent_cli(cfg: Config, override: str | None) -> str | None:
    """``--agent-cli``, else ``agent_cli`` / ``VANNUS_AGENT_CLI`` from the
    configuration, else ``claude`` on PATH, else ``None``."""
    if override:
        return override
    if cfg.agent_cli:
        return cfg.agent_cli
    return shutil.which("claude")


def default_plugin_dir() -> Path:
    """``plugin/`` of the source checkout (``src/vannus/pilot.py`` → repository root)."""
    return Path(__file__).resolve().parents[2] / "plugin"


def read_skill(plugin_dir: Path) -> str:
    """The body of ``skills/vannus/SKILL.md`` without its frontmatter."""
    path = Path(plugin_dir) / "skills" / "vannus" / "SKILL.md"
    if not path.is_file():
        raise ConfigError(f"skill not found: {path}")
    text = path.read_text(encoding="utf-8")
    if text.startswith("---"):
        end = text.find("\n---", 3)
        if end >= 0:
            text = text[end + 4:]
    return text.strip() + "\n"


def mcp_config(context_port: int, bench_port: int, literal_token: str | None = None) -> dict:
    """The two servers, as in ``plugin/.mcp.json``. The token stays an
    environment reference unless ``literal_token`` is given: the fallback for a
    client that does not expand ``${VAR}`` in an ``--mcp-config`` file (not
    documented either way). Only the synthetic pilot token is ever written,
    into the git-ignored run directory."""
    value = literal_token if literal_token else "${" + TOKEN_ENV + "}"
    header = {"Authorization": f"Bearer {value}"}
    return {"mcpServers": {
        CONTEXT_SERVER: {"type": "http", "url": f"http://{HOST}:{context_port}/mcp", "headers": dict(header)},
        BENCH_SERVER: {"type": "http", "url": f"http://{HOST}:{bench_port}/mcp", "headers": dict(header)},
    }}


def build_prompt(task: TaskSpec, work_ref: str) -> str:
    """The session prompt: the question, the visible fields, the work ref.
    Never ``expected`` or ``depends_on``."""
    visible = asdict(task.visible())
    question = visible.pop("question") or f"Compute {task.metric} for {json.dumps(task.params)}."
    context = json.dumps(visible, indent=2, sort_keys=True)
    return (
        f"{question}\n\n"
        f"Request details (as the analyst filed them):\n{context}\n\n"
        f"output_unit \"{task.output_unit}\" means: {UNIT_HELP[task.output_unit]}.\n"
        f"Work reference for this request: {work_ref}\n\n"
        f"When you have the number, record it once with submit_answer (task_id \"{task.task_id}\", "
        f"the number, and the work reference), then reply with the number."
    )


def build_command(agent_cli: str, model: str, mcp_config_path: Path, prompt: str, skill: str,
                  max_turns: int, max_budget_usd: float | None = None) -> list[str]:
    """The argument list for one headless session. The prompt comes right after
    ``-p``, before any option that takes several values."""
    argv = [
        agent_cli, "-p", prompt,
        "--output-format", "json",
        "--model", model,
        "--mcp-config", str(mcp_config_path),
        "--strict-mcp-config",
        "--restricted",
        "--tools", "",
        "--allowedTools", ",".join(ALLOWED_TOOLS),
        "--permission-mode", "dontAsk",
        "--disable-slash-commands",
        "--no-session-persistence",
        "--append-system-prompt", skill,
        "--max-turns", str(max_turns),
    ]
    if max_budget_usd is not None:
        argv += ["--max-budget-usd", f"{max_budget_usd:g}"]
    return argv


def server_commands(cfg: Config, opts: PilotOptions, answers_path: Path,
                    release: str | None = None) -> dict[str, list[str]]:
    """The two server processes. ``release`` pins the context server to one
    release (``vannus serve --release``, an operator option); without it the
    server reads ``stable``."""
    base = [sys.executable, "-m", "vannus.cli"]
    if opts.config_path:
        base += ["--config", str(opts.config_path)]
    base += ["--data-dir", str(cfg.data_path)]
    if cfg.estate_set != "estate1":  # pass the estate on, whether it came from the file or --estate-set
        base += ["--estate-set", cfg.estate_set]
    context = base + ["serve", "--port", str(opts.context_port), "--note-preview", "none"]
    if release:
        context += ["--release", release]
    return {
        "bench": base + ["bench-serve", "--port", str(opts.bench_port), "--answers", str(answers_path)],
        "context": context,
    }


def plan_pilot(cfg: Config, opts: PilotOptions, work_refs: dict[str, str] | None = None) -> PilotPlan:
    tasks = select_tasks(opts.tasks, cfg)
    if not opts.model:
        raise ValidationError("--model is required")
    if opts.max_turns < 1 or opts.timeout_seconds <= 0:
        raise ValidationError("max_turns and timeout must be positive")
    run_id = opts.run_id or utc_now().strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    run_dir = cfg.data_path / "pilot" / run_id
    mcp_path = run_dir / "mcp.json"
    skill = read_skill(opts.plugin_dir or default_plugin_dir())
    agent_cli = opts.agent_cli or "<agent_cli not configured>"
    plan = PilotPlan(
        run_id=run_id, run_dir=run_dir, mcp_config_path=mcp_path,
        mcp_config=mcp_config(opts.context_port, opts.bench_port,
                              literal_token=PILOT_TOKEN if opts.token_in_config else None),
        server_commands=server_commands(cfg, opts, run_dir / "answers.jsonl"),
        env_additions={TOKEN_ENV: PILOT_TOKEN, **SESSION_ENV},
        skill=skill,
    )
    for t in tasks:
        ref = (work_refs or {}).get(t.task_id, WORK_REF_PLACEHOLDER)
        prompt = build_prompt(t, ref)
        plan.sessions.append(SessionPlan(
            task=t, work_ref=ref, cwd=run_dir / "sessions" / t.task_id / "cwd", prompt=prompt,
            argv=build_command(agent_cli, opts.model, mcp_path, prompt, skill, opts.max_turns, opts.max_budget_usd),
        ))
    return plan


def format_dry_run(plan: PilotPlan) -> str:
    out = [
        "# vannus pilot, DRY RUN: nothing is started, no model is called, nothing is written.",
        f"# run directory: {plan.run_dir}",
        "",
        "## Servers (started in this order, stopped after the last session)",
    ]
    for name in ("bench", "context"):
        out.append(f"{name}: {subprocess.list2cmdline(plan.server_commands[name])}")
    out += ["", f"## MCP configuration, written to {plan.mcp_config_path}",
            json.dumps(plan.mcp_config, indent=2), "",
            "## Environment added to each session (the rest is inherited)"]
    out += [f"{k}={v}" for k, v in sorted(plan.env_additions.items())]
    out += ["", "## Appended system prompt (plugin/skills/vannus/SKILL.md without frontmatter)", plan.skill]
    for s in plan.sessions:
        out += [
            f"## Session {s.task.task_id}",
            f"working directory (empty): {s.cwd}",
            "argv (passed to the process without a shell):",
            json.dumps(s.argv, indent=2, ensure_ascii=False),
            "command line:",
            subprocess.list2cmdline(s.argv),
            "prompt:",
            s.prompt,
            "",
        ]
    return "\n".join(out)


# -- running -----------------------------------------------------------------------------

def subprocess_launcher(argv: list[str], cwd: Path, env: dict, timeout: float) -> LaunchResult:
    try:
        cp = subprocess.run(argv, cwd=cwd, env=env, capture_output=True, text=True, encoding="utf-8",
                            errors="replace", timeout=timeout, stdin=subprocess.DEVNULL)
        return LaunchResult(cp.returncode, cp.stdout, cp.stderr)
    except subprocess.TimeoutExpired as exc:
        def _s(v):
            return v.decode("utf-8", "replace") if isinstance(v, bytes) else (v or "")
        return LaunchResult(None, _s(exc.stdout), _s(exc.stderr), timed_out=True)


def _wait_port(port: int, proc: subprocess.Popen, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"server on port {port} exited with code {proc.returncode}")
        try:
            with socket.create_connection((HOST, port), timeout=0.5):
                return
        except OSError:
            time.sleep(0.2)
    raise RuntimeError(f"server on port {port} did not start within {timeout:g} s")


def _port_free(port: int) -> bool:
    with socket.socket() as s:
        try:
            s.bind((HOST, port))
            return True
        except OSError:
            return False


class Servers:
    """The two servers as child processes, logs in the run directory."""

    def __init__(self, commands: dict[str, list[str]], ports: dict[str, int], log_dir: Path):
        self.commands, self.ports, self.log_dir = commands, ports, log_dir
        self.procs: dict[str, subprocess.Popen] = {}
        self._logs: list = []

    def __enter__(self) -> "Servers":
        for name in ("bench", "context"):
            if not _port_free(self.ports[name]):
                self.stop()
                raise RuntimeError(f"port {self.ports[name]} for the {name} server is in use")
            log = open(self.log_dir / f"{name}-server.log", "w", encoding="utf-8")
            self._logs.append(log)
            self.procs[name] = subprocess.Popen(self.commands[name], stdout=log, stderr=subprocess.STDOUT,
                                                stdin=subprocess.DEVNULL)
            try:
                _wait_port(self.ports[name], self.procs[name])
            except Exception:
                self.stop()
                raise
        return self

    def stop(self) -> None:
        for proc in self.procs.values():
            if proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(5)
        for log in self._logs:
            log.close()
        self._logs = []

    def __exit__(self, *exc) -> None:
        self.stop()


def _prepare_store(cfg: Config, tasks: list[TaskSpec], requester: str) -> dict[str, str]:
    """Build the estate if absent, initialise and extract (both idempotent),
    and issue one work ref per session. The store is closed again before the
    servers start, because ``vannus serve`` opens it read-write."""
    from vannus.estate.build import build_estate
    from vannus.extract import extract_all
    from vannus.harvest.workref import issue_work_ref
    from vannus.store import init_store, open_store

    if not cfg.estate_db_path.is_file():
        build_estate(cfg)
    store = open_store(cfg)
    try:
        init_store(store, cfg)
        extract_all(store, cfg)
        return {t.task_id: issue_work_ref(store, requester, "pilot") for t in tasks}
    finally:
        store.close()


def _iso(ts: datetime) -> str:
    return iso(ts)


def read_client_version(launch: Launcher, agent_cli: str, cwd: Path, env: dict) -> str | None:
    """``<agent_cli> --version``, read once per run (no model is called). The
    first line of its output, or ``None`` if it gave none."""
    cwd.mkdir(parents=True, exist_ok=True)
    res = launch([agent_cli, "--version"], cwd, env, 60.0)
    lines = [ln.strip() for ln in (res.stdout or "").splitlines() if ln.strip()]
    return lines[0][:200] if lines and not res.timed_out and res.returncode in (0, None) else None


def run_sessions(sessions: list[SessionPlan], launch: Launcher, env: dict, timeout: float) -> list[dict]:
    """Run sessions one after the other; each writes ``stdout.json`` and
    ``stderr.txt`` next to its empty working directory."""
    raw: list[dict] = []
    for s in sessions:
        s.cwd.mkdir(parents=True, exist_ok=True)
        started = utc_now()
        t0 = time.monotonic()
        res = launch(s.argv, s.cwd, env, timeout)
        wall = time.monotonic() - t0
        ended = utc_now()
        out_dir = s.cwd.parent
        (out_dir / "stdout.json").write_text(res.stdout, encoding="utf-8")
        (out_dir / "stderr.txt").write_text(res.stderr, encoding="utf-8")
        raw.append({"plan": s, "res": res, "started": started, "ended": ended, "wall": wall})
    return raw


def session_record(r: dict, answers: list[dict], run_id: str, opts: PilotOptions, requester: str,
                   client_version: str | None) -> tuple[dict, dict | None]:
    """One session's record, and its input for the usage ingest (or ``None``
    when the client printed no usable result)."""
    from vannus.harvest.client_output import parse_result, session_usage

    s, res = r["plan"], r["res"]
    failures: list[str] = []
    if res.timed_out:
        failures.append(f"timed out after {opts.timeout_seconds:g} s")
    elif res.returncode not in (0, None):
        failures.append(f"exit code {res.returncode}")
    result, usage, parse_error, ingest = None, None, None, None
    try:
        result = parse_result(res.stdout)
        usage = session_usage(result)
    except ValidationError as exc:
        parse_error = str(exc)
        failures.append(f"no usage: {exc}")
    if usage is not None:
        if usage.is_error:
            failures.append(f"client reported an error ({usage.subtype})")
        if usage.permission_denials:
            failures.append(f"{usage.permission_denials} tool call(s) denied")
        ingest = {"result": result, "requester": requester, "work_ref": s.work_ref,
                  "event_time": r["ended"], "model_hint": opts.model}
    answer, linked = _answer_for(answers, s.task.task_id, s.work_ref, r["started"], r["ended"])
    if answer is None:
        failures.append("no answer recorded")
    record = {
        "run_id": run_id, "task_id": s.task.task_id, "model": opts.model, "client_version": client_version,
        "work_ref": s.work_ref,
        "started_at": _iso(r["started"]), "ended_at": _iso(r["ended"]), "wall_seconds": round(r["wall"], 3),
        "exit_code": res.returncode, "timed_out": res.timed_out, "parse_error": parse_error,
        "usage": asdict(usage) if usage else None,
        "answer": answer, "answer_linked_by": linked,
        "passed": passes(answer, s.task.expected, s.task.output_unit),
        "failures": failures,
    }
    if s.arm is not None:
        record.update(arm=s.arm, release_id=s.release, repeat=s.repeat)
    return record, ingest


def search_gaps_between(store, start: datetime, end: datetime) -> int:
    """Searches that logged a gap between ``start`` and ``end`` (inclusive),
    leaving out the evaluation team's calls (gate and measurement traffic)."""
    return int(store.scalar(
        "SELECT COUNT(*) FROM {catalog}.harvest.context_call WHERE tool = 'search_context' AND outcome = 'gap' "
        "AND called_at >= ? AND called_at <= ? AND (team IS NULL OR team <> ?)",
        [utc_now(start), utc_now(end), EVAL_TEAM]) or 0)


def run_pilot(cfg: Config, opts: PilotOptions, launcher: Launcher | None = None,
              start_servers: bool = True) -> dict:
    """Run the pilot; returns the summary that is also written as ``summary.json``.

    ``launcher`` replaces the CLI in tests (a stub, never a model); with
    ``start_servers=False`` the caller provides the servers."""
    from vannus.harvest.client_output import ingest_client_output
    from vannus.store import open_store

    if cfg.note_preview != "none":
        raise ConfigError("the pilot needs note_preview = 'none': a headless run denies a flagged tool")
    if cfg.usage_source != "client_output":
        raise ConfigError("the pilot needs usage_source = 'client_output'")
    if not opts.agent_cli and launcher is None:
        raise ConfigError("no Claude Code CLI: set agent_cli in vannus.toml, VANNUS_AGENT_CLI or --agent-cli")
    tasks = select_tasks(opts.tasks, cfg)
    principal = LocalAuth(cfg).resolve(PILOT_TOKEN)
    if principal is None:  # pragma: no cover - principals.yml is package data
        raise ConfigError(f"unknown pilot token {PILOT_TOKEN}")
    draft = plan_pilot(cfg, opts)  # validates everything before any state changes
    if draft.run_dir.exists():
        raise FileExistsError(f"run directory exists: {draft.run_dir}")
    refs = _prepare_store(cfg, tasks, principal.name)
    plan = plan_pilot(cfg, dataclasses.replace(opts, run_id=draft.run_id), refs)
    plan.run_dir.mkdir(parents=True, exist_ok=False)
    plan.mcp_config_path.write_text(json.dumps(plan.mcp_config, indent=2) + "\n", encoding="utf-8")
    (plan.run_dir / "plan.txt").write_text(format_dry_run(plan), encoding="utf-8")
    launch = launcher or subprocess_launcher
    env = {**os.environ, **plan.env_additions}
    version = read_client_version(launch, opts.agent_cli or "claude", plan.run_dir / "version", env)

    raw: list[dict] = []
    ports = {"bench": opts.bench_port, "context": opts.context_port}
    servers = Servers(plan.server_commands, ports, plan.run_dir) if start_servers else None
    try:
        if servers:
            servers.__enter__()
        raw = run_sessions(plan.sessions, launch, env, opts.timeout_seconds)
    finally:
        if servers:
            servers.stop()

    answers = read_answers(plan.run_dir / "answers.jsonl")
    records: list[dict] = []
    ingest_inputs: list[dict] = []
    for r in raw:
        rec, ingest = session_record(r, answers, plan.run_id, opts, principal.name, version)
        records.append(rec)
        if ingest:
            ingest_inputs.append(ingest)

    store = open_store(cfg)
    try:
        usage_report = ingest_client_output(store, cfg, ingest_inputs, plan.run_dir / "usage.jsonl") \
            if ingest_inputs else None
        for rec in records:
            rec.update(_notes_and_gaps(store, rec["work_ref"]))
        search_gaps = search_gaps_between(store, raw[0]["started"], raw[-1]["ended"]) if raw else 0
    finally:
        store.close()

    with open(plan.run_dir / "sessions.jsonl", "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    summary = _summary(plan, opts, records, usage_report, search_gaps)
    summary["client_version"] = version
    (plan.run_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                                encoding="utf-8")
    return summary


def _answer_for(answers: list[dict], task_id: str, work_ref: str, started: datetime,
                ended: datetime) -> tuple[float | None, str | None]:
    """The session's answer: the last one under its work ref; failing that, the
    last one for its task recorded while it ran (sessions run one at a time, so
    this is unambiguous; the record says which link was used)."""
    by_ref = [a for a in answers if a.get("work_ref") == work_ref]
    if by_ref:
        return by_ref[-1]["value"], "work_ref"
    in_window = [a for a in answers if a.get("task_id") == task_id
                 and started <= datetime.fromisoformat(a["received_at"]) <= ended]
    if in_window:
        return in_window[-1]["value"], "task_and_session_window"
    return None, None


def _notes_and_gaps(store, work_ref: str) -> dict:
    notes = store.query("SELECT note_id, claims_json, gaps_json FROM {catalog}.harvest.note WHERE work_ref = ?",
                        [work_ref])
    claims = sum(len(json.loads(n["claims_json"] or "[]")) for n in notes)
    note_gaps = sum(len(json.loads(n["gaps_json"] or "[]")) for n in notes)
    reported = 0
    for row in store.query("SELECT query FROM {catalog}.harvest.context_call WHERE tool = 'report_gap'"):
        try:
            if json.loads(row["query"] or "{}").get("work_ref") == work_ref:
                reported += 1
        except (json.JSONDecodeError, AttributeError):
            continue
    return {"notes": len(notes), "note_ids": [n["note_id"] for n in notes], "note_claims": claims,
            "note_gaps": note_gaps, "reported_gaps": reported}


def _summary(plan: PilotPlan, opts: PilotOptions, records: list[dict], usage_report, search_gaps: int) -> dict:
    measured = [r for r in records if r["usage"]]
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    totals = {k: sum(r["usage"][k] for r in measured) for k in keys}
    costs = [r["usage"]["total_cost_usd"] for r in measured if r["usage"]["total_cost_usd"] is not None]
    n = len(measured)
    return {
        "run_id": plan.run_id, "model": opts.model, "sessions": len(records), "sessions_with_usage": n,
        "passed": sum(1 for r in records if r["passed"]),
        "totals": {**totals, "total_cost_usd": round(sum(costs), 6) if costs else None},
        "mean_per_session": {k: (round(v / n, 1) if n else None) for k, v in totals.items()},
        "notes": sum(r["notes"] for r in records), "note_claims": sum(r["note_claims"] for r in records),
        "gaps": sum(r["note_gaps"] + r["reported_gaps"] for r in records),
        "search_gaps_during_run": search_gaps,
        "usage_ingest": asdict(usage_report) if usage_report else None,
        "failures": {r["task_id"]: r["failures"] for r in records if r["failures"]},
        "records": str(plan.run_dir / "sessions.jsonl"),
    }


__all__ = ["PilotOptions", "LaunchResult", "plan_pilot", "format_dry_run", "run_pilot", "build_command",
           "build_prompt", "mcp_config", "select_tasks", "resolve_agent_cli", "read_skill", "ALLOWED_TOOLS",
           "MAX_SESSIONS", "SessionPlan", "Servers", "read_client_version", "run_sessions", "session_record",
           "search_gaps_between", "server_commands", "subprocess_launcher"]
