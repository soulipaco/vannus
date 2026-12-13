"""Measurement with a real agent: ``vannus measure`` for a plan with
``client = "agent"`` (DESIGN §7.5, §7.10 step 3, §7.11 item 11, decision #26).

For each held-out task of the plan, headless Claude Code sessions run in two
arms, ``runs_per_task`` times each:

- **baseline**: the context server is started with ``--release <genesis id>``
  (observed knowledge only);
- **release**: the context server is started with ``--release <stable id>``,
  the id ``stable`` points to when the run starts, so a publish during the run
  cannot change the arm.

The release is chosen by the operator who starts the server, never by the
client (§6.2). The sessions themselves are the pilot's (``vannus.pilot``): the
same command, isolation, prompt and per-session record. The prompt is the same
in both arms apart from the work reference, so nothing tells the agent which
arm it is in.

Order: for each repeat, the baseline block, then the release block. Each block
starts the bench server and a context server pinned to the arm's release, runs
every task of the plan once, and stops both, because only one process may
hold the store read-write.

Held-out discipline is behaviour 25's (``check_plan``): ``PlanMissing``,
``PlanChanged``, ``HeldOutConsumed``. The plan's digest is recorded when the
first real run starts. Sessions run as the evaluation principal (``tok-eval``),
whose calls and notes are recorded under the evaluation team: they are left
out of session statistics and of the loop's signals, so held-out work never
feeds a proposal.

``--dry-run`` reads the plan and, if the store exists, the two release ids
(read-only), then prints every session it would start, with its arm, task and
server release, and the total. It starts nothing, issues no work reference and
writes nothing.

Phase 1c: a plan may name its own arms (``arms``, see ``vannus.loop.measure``),
for example baseline, claims and answers. Each arm's release is fixed when
the run starts (``genesis``, ``stable`` as it is then, or a named release id)
and served by a context server the operator starts with ``--release``; the
client still cannot choose one. The report gives every arm against the
baseline. A plan without ``arms`` runs, prints and reports exactly as in 1b.
"""

from __future__ import annotations

import dataclasses
import json
import os
import socket
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path

from vannus._util import canonical_json, utc_now
from vannus.bench.server import read_answers
from vannus.config import Config
from vannus.errors import ConfigError, ValidationError
from vannus.loop.gate import EVAL_TOKEN
from vannus.loop.measure import MeasureReport, check_plan, plan_arms, read_plan, record_plan
from vannus.pilot import (
    SESSION_ENV,
    TOKEN_ENV,
    WORK_REF_PLACEHOLDER,
    Launcher,
    PilotOptions,
    Servers,
    SessionPlan,
    _notes_and_gaps,
    build_command,
    build_prompt,
    default_plugin_dir,
    mcp_config,
    read_client_version,
    read_skill,
    run_sessions,
    server_commands,
    session_record,
    subprocess_launcher,
)
from vannus.server.auth import LocalAuth
from vannus.server.mcp_app import HOST

ARMS = ("baseline", "release")
EFFECT_METRIC = "heldout_pass_rate_agent"
GENESIS_PLACEHOLDER = "<genesis release id, read from the store when the run starts>"
STABLE_PLACEHOLDER = "<id of stable, read from the store when the run starts>"


@dataclass
class Block:
    """One server start: an arm of one repeat."""
    name: str
    arm: str
    repeat: int
    release: str
    dir: Path
    server_commands: dict[str, list[str]]
    sessions: list[SessionPlan] = field(default_factory=list)


@dataclass
class MeasureRun:
    run_id: str
    run_dir: Path
    plan_path: str
    plan: dict
    digest: str
    genesis: str
    stable: str
    mcp_config_path: Path
    mcp_config: dict
    env_additions: dict[str, str]
    skill: str
    blocks: list[Block] = field(default_factory=list)
    # (name, release as the plan wrote it, release id served); 1b's two arms by default
    arms: list[tuple[str, str, str]] = field(default_factory=list)

    @property
    def sessions(self) -> list[SessionPlan]:
        return [s for b in self.blocks for s in b.sessions]

    @property
    def named_arms(self) -> bool:
        """Whether the plan names its arms (phase 1c) rather than using 1b's two."""
        return "arms" in self.plan

    @property
    def arm_names(self) -> list[str]:
        return [a[0] for a in self.arms]


