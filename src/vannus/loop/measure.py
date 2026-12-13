"""Measurement on held-out tasks (DESIGN §5 step 8, §7.5).

A plan file (TOML) is fixed before the first run: ``tasks`` (held-out ids),
``runs_per_task``, ``min_gain`` and ``client``, all required. ``measure``
refuses a missing plan (``PlanMissing``), a plan whose file digest differs
from the one recorded at its first run (``PlanChanged``) and a plan that
lists a consumed held-out task (``HeldOutConsumed``). The arms are the
genesis release (observed only) and ``stable``.

This function runs the deterministic client. A plan with ``client = "agent"``
runs real headless sessions through ``vannus.agent_measure`` (``vannus
measure --plan … --model …``), which applies the same plan checks
(``check_plan``) and needs the store closed while its servers run.

Phase 1c: an agent plan may name its arms, ``arms = [{name = "baseline",
release = "genesis"}, {name = "claims", release = "<release id>"}, {name =
"answers", release = "stable"}]``. The first arm is the baseline and must be
called ``baseline``; ``release`` is ``genesis``, ``stable`` (read when the run
starts) or a release id. A plan may name the baseline alone (a headroom
check, PHASE-1C §4). Without ``arms`` a plan runs the two arms of phase 1b
exactly as before.
"""

from __future__ import annotations

import hashlib
import re
import tomllib
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from vannus._util import utc_now
from vannus.bench import load_tasks
from vannus.client.runner import run_task
from vannus.config import Config
from vannus.errors import HeldOutConsumed, PlanChanged, PlanMissing, ValidationError
from vannus.loop import facts as F
from vannus.loop.gate import EVAL_TOKEN, _record
from vannus.server.auth import LocalAuth
from vannus.server.tools import ContextServer

PLAN_KEYS = {"tasks", "runs_per_task", "min_gain", "client"}
OPTIONAL_PLAN_KEYS = {"arms"}
ARM_NAME = re.compile(r"^[a-z][a-z0-9_]{0,31}$")
DEFAULT_ARMS = ({"name": "baseline", "release": "genesis"}, {"name": "release", "release": "stable"})


@dataclass(frozen=True)
class MeasureReport:
    n_tasks: int
    runs: int             # runs per arm: n_tasks x runs_per_task
    baseline_passed: int  # passing runs on the genesis release
    release_passed: int   # passing runs on stable
    wrong_to_right: int   # run pairs fail on genesis, pass on stable
    right_to_wrong: int   # run pairs pass on genesis, fail on stable


