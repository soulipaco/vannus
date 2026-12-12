"""The gate (DESIGN §5 steps 3–4, §7.5).

Automatic checks: valid kinds and predicates (``invalid_type``), every
subject known (``unknown_subject``) and live (``subject_not_live``), the
check passes (``check_failed``), no same-domain contradiction with a served
fact (``contradiction``), the redactor finds nothing (``personal_data``).

Replay with negative controls: practice and control tasks run on the base
release and on the private ``candidate:<proposal_id>`` channel, as the
evaluation principal. ``no_fix``: tasks in the fact's domain are tagged
with its subject and none moves fail→pass. ``regression``: a tagged
practice task moves pass→fail. ``control_changed``: a control task's value
changes. ``unrelated_changed``: a task not tagged with the subject gets
different SQL. Held-out tasks never run here. If no task in the fact's
domain is tagged with its subject, ``no_tagged_tasks`` is recorded and the
gate does not fail for that reason.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from vannus._util import canonical_json, sha256_hex
from vannus.bench import TaskSpec, load_tasks
from vannus.client.runner import TaskResult, run_task
from vannus.config import Config
from vannus.errors import ValidationError
from vannus.harvest.redact import redact
from vannus.loop import facts as F
from vannus.loop.review import current_proposal
from vannus.ontology.graph import (
    PREDICATES,
    kind_of,
    live_columns,
    parse_edge_id,
    subject_state,
    table_of,
)
from vannus.ontology.verify import run_check
from vannus.server.auth import LocalAuth
from vannus.server.tools import ContextServer

EVAL_TOKEN = "tok-eval"
INFORMATIONAL = ("no_tagged_tasks",)
REASON_ORDER = ("invalid_type", "unknown_subject", "subject_not_live", "check_failed", "contradiction",
                "personal_data", "no_fix", "regression", "control_changed", "unrelated_changed", "no_tagged_tasks")


@dataclass(frozen=True)
class GateResult:
    passed: bool
    reasons: list[str] = field(default_factory=list)
    eval_run_id: str | None = None


def _type_ok(store, f: dict) -> bool:
    p, about, value = f["predicate"], f["about"], f["value"]
    kinds = [kind_of(a) for a in about]
    if p not in PREDICATES:
        return False
    if p == "unit":
        return all(k == "Column" for k in kinds)
    if p == "superseded_by":
        return kinds == ["Table"] and kind_of(value) == "Table" and value != about[0] \
            and subject_state(store, value) == "live"
    if p == "unique_key":
        tables = [a for a in about if kind_of(a) == "Table"]
        cols = [a for a in about if kind_of(a) == "Column"]
        if len(tables) != 1 or len(tables) + len(cols) != len(about):
            return False
        return all(table_of(c) == tables[0] for c in cols)
    if p == "join_role":
        if len(about) != 1 or kinds[0] != "Edge" or value != "filter_only":
            return False
        parsed = parse_edge_id(about[0])
        metric = (f.get("qualifiers") or {}).get("metric")
        return bool(parsed) and parsed[1] == "JOINS_WITH" and (metric is None or kind_of(metric) == "Metric")
    if p == "soft_delete_column":
        return kinds == ["Table"]
    return False  # pragma: no cover


def _personal(f: dict) -> bool:
    texts = [f["statement"], f["value"], *f["about"], *(f.get("qualifiers") or {}).values()]
    return any(redact(t).count > 0 or "[redacted:" in t for t in texts)


def _key(f: dict) -> str:
    return canonical_json({"about": sorted(f["about"]), "predicate": f["predicate"],
                           "qualifiers": f.get("qualifiers") or {}, "domain": f["domain"]})


def task_tags(store, task: TaskSpec, base_facts: list[dict]) -> set[str]:
    """Every node a task touches through its visible fields: its metric, its
    source tables and their columns, and the JOINS_WITH edges between its
    sources. Tables that a fact served in the base release supersedes a
    source with are included too (see HANDOFF, design problems)."""
    tables = list(task.sources)
    supersede = {f["about"][0]: f["value"] for f in base_facts
                 if f["predicate"] == "superseded_by" and f["domain"] == task.domain and len(f["about"]) == 1}
    for s in task.sources:
        for _ in range(3):
            if s not in supersede:
                break
            s = supersede[s]
            tables.append(s)
    tags = {f"metric:{task.metric}", *tables}
    for t in tables:
        name = t.split(":", 1)[1]
        tags.update(f"column:{name}.{c}" for c in live_columns(store, t))
    rows = store.query(
        "SELECT edge_id, src_id, dst_id FROM {catalog}.ontology.edge WHERE rel = 'JOINS_WITH' "
        "AND truth_class = 'observed' AND valid_to IS NULL AND status = 'live'"
    )
    tags.update(r["edge_id"] for r in rows if r["src_id"] in tables and r["dst_id"] in tables)
    return tags


def _record(store, run_id: str, purpose: str, task_id: str, arm: str, r: TaskResult) -> None:
    store.execute(
        "INSERT INTO {catalog}.loop.eval_case VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [run_id, purpose, task_id, arm, r.sql, r.value, r.passed, canonical_json(list(r.applied_fact_ids))],
    )


def run_gate(store, cfg: Config, proposal_id: str) -> GateResult:
    prop = current_proposal(store, proposal_id)
    if prop["state"] not in ("drafted", "gate_failed", "gated"):
        raise ValidationError(f"proposal {proposal_id} is {prop['state']}; only drafts are gated")
    bundle = prop["bundle"]
    base = prop["base_release_id"]
    facts = bundle["facts"]
    reasons: set[str] = set()

    base_facts = F.served_facts(store, base)
    served_keys = {}
    for f in base_facts:
        served_keys.setdefault(_key(f), set()).add(f["value"])
    bundle_keys: dict[str, set[str]] = {}
    for f in facts:
        if not _type_ok(store, f):
            reasons.add("invalid_type")
        for a in f["about"]:
            state = subject_state(store, a)
            if state == "unknown":
                reasons.add("unknown_subject")
            elif state == "not_live":
                reasons.add("subject_not_live")
        if f.get("check_sql") and not run_check(store, cfg, f["check_sql"]):
            reasons.add("check_failed")
        k = _key(f)
        if any(v != f["value"] for v in served_keys.get(k, set())):
            reasons.add("contradiction")
        bundle_keys.setdefault(k, set()).add(f["value"])
        if _personal(f):
            reasons.add("personal_data")
    if any(len(v) > 1 for v in bundle_keys.values()):
        reasons.add("contradiction")

    # Replay with negative controls.
    server = ContextServer(store, cfg, LocalAuth(cfg))
    n_runs = store.scalar("SELECT COUNT(DISTINCT eval_run_id) FROM {catalog}.loop.eval_case") or 0
    run_id = "eval-" + sha256_hex(f"{proposal_id}|{prop['rev']}|{n_runs}")[:12]
    tasks = [t for t in load_tasks() if t.split in ("practice", "control")]
    results = {}
    for t in tasks:
        before = run_task(server, EVAL_TOKEN, t, channel=f"release:{base}")
        after = run_task(server, EVAL_TOKEN, t, channel=f"candidate:{proposal_id}")
        _record(store, run_id, "gate", t.task_id, "baseline", before)
        _record(store, run_id, "gate", t.task_id, "candidate", after)
        results[t.task_id] = (before, after)
    tags = {t.task_id: task_tags(store, t, base_facts) for t in tasks}
    all_subjects = {a for f in facts for a in f["about"]}
    for f in facts:
        subjects = set(f["about"])
        in_domain = [t for t in tasks if t.domain == f["domain"] and tags[t.task_id] & subjects]
        if not in_domain:
            reasons.add("no_tagged_tasks")
        elif not any(not results[t.task_id][0].passed and results[t.task_id][1].passed for t in in_domain):
            reasons.add("no_fix")
    for t in tasks:
        before, after = results[t.task_id]
        tagged = bool(tags[t.task_id] & all_subjects)
        if t.split == "practice" and tagged and before.passed and not after.passed:
            reasons.add("regression")
        if t.split == "control" and before.value != after.value:
            reasons.add("control_changed")
        if not tagged and before.sql != after.sql:
            reasons.add("unrelated_changed")

    ordered = [r for r in REASON_ORDER if r in reasons]
    passed = not [r for r in ordered if r not in INFORMATIONAL]
    gate = {"passed": passed, "reasons": ordered, "eval_run_id": run_id, "base_release_id": base, "rev": prop["rev"]}
    store.execute(
        "UPDATE {catalog}.loop.proposal SET state = ?, gate_json = ? WHERE proposal_id = ? AND rev = ?",
        ["gated" if passed else "gate_failed", canonical_json(gate), proposal_id, prop["rev"]],
    )
    return GateResult(passed=passed, reasons=ordered, eval_run_id=run_id)


__all__ = ["run_gate", "GateResult", "task_tags", "EVAL_TOKEN"]