def resolve_arms(plan: dict, genesis: str, stable: str, known: set[str] | None = None) -> list[tuple[str, str, str]]:
    """Each arm with the release id it serves. ``known`` is the set of release
    ids in the store (``None`` when it cannot be read, as in a dry run without
    a store); a named release must be one of them."""
    out = []
    for a in plan_arms(plan):
        spec = a["release"]
        if spec == "genesis":
            rid = genesis
        elif spec == "stable":
            rid = stable
        else:
            if known is not None and spec not in known:
                raise ValidationError(f"arm {a['name']}: unknown release {spec} (not in the store)")
            rid = spec
        out.append((a["name"], spec, rid))
    return out


# -- planning --------------------------------------------------------------------------

def plan_agent_measure(cfg: Config, plan: dict, digest: str, plan_path: str, opts: PilotOptions,
                       genesis: str, stable: str, heldout: dict,
                       work_refs: dict[tuple[int, str, str], str] | None = None,
                       known_releases: set[str] | None = None) -> MeasureRun:
    """Every block and session of the run. ``work_refs`` maps (repeat, arm,
    task id) to an issued work ref; without it the sessions carry a
    placeholder (dry run)."""
    if plan["client"] != "agent":
        raise ValidationError("this plan's client is 'deterministic'; it runs without --model")
    if not opts.model:
        raise ValidationError("--model is required for a plan with client = 'agent'")
    if opts.max_turns < 1 or opts.timeout_seconds <= 0:
        raise ValidationError("max_turns and timeout must be positive")
    run_id = opts.run_id or "agent-" + utc_now().strftime("%Y%m%dT%H%M%SZ") + "-" + uuid.uuid4().hex[:6]
    run_dir = cfg.data_path / "measure" / run_id
    mcp_path = run_dir / "mcp.json"
    skill = read_skill(opts.plugin_dir or default_plugin_dir())
    agent_cli = opts.agent_cli or "<agent_cli not configured>"
    run = MeasureRun(
        run_id=run_id, run_dir=run_dir, plan_path=plan_path, plan=plan, digest=digest,
        genesis=genesis, stable=stable, mcp_config_path=mcp_path,
        mcp_config=mcp_config(opts.context_port, opts.bench_port,
                              literal_token=EVAL_TOKEN if opts.token_in_config else None),
        env_additions={TOKEN_ENV: EVAL_TOKEN, **SESSION_ENV},
        skill=skill,
        arms=resolve_arms(plan, genesis, stable, known_releases),
    )
    for repeat in range(1, plan["runs_per_task"] + 1):
        for arm, _spec, release in run.arms:
            name = f"r{repeat}-{arm}"
            bdir = run_dir / name
            block = Block(name, arm, repeat, release, bdir,
                          server_commands(cfg, opts, bdir / "answers.jsonl", release=release))
            for tid in plan["tasks"]:
                task = heldout[tid]
                ref = (work_refs or {}).get((repeat, arm, tid), WORK_REF_PLACEHOLDER)
                prompt = build_prompt(task, ref)
                block.sessions.append(SessionPlan(
                    task=task, work_ref=ref, cwd=bdir / "sessions" / tid / "cwd", prompt=prompt,
                    argv=build_command(agent_cli, opts.model, mcp_path, prompt, skill, opts.max_turns,
                                       opts.max_budget_usd),
                    arm=arm, release=release, repeat=repeat,
                ))
            run.blocks.append(block)
    return run