def read_plan(plan_path: str | Path) -> tuple[dict, str]:
    path = Path(plan_path)
    if not path.is_file():
        raise PlanMissing(f"no measurement plan at {path}")
    raw = path.read_bytes()
    try:
        plan = tomllib.loads(raw.decode("utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ValidationError(f"invalid plan file: {exc}") from exc
    missing, unknown = PLAN_KEYS - set(plan), set(plan) - PLAN_KEYS - OPTIONAL_PLAN_KEYS
    if missing or unknown:
        raise ValidationError(f"plan keys: missing {sorted(missing)}, unknown {sorted(unknown)}")
    if not isinstance(plan["tasks"], list) or not plan["tasks"] or not all(isinstance(t, str) for t in plan["tasks"]):
        raise ValidationError("plan.tasks must be a non-empty list of task ids")
    for key in ("runs_per_task", "min_gain"):
        if isinstance(plan[key], bool) or not isinstance(plan[key], int):
            raise ValidationError(f"plan.{key} must be an integer")
    if plan["runs_per_task"] < 1 or plan["min_gain"] < 0:
        raise ValidationError("plan.runs_per_task must be >= 1 and plan.min_gain >= 0")
    if plan["client"] not in ("deterministic", "agent"):
        raise ValidationError("plan.client must be 'deterministic' or 'agent'")
    if "arms" in plan:
        _check_arms(plan)
    return plan, hashlib.sha256(raw).hexdigest()


def _check_arms(plan: dict) -> None:
    arms = plan["arms"]
    if plan["client"] != "agent":
        raise ValidationError("plan.arms applies to client = 'agent' only")
    if not isinstance(arms, list) or not arms:
        raise ValidationError("plan.arms must list at least the baseline arm")
    names = []
    for i, a in enumerate(arms):
        if not isinstance(a, dict) or set(a) != {"name", "release"}:
            raise ValidationError(f"plan.arms[{i}] must have exactly the keys name and release")
        if not isinstance(a["name"], str) or not ARM_NAME.match(a["name"]):
            raise ValidationError(f"plan.arms[{i}].name must be a short lower-case name such as claims")
        if not isinstance(a["release"], str) or not a["release"]:
            raise ValidationError(f"plan.arms[{i}].release must be genesis, stable or a release id")
        names.append(a["name"])
    if len(names) != len(set(names)):
        raise ValidationError("plan.arms names must differ")
    if names[0] != "baseline":
        raise ValidationError("the first arm is the baseline and must be named baseline")


def plan_arms(plan: dict) -> list[dict]:
    """The plan's arms, in order; the two phase-1b arms when it names none."""
    return [dict(a) for a in plan.get("arms") or DEFAULT_ARMS]


def mark_consumed(store, task_id: str, reason: str, now: datetime | None = None) -> None:
    """Record that a held-out task's result informed a revision; it must be
    replaced before reuse."""
    if not isinstance(task_id, str) or not task_id:
        raise ValidationError("task_id must be a non-empty string")
    store.execute("INSERT INTO {catalog}.loop.heldout_use VALUES (?, ?, ?)", [task_id, utc_now(now), reason])


def check_plan(store, plan_path: str | Path) -> tuple[dict, str, str, bool, dict]:
    """The checks every measurement makes before it runs (behaviour 25):
    ``PlanMissing``, ``PlanChanged``, held-out task ids only,
    ``HeldOutConsumed``. Returns ``(plan, digest, key, recorded, heldout)``:
    ``key`` is the plan's resolved path, ``recorded`` whether its digest was
    stored at an earlier run, ``heldout`` the held-out tasks by id."""
    plan, digest = read_plan(plan_path)
    key = str(Path(plan_path).resolve())
    recorded = store.query("SELECT plan_digest FROM {catalog}.loop.measure_plan WHERE plan_path = ?", [key])
    if recorded and recorded[0]["plan_digest"] != digest:
        raise PlanChanged(f"plan {key} changed since its first run")
    heldout = {t.task_id: t for t in load_tasks(split="heldout", cfg=store.cfg)}
    unknown = [t for t in plan["tasks"] if t not in heldout]
    if unknown:
        raise ValidationError(f"plan lists tasks that are not held-out tasks: {unknown}")
    consumed = {r["task_id"] for r in store.query("SELECT task_id FROM {catalog}.loop.heldout_use")}
    used = sorted(set(plan["tasks"]) & consumed)
    if used:
        raise HeldOutConsumed(f"held-out task(s) already consumed: {used}")
    return plan, digest, key, bool(recorded), heldout


def record_plan(store, key: str, digest: str, ts: datetime) -> None:
    """Store the plan's digest at its first run (later runs compare to it)."""
    store.execute("INSERT INTO {catalog}.loop.measure_plan VALUES (?, ?, ?)", [key, digest, ts])


def measure(store, cfg: Config, plan_path: str | Path, client: str = "deterministic",
            now: datetime | None = None) -> MeasureReport:
    plan, digest, key, recorded, heldout = check_plan(store, plan_path)
    if client != "deterministic" or plan["client"] != "deterministic":
        raise ValidationError("this function measures with the deterministic client; a plan with "
                              "client = 'agent' runs with `vannus measure --plan FILE --model ID` "
                              "(vannus.agent_measure.run_agent_measure)")

    ts = utc_now(now)
    if not recorded:
        record_plan(store, key, digest, ts)
    server = ContextServer(store, cfg, LocalAuth(cfg))
    genesis = F.genesis_release(store)
    stable = F.current_release(store)
    n_runs = store.scalar("SELECT COUNT(DISTINCT eval_run_id) FROM {catalog}.loop.eval_case") or 0
    run_id = "measure-" + hashlib.sha256(f"{key}|{stable}|{n_runs}".encode()).hexdigest()[:12]
    n = len(plan["tasks"])
    runs = n * plan["runs_per_task"]
    bp = rp = w2r = r2w = 0
    for tid in plan["tasks"]:
        task = heldout[tid]
        for _ in range(plan["runs_per_task"]):
            before = run_task(server, EVAL_TOKEN, task, channel=f"release:{genesis}")
            after = run_task(server, EVAL_TOKEN, task, channel=f"release:{stable}")
            _record(store, run_id, "measure", tid, "baseline", before)
            _record(store, run_id, "measure", tid, "release", after)
            bp += before.passed
            rp += after.passed
            w2r += (not before.passed) and after.passed
            r2w += before.passed and not after.passed
    store.execute(
        "INSERT INTO {catalog}.loop.effect VALUES (?, 'heldout_pass_rate', ?, ?, ?, ?, ?)",
        [stable, bp / runs, rp / runs, runs, runs, ts],
    )
    return MeasureReport(n, runs, bp, rp, w2r, r2w)


__all__ = ["measure", "mark_consumed", "MeasureReport", "read_plan", "check_plan", "record_plan", "plan_arms",
           "DEFAULT_ARMS"]
