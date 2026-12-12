"""Helpers shared by the implementation lane's unit tests (imported by name, so the
module name is unique across the repository's test folders)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from vannus.bench import load_tasks
from vannus.config import Config, load_config
from vannus.estate.build import build_estate
from vannus.extract import extract_all
from vannus.harvest.workref import issue_work_ref
from vannus.loop import review
from vannus.loop import facts as F
from vannus.loop.gate import run_gate
from vannus.loop.proposer import propose
from vannus.loop.release import publish
from vannus.loop.signals import collect_signals
from vannus.server.auth import LocalAuth
from vannus.server.tools import ContextServer
from vannus.store import Store, init_store, open_store

ORDERS = "table:estate.sales.orders"
LINES = "table:estate.sales.order_lines"
CUSTOMERS = "table:estate.sales.customers"
CUSTOMERS_V1 = "table:estate.sales.customers_v1"
AMOUNT = "column:estate.sales.orders.amount"
EDGE_T4 = f"edge:{ORDERS}|JOINS_WITH|{LINES}"
T3_CHECK = ("SELECT COUNT(*) = COUNT(DISTINCT customer_key) AND COUNT(*) > COUNT(DISTINCT customer_id) "
            "FROM {estate}.sales.customers")
T5_CHECK = "SELECT SUM(CASE WHEN deleted_at IS NOT NULL THEN 1 ELSE 0 END) > 0 FROM {estate}.sales.orders"


@dataclass
class Env:
    cfg: Config
    store: Store
    server: ContextServer
    tmp: Path

    def tasks(self):
        return {t.task_id: t for t in load_tasks()}

    def ref(self) -> str:
        return issue_work_ref(self.store, "analyst1", "analysis")

    def note(self, claim: dict, work_ref: str | None = None, token: str = "tok-analyst") -> dict:
        args = {"note_version": 1, "purpose": "analysis", "claims": [claim]}
        if work_ref is not None:
            args["work_ref"] = work_ref
        return self.server.call("submit_note", args, token)

    def receipts(self, lines: list[dict], name: str = "receipts.jsonl") -> Path:
        p = self.tmp / name
        p.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
        return p


def claim(about, predicate, value, domain="sales", statement="a claim", check_sql=None, qualifiers=None):
    c = {"about": list(about), "predicate": predicate, "value": value, "qualifiers": qualifiers or {},
         "domain": domain, "statement": statement, "how_known": "query_result"}
    if check_sql:
        c["check_sql"] = check_sql
    return c


TRAP_CLAIMS = {
    "T1": claim([AMOUNT], "unit", "cents"),
    "T2": claim([CUSTOMERS_V1], "superseded_by", CUSTOMERS),
    "T3": claim(["column:estate.sales.customers.customer_key", CUSTOMERS], "unique_key", "customer_key",
                check_sql=T3_CHECK),
    "T4": claim([EDGE_T4], "join_role", "filter_only", qualifiers={"metric": "metric:order_value"}),
    "T5": claim([ORDERS], "soft_delete_column", "deleted_at", check_sql=T5_CHECK),
}


def plan_desc(strategy="join", join_key="order_id", row_filters=None, unit="none", sources=None, metric="order_value"):
    return {"metric": metric, "metric_rev": "initial", "sources": sources or [ORDERS, LINES], "join_key": join_key,
            "strategy": strategy, "row_filters": row_filters or [], "unit_conversion": unit}


def correction_receipts(wr: str, before: dict, after: dict, prefix: str = "r") -> list[dict]:
    return [
        {"receipt_id": f"{prefix}1", "work_ref": wr, "kind": "check", "check_id": "c", "artifact_rev": "a1",
         "plan": before, "outcome": "fail"},
        {"receipt_id": f"{prefix}2", "work_ref": wr, "kind": "review", "check_id": None, "artifact_rev": "a2",
         "plan": None, "outcome": "accepted"},
        {"receipt_id": f"{prefix}3", "work_ref": wr, "kind": "check", "check_id": "c", "artifact_rev": "a2",
         "plan": after, "outcome": "pass"},
    ]


def submit_trap(env: Env, trap: str) -> None:
    """Notes that make a trap's claim eligible (two work refs, or one with a check)."""
    c = TRAP_CLAIMS[trap]
    env.note(c, env.ref())
    if not c.get("check_sql"):
        env.note(c, env.ref())


def proposal_for(env: Env, predicate: str, value: str, domain: str = "sales") -> str:
    rows = env.store.query("SELECT proposal_id, bundle_json FROM {catalog}.loop.proposal ORDER BY proposal_id, rev")
    for r in rows:
        f = json.loads(r["bundle_json"])["facts"][0]
        if f["predicate"] == predicate and f["value"] == value and f["domain"] == domain:
            return r["proposal_id"]
    raise LookupError(predicate)


def ship(env: Env, pid: str) -> str:
    """signals -> (rebase if needed) -> gate -> approve -> publish."""
    p = review.show(env.store, pid)
    if p["bundle"]["base_release_id"] != F.current_release(env.store):
        review.rebase(env.store, pid)
    g = run_gate(env.store, env.cfg, pid)
    assert g.passed, g.reasons
    review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    return publish(env.store, env.cfg, pid)


def learn(env: Env, *traps: str) -> dict[str, str]:
    """Submit, propose and publish the given traps in order; returns trap -> release id."""
    for t in traps:
        submit_trap(env, t)
    collect_signals(env.store, env.cfg)
    propose(env.store, env.cfg)
    out = {}
    for t in traps:
        c = TRAP_CLAIMS[t]
        out[t] = ship(env, proposal_for(env, c["predicate"], c["value"], c["domain"]))
    return out


def make_env(tmp_path: Path, **overrides) -> Env:
    cfg = load_config(None, data_dir=tmp_path / "data", **overrides)
    build_estate(cfg)
    store = open_store(cfg)
    init_store(store, cfg)
    extract_all(store, cfg)
    return Env(cfg, store, ContextServer(store, cfg, LocalAuth(cfg)), tmp_path)