def format_measure_dry_run(run: MeasureRun) -> str:
    plan = run.plan
    n_tasks, r = len(plan["tasks"]), plan["runs_per_task"]
    out = [
        "# vannus measure (client = agent), DRY RUN: nothing is started, no model is called, nothing is written.",
        f"# run directory: {run.run_dir}",
        "",
        "## Plan",
        f"file: {run.plan_path}",
        f"sha256: {run.digest}",
        f"tasks: {', '.join(plan['tasks'])}",
        f"runs_per_task: {r}   min_gain: {plan['min_gain']}   client: {plan['client']}",
        "",
        "## Arms (the release is fixed by the operator when the context server starts; no client chooses it)",
    ]
    if not run.named_arms:
        out += [f"baseline: genesis release {run.genesis}",
                f"release:  stable, pinned at the start of the run to {run.stable}"]
    else:
        width = max(len(a[0]) for a in run.arms) + 1
        for name, spec, rid in run.arms:
            what = ("genesis release" if spec == "genesis" else
                    "stable, pinned at the start of the run to" if spec == "stable" else "release")
            out.append(f"{name + ':':<{width}} {what} {rid}")
        out.append("Each arm after the first is reported against the baseline." if len(run.arms) > 1 else
                   "Baseline only: the summary lists the tasks it passes (baseline_tasks_passed).")
    out += [
        "",
        "## Server blocks (both servers start before a block and stop after it, in this order)",
    ]
    for b in run.blocks:
        out.append(f"block {b.name}:")
        for name in ("bench", "context"):
            out.append(f"  {name}: {subprocess.list2cmdline(b.server_commands[name])}")
    out += ["", f"## MCP configuration, written to {run.mcp_config_path}", json.dumps(run.mcp_config, indent=2), "",
            "## Environment added to each session (the rest is inherited)"]
    out += [f"{k}={v}" for k, v in sorted(run.env_additions.items())]
    aw = max(8, *(len(a) for a in run.arm_names))
    out += ["", "## Appended system prompt (plugin/skills/vannus/SKILL.md without frontmatter)", run.skill,
            "## Sessions, in the order they start",
            f"{'#':>4}  {'repeat':>6}  {'arm':<{aw}}  {'task':<4}  server release"]
    for i, s in enumerate(run.sessions, 1):
        out.append(f"{i:>4}  {s.repeat:>6}  {s.arm:<{aw}}  {s.task.task_id:<4}  {s.release}")
    total = len(run.sessions)
    out += ["", f"Total: {total} sessions = {n_tasks} tasks x {len(run.arms)} arms x {r} runs per task", "",
            "## Command and prompt per task (the same in both arms and every repeat, except the work reference)"]
    seen: set[str] = set()
    for s in run.sessions:
        if s.task.task_id in seen:
            continue
        seen.add(s.task.task_id)
        out += [f"### {s.task.task_id}", "argv (passed to the process without a shell):",
                json.dumps(s.argv, indent=2, ensure_ascii=False), "prompt:", s.prompt, ""]
    out.append(f"Total: {total} sessions")
    return "\n".join(out)


def _release_ids(store) -> set[str]:
    return {r["release_id"] for r in store.query("SELECT release_id FROM {catalog}.loop.release")}


def _read_only_store(cfg: Config):
    """The store opened read-only, or ``None`` if it does not exist or another
    process holds it."""
    import duckdb

    from vannus.store import Store

    if not cfg.vannus_db_path.is_file():
        return None
    try:
        con = duckdb.connect(":memory:")
        con.execute(f"ATTACH '{str(cfg.vannus_db_path).replace(chr(39), chr(39) * 2)}' AS {cfg.catalog} (READ_ONLY)")
    except duckdb.Error:
        return None
    return Store(cfg, con)


def dry_run(cfg: Config, plan_path: str | Path, opts: PilotOptions) -> str:
    """The dry-run text. Runs the plan checks when the store can be read."""
    from vannus.bench import load_tasks
    from vannus.loop import facts as F

    store = _read_only_store(cfg)
    notes = []
    if store is None:
        plan, digest = read_plan(plan_path)
        heldout = {t.task_id: t for t in load_tasks(split="heldout", cfg=cfg)}
        unknown = [t for t in plan["tasks"] if t not in heldout]
        if unknown:
            raise ValidationError(f"plan lists tasks that are not held-out tasks: {unknown}")
        genesis, stable = GENESIS_PLACEHOLDER, STABLE_PLACEHOLDER
        known = None
        notes.append("# note: no readable store, so the plan was not compared with an earlier run and the "
                     "release ids are placeholders")
    else:
        try:
            plan, digest, _key, _rec, heldout = check_plan(store, plan_path)
            genesis = F.genesis_release(store) or GENESIS_PLACEHOLDER
            stable = F.current_release(store) or STABLE_PLACEHOLDER
            known = _release_ids(store)
        finally:
            store.close()
        try:
            resolve_arms(plan, genesis, stable, known)
        except ValidationError as exc:
            # A dry run may precede the release it names (the claims arm of 1c); a real run refuses it.
            notes.append(f"# note: {exc}; a real run refuses this plan until that release exists")
            known = None
    run = plan_agent_measure(cfg, plan, digest, str(plan_path), opts, genesis, stable, heldout,
                             known_releases=known)
    return "\n".join(notes + [format_measure_dry_run(run)])


# -- running -----------------------------------------------------------------------------

def _wait_ports_free(ports: list[int], timeout: float = 30.0) -> None:
    """A port can stay busy for a moment after a server stops."""
    deadline = time.monotonic() + timeout
    for port in ports:
        while True:
            with socket.socket() as s:
                try:
                    s.bind((HOST, port))
                    break
                except OSError:
                    if time.monotonic() > deadline:
                        raise RuntimeError(f"port {port} is still in use")
            time.sleep(0.2)


def _prepare(cfg: Config, plan_path: str | Path, now: datetime | None):
    """Check the plan, record its digest at the first run, read the two
    release ids and issue one work ref per session. The store is closed again
    before any server starts."""
    from vannus.harvest.workref import issue_work_ref
    from vannus.loop import facts as F
    from vannus.store import open_store

    if not cfg.vannus_db_path.is_file():
        raise ConfigError(f"no store at {cfg.vannus_db_path}: run vannus init and vannus extract first")
    store = open_store(cfg)
    try:
        plan, digest, key, recorded, heldout = check_plan(store, plan_path)
        if plan["client"] != "agent":
            raise ValidationError("this plan's client is 'deterministic'; it runs without --model")
        genesis, stable = F.genesis_release(store), F.current_release(store)
        if not genesis or not stable:
            raise ConfigError("the store has no genesis release or no stable channel: run vannus init")
        known = _release_ids(store)
        arms = [a[0] for a in resolve_arms(plan, genesis, stable, known)]  # refuses an unknown release
        if not recorded:
            record_plan(store, key, digest, utc_now(now))
        principal = LocalAuth(cfg).resolve(EVAL_TOKEN)
        refs = {(r, arm, tid): issue_work_ref(store, principal.name, "measure")
                for r in range(1, plan["runs_per_task"] + 1) for arm in arms for tid in plan["tasks"]}
    finally:
        store.close()
    return plan, digest, key, heldout, genesis, stable, refs, principal.name, known


def run_agent_measure(cfg: Config, plan_path: str | Path, opts: PilotOptions, launcher: Launcher | None = None,
                      start_servers: bool = True, now: datetime | None = None) -> dict:
    """Run the plan's sessions; returns the summary also written as
    ``summary.json`` (with the ``MeasureReport`` under ``report``).

    ``launcher`` replaces the CLI in tests (a stub, never a model); with
    ``start_servers=False`` the caller provides the servers."""
    from vannus.harvest.client_output import ingest_client_output
    from vannus.store import open_store

    if cfg.note_preview != "none":
        raise ConfigError("a headless measurement needs note_preview = 'none'")
    if cfg.usage_source != "client_output":
        raise ConfigError("a headless measurement needs usage_source = 'client_output'")
    if not opts.agent_cli and launcher is None:
        raise ConfigError("no Claude Code CLI: set agent_cli in vannus.toml, VANNUS_AGENT_CLI or --agent-cli")
    plan, digest = read_plan(plan_path)
    if plan["client"] != "agent":
        raise ValidationError("this plan's client is 'deterministic'; it runs without --model")
    opts = dataclasses.replace(opts, run_id=opts.run_id or "agent-" + utc_now().strftime("%Y%m%dT%H%M%SZ")
                               + "-" + uuid.uuid4().hex[:6])
    if (cfg.data_path / "measure" / opts.run_id).exists():
        raise FileExistsError(f"run directory exists: {cfg.data_path / 'measure' / opts.run_id}")
    plan, digest, key, heldout, genesis, stable, refs, requester, known = _prepare(cfg, plan_path, now)
    run = plan_agent_measure(cfg, plan, digest, str(plan_path), opts, genesis, stable, heldout, refs, known)
    run.run_dir.mkdir(parents=True, exist_ok=False)
    run.mcp_config_path.write_text(json.dumps(run.mcp_config, indent=2) + "\n", encoding="utf-8")
    (run.run_dir / "plan.txt").write_text(format_measure_dry_run(run), encoding="utf-8")
    launch = launcher or subprocess_launcher
    env = {**os.environ, **run.env_additions}
    version = read_client_version(launch, opts.agent_cli or "claude", run.run_dir / "version", env)

    raw: list[dict] = []
    answers: list[dict] = []
    ports = {"bench": opts.bench_port, "context": opts.context_port}
    for block in run.blocks:
        block.dir.mkdir(parents=True, exist_ok=True)
        servers = None
        if start_servers:
            _wait_ports_free(list(ports.values()))
            servers = Servers(block.server_commands, ports, block.dir)
        try:
            if servers:
                servers.__enter__()
            raw += run_sessions(block.sessions, launch, env, opts.timeout_seconds)
        finally:
            if servers:
                servers.stop()
        answers += read_answers(block.dir / "answers.jsonl")

    records, ingest_inputs = [], []
    for r in raw:
        rec, ingest = session_record(r, answers, run.run_id, opts, requester, version)
        records.append(rec)
        if ingest:
            ingest_inputs.append(ingest)

    arm_names = run.arm_names
    report = _score(records, plan, arm_names[-1])
    store = open_store(cfg)
    try:
        usage_report = ingest_client_output(store, cfg, ingest_inputs, run.run_dir / "usage.jsonl") \
            if ingest_inputs else None
        for rec in records:
            rec.update(_notes_and_gaps(store, rec["work_ref"]))
        with store.transaction():
            for rec in records:
                store.execute(
                    "INSERT INTO {catalog}.loop.eval_case VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                    [run.run_id, "measure", rec["task_id"], rec["arm"], None, rec["answer"], rec["passed"],
                     canonical_json([])],
                )
            if not run.named_arms:
                store.execute(
                    "INSERT INTO {catalog}.loop.effect VALUES (?, ?, ?, ?, ?, ?, ?)",
                    [stable, EFFECT_METRIC, report.baseline_passed / report.runs,
                     report.release_passed / report.runs, report.runs, report.runs, utc_now(now)],
                )
            else:
                for name, _spec, rid in run.arms[1:]:
                    rep = _score(records, plan, name)
                    store.execute(
                        "INSERT INTO {catalog}.loop.effect VALUES (?, ?, ?, ?, ?, ?, ?)",
                        [rid, f"{EFFECT_METRIC}:{name}", rep.baseline_passed / rep.runs,
                         rep.release_passed / rep.runs, rep.runs, rep.runs, utc_now(now)],
                    )
    finally:
        store.close()

    with open(run.run_dir / "sessions.jsonl", "w", encoding="utf-8") as fh:
        for rec in records:
            fh.write(json.dumps(rec, sort_keys=True) + "\n")
    summary = _summary(run, opts, records, report, usage_report, version)
    (run.run_dir / "summary.json").write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n",
                                               encoding="utf-8")
    return summary


def _score(records: list[dict], plan: dict, arm: str = "release") -> MeasureReport:
    """Pairs are (task, repeat): the baseline session and the session of
    ``arm`` (``release`` in a 1b plan)."""
    by = {(r["task_id"], r["repeat"], r["arm"]): bool(r["passed"]) for r in records}
    n, runs = len(plan["tasks"]), len(plan["tasks"]) * plan["runs_per_task"]
    bp = rp = w2r = r2w = 0
    for tid in plan["tasks"]:
        for rep in range(1, plan["runs_per_task"] + 1):
            before, after = by.get((tid, rep, "baseline"), False), by.get((tid, rep, arm), False)
            bp += before
            rp += after
            w2r += (not before) and after
            r2w += before and not after
    return MeasureReport(n, runs, bp, rp, w2r, r2w)


def tasks_moved(records: list[dict], plan: dict, arm: str = "release") -> list[str]:
    """Held-out tasks that moved fail→pass from the baseline to ``arm``, the
    count ``min_gain`` is compared with. An arm passes a task when more than
    half of its runs pass; with one run per task that is simply the run's
    result."""
    out = []
    for tid in plan["tasks"]:
        def arm_passes(arm: str) -> bool:
            runs = [r["passed"] for r in records if r["task_id"] == tid and r["arm"] == arm]
            return bool(runs) and sum(map(bool, runs)) * 2 > len(runs)
        if not arm_passes("baseline") and arm_passes(arm):
            out.append(tid)
    return out


def _summary(run: MeasureRun, opts: PilotOptions, records: list[dict], report: MeasureReport, usage_report,
             version: str | None) -> dict:
    measured = [r for r in records if r["usage"]]
    keys = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    totals = {k: sum(r["usage"][k] for r in measured) for k in keys}
    costs = [r["usage"]["total_cost_usd"] for r in measured if r["usage"]["total_cost_usd"] is not None]
    last = run.arm_names[-1]
    moved = tasks_moved(records, run.plan, last)
    out = {
        "run_id": run.run_id, "model": opts.model, "client_version": version,
        "plan": {"path": run.plan_path, "sha256": run.digest, **run.plan},
        "releases": {name: rid for name, _spec, rid in run.arms},
        "sessions": len(records), "sessions_with_usage": len(measured),
        "report": asdict(report),
        "tasks_moved_fail_to_pass": moved,
        "min_gain_met": len(moved) >= run.plan["min_gain"],
        "totals": {**totals, "total_cost_usd": round(sum(costs), 6) if costs else None},
        "usage_ingest": asdict(usage_report) if usage_report else None,
        "failures": {f"r{r['repeat']}-{r['arm']}-{r['task_id']}": r["failures"] for r in records if r["failures"]},
        "records": str(run.run_dir / "sessions.jsonl"),
    }
    if run.named_arms:
        # Every arm against the baseline (phase 1c); ``report`` and
        # ``tasks_moved_fail_to_pass`` above are those of the last arm.
        arms = {}
        for name, spec, rid in run.arms[1:]:
            m = tasks_moved(records, run.plan, name)
            arms[name] = {"release": rid, "release_as_planned": spec,
                          "report": asdict(_score(records, run.plan, name)),
                          "tasks_moved_fail_to_pass": m, "min_gain_met": len(m) >= run.plan["min_gain"]}
        out["arms_against_baseline"] = arms
        # The headroom check (PHASE-1C §4) reads this: tasks the baseline already passes (majority of runs).
        out["baseline_tasks_passed"] = [
            tid for tid in run.plan["tasks"]
            if (lambda runs: bool(runs) and sum(runs) * 2 > len(runs))(
                [bool(r["passed"]) for r in records if r["task_id"] == tid and r["arm"] == "baseline"])]
    return out


__all__ = ["run_agent_measure", "plan_agent_measure", "format_measure_dry_run", "dry_run", "tasks_moved", "ARMS",
           "resolve_arms", "MeasureRun"]
