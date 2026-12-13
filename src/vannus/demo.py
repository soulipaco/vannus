"""``vannus demo``: behaviours 2–18 of DESIGN §7.9 as one narrated run.

The run starts from an empty data directory, uses a fixed clock (so release
ids, digests and knowledge-repository commits are the same on every run),
checks each behaviour as it goes and writes ``docs/EVIDENCE.md``. Every
number in that file is read from the run; the only typed numbers are the
§7.8 baseline column, shown as what the design says next to what the run
gave.
"""

from __future__ import annotations

import json
import os
import shutil
import stat
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable

from vannus import _git
from vannus.bench import TaskSpec, load_tasks
from vannus.client.runner import TaskResult, run_task
from vannus.config import Config, load_config
from vannus.errors import DigestMismatch, NotApproved, StaleBase
from vannus.estate.build import build_estate, rename_column
from vannus.extract import extract_all
from vannus.harvest.receipts import ingest_receipts
from vannus.harvest.workref import issue_work_ref
from vannus.loop import facts as F
from vannus.loop import review
from vannus.loop.gate import run_gate
from vannus.loop.measure import measure
from vannus.loop.proposer import propose
from vannus.loop.release import lift, publish, rollback, stop
from vannus.loop.signals import collect_signals
from vannus.ontology.verify import verify
from vannus.server.auth import LocalAuth
from vannus.server.tools import ContextServer
from vannus.store import Store, init_store, open_store

MARKER = ".vannus-demo"
TOKEN = "tok-analyst"
# DESIGN §7.8, "Baseline" column: what the design says the genesis release returns.
DESIGN_BASELINE = {"P1": 300, "H1": 250, "P2": 3500, "H2": 0, "P3": 4400, "H3": 1100, "P4": 3600,
                   "H4": 1000, "P5": 8, "H5": 2, "H6": 3600, "C1": 4}


class Clock:
    def __init__(self, start: datetime):
        self.t = start

    def now(self) -> datetime:
        return self.t

    def tick(self, minutes: int = 1) -> datetime:
        self.t = self.t + timedelta(minutes=minutes)
        return self.t


@dataclass
class Check:
    behaviour: int
    title: str
    holds: bool
    detail: str


@dataclass
class DemoResult:
    checks: list[Check] = field(default_factory=list)
    evidence_path: Path | None = None

    @property
    def ok(self) -> bool:
        return all(c.holds for c in self.checks)


def _fmt(v: float | None) -> str:
    if v is None:
        return "None"
    return f"{v:.2f}" if v != int(v) else str(int(v))


def _rmtree(path: Path) -> None:
    def onerror(func, p, _exc):  # git pack files are read-only on Windows
        os.chmod(p, stat.S_IWRITE)
        func(p)

    shutil.rmtree(path, onerror=onerror)


def prepare_dir(path: Path) -> None:
    """Create an empty demo directory. A non-empty directory is reused only if
    an earlier demo created it (marker file); anything else is refused."""
    if path.exists() and any(path.iterdir()):
        if not (path / MARKER).exists():
            raise FileExistsError(f"{path} is not empty and was not created by `vannus demo`; choose another --data-dir")
        _rmtree(path)
    path.mkdir(parents=True, exist_ok=True)
    (path / MARKER).write_text("created by vannus demo\n", encoding="utf-8")


def _receipts(cfg: Config, wr: str) -> list[dict]:
    o, l = f"table:{cfg.estate_catalog}.sales.orders", f"table:{cfg.estate_catalog}.sales.order_lines"
    join = {"metric": "order_value", "metric_rev": "initial", "sources": [o, l], "join_key": "order_id",
            "strategy": "join", "row_filters": [], "unit_conversion": "none"}
    exists = dict(join, strategy="exists")
    check_fail = {"receipt_id": "rcpt-p4-1", "work_ref": wr, "kind": "check", "check_id": "chk-order-value-green",
                  "artifact_rev": "rev-1", "plan": join, "outcome": "fail"}
    return [
        check_fail,
        {"receipt_id": "rcpt-p4-2", "work_ref": wr, "kind": "review", "check_id": None,
         "artifact_rev": "rev-2", "plan": None, "outcome": "accepted"},
        {"receipt_id": "rcpt-p4-3", "work_ref": wr, "kind": "check", "check_id": "chk-order-value-green",
         "artifact_rev": "rev-2", "plan": exists, "outcome": "pass"},
        dict(check_fail),  # a duplicate line
        {"receipt_id": "rcpt-x-1", "work_ref": "wr-never-issued", "kind": "check", "check_id": "chk-other",
         "artifact_rev": "rev-9", "plan": join, "outcome": "fail"},
    ]


def _claim(about: list[str], predicate: str, value: str, domain: str, statement: str,
           check_sql: str | None = None, qualifiers: dict | None = None) -> dict:
    c = {"about": about, "predicate": predicate, "value": value, "qualifiers": qualifiers or {},
         "domain": domain, "statement": statement, "how_known": "query_result"}
    if check_sql:
        c["check_sql"] = check_sql
    return c


def _note(wr: str, claim: dict) -> dict:
    return {"note_version": 1, "work_ref": wr, "purpose": "analysis", "assets": list(claim["about"]),
            "claims": [claim], "gaps": []}


def run_demo(data_dir: Path, evidence_path: Path | None, say: Callable[[str], None] = print) -> DemoResult:
    data_dir = Path(data_dir).resolve()
    prepare_dir(data_dir)
    clock = Clock(datetime(2026, 1, 12, 9, 0, 0))
    cfg = load_config(None, data_dir=data_dir)
    e = cfg.estate_catalog
    result = DemoResult()
    md: list[str] = []

    def check(n: int, title: str, holds: bool, detail: str) -> None:
        result.checks.append(Check(n, title, bool(holds), detail))
        say(f"  [{'ok' if holds else 'FAILED'}] behaviour {n}: {title} - {detail}")

    def section(title: str, text: str = "") -> None:
        say("")
        say(f"== {title}")
        if text:
            say(f"   {text}")

    tasks = load_tasks()
    by_id = {t.task_id: t for t in tasks}

    # -- 1. setup -------------------------------------------------------------------
    section("Setup", "build the synthetic estate, open the store, extract observed rows")
    build_estate(cfg, now=clock.tick())
    store = open_store(cfg)
    try:
        init_store(store, cfg, now=clock.tick())
        first = extract_all(store, cfg, now=clock.tick())
        second = extract_all(store, cfg, now=clock.tick())
        server = ContextServer(store, cfg, LocalAuth(cfg), clock=clock.now)
        n_obs = store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.node WHERE truth_class = 'observed' AND valid_to IS NULL")
        n_edges = store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.edge WHERE truth_class = 'observed' AND valid_to IS NULL")
        check(3, "extraction is observed and idempotent", sum(second.added.values()) == 0 and sum(second.closed.values()) == 0
              and n_obs > 0, f"first run added {sum(first.added.values())} rows; second run added {sum(second.added.values())}, closed {sum(second.closed.values())}")

        def run_all(channel: str = "stable") -> dict[str, TaskResult]:
            return {t.task_id: run_task(server, TOKEN, t, channel=channel) for t in tasks}

        # -- 2. baseline ------------------------------------------------------------------
        section("Baseline on the genesis release")
        genesis = F.current_release(store)
        base = run_all()
        ok2 = all(base[t].value == DESIGN_BASELINE[t] for t in base) and \
            all(not base[t].passed for t in base if t != "C1") and base["C1"].passed
        check(2, "baseline is wrong", ok2, "every task returns its section 7.8 baseline; P1-P5 and H1-H6 fail, C1 passes")

        # -- 4. receipts -------------------------------------------------------------------
        section("Harvest: receipts", "a verified correction for P4 under one work ref, a duplicate line, an unmatched receipt")
        wr = [issue_work_ref(store, "analyst1", "analysis", now=clock.tick()) for _ in range(8)]
        rpath = data_dir / "receipts.jsonl"
        rpath.write_text("\n".join(json.dumps(r) for r in _receipts(cfg, wr[0])) + "\n", encoding="utf-8")
        ing1 = ingest_receipts(store, rpath, now=clock.tick())
        rows_after_1 = store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.receipt")
        ing2 = ingest_receipts(store, rpath, now=clock.tick())
        rows_after_2 = store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.receipt")
        check(4, "linking without guessing",
              (ing1.accepted, ing1.duplicates, ing1.unmatched, ing1.rejected) == (3, 1, 1, 0)
              and (ing2.accepted, ing2.unmatched, ing2.duplicates) == (0, 0, 5) and rows_after_1 == rows_after_2,
              f"first ingest {ing1}; re-run {ing2}")

        # -- 15. notes, one work ref first ---------------------------------------------------
        section("Harvest: notes", "notes arrive through submit_note; the T1 claim first from one work ref only")
        amount = f"column:{e}.sales.orders.amount"
        t1 = _claim([amount], "unit", "cents", "sales", "orders.amount is stored in cents")
        clock.tick()
        r = server.call("submit_note", _note(wr[1], t1), TOKEN)
        sigs = collect_signals(store, cfg, now=clock.tick())
        t1_sig = [s for s in sigs if s.kind == "note_claim" and s.predicate == "unit" and s.value == "cents"]
        check(15, "support thresholds hold", len(t1_sig) == 1 and t1_sig[0].state == "open",
              f"T1 claim from one work ref: signal state {t1_sig[0].state if t1_sig else 'missing'}")
        notes = [
            (wr[2], t1),
            (wr[3], _claim([f"table:{e}.sales.customers_v1"], "superseded_by", f"table:{e}.sales.customers", "sales",
                           "customers_v1 is deprecated; use customers")),
            (wr[4], _claim([f"table:{e}.sales.customers_v1"], "superseded_by", f"table:{e}.sales.customers", "sales",
                           "customers_v1 was replaced by customers")),
            (wr[5], _claim([f"column:{e}.sales.customers.customer_key", f"table:{e}.sales.customers"], "unique_key",
                           "customer_key", "sales", "customer_id repeats in customers; customer_key is unique",
                           check_sql="SELECT COUNT(*) = COUNT(DISTINCT customer_key) AND COUNT(*) > COUNT(DISTINCT customer_id) FROM {estate}.sales.customers")),
            (wr[6], _claim([f"table:{e}.sales.orders"], "soft_delete_column", "deleted_at", "sales",
                           "orders with deleted_at set are cancelled",
                           check_sql="SELECT SUM(CASE WHEN deleted_at IS NOT NULL THEN 1 ELSE 0 END) > 0 FROM {estate}.sales.orders")),
        ]
        for ref in (wr[6], wr[7]):
            notes.append((ref, _claim([f"column:{e}.inventory.stock.qty"], "unit", "pack_12", "inventory",
                                      "stock.qty counts packs of twelve")))
            notes.append((ref, _claim([amount], "unit", "currency", "sales", "orders.amount is already in currency")))
        for ref, claim in notes:
            clock.tick()
            server.call("submit_note", _note(ref, claim), TOKEN)

        # -- 5. signals and proposals ----------------------------------------------------------
        section("Loop: signals and proposals")
        sigs = collect_signals(store, cfg, now=clock.tick())
        say("   signals: " + ", ".join(f"{s.kind}:{s.predicate}={s.value} [{s.state}]" for s in sigs if s.kind != "gap"))
        pids = propose(store, cfg, now=clock.tick())
        shown = {pid: review.show(store, pid) for pid in pids}

        def pid_for(predicate: str, value: str, domain: str = "sales") -> str:
            for pid, s in shown.items():
                f = s["bundle"]["facts"][0]
                if f["predicate"] == predicate and f["value"] == value and f["domain"] == domain:
                    return pid
            raise LookupError(f"no proposal for {predicate}={value} ({domain})")

        p_t4, p_t5 = pid_for("join_role", "filter_only"), pid_for("soft_delete_column", "deleted_at")
        p_t1, p_t2, p_t3 = pid_for("unit", "cents"), pid_for("superseded_by", f"table:{e}.sales.customers"), \
            pid_for("unique_key", "customer_key")
        p_inv, p_cur = pid_for("unit", "pack_12", "inventory"), pid_for("unit", "currency", "sales")
        f4 = shown[p_t4]["bundle"]["facts"][0]
        edge = f"edge:table:{e}.sales.orders|JOINS_WITH|table:{e}.sales.order_lines"
        check(5, "verified correction drafts a fact",
              f4["about"] == [edge] and f4["qualifiers"] == {"metric": "metric:order_value"} and f4["domain"] == "sales",
              f"{p_t4}: {f4['predicate']} = {f4['value']} about {edge}, qualifiers {f4['qualifiers']}")
        fact_t4 = shown[p_t4]["fact_ids"][0]

        # -- 6. drafts are invisible -----------------------------------------------------------
        section("A draft is invisible")
        asset = server.call("get_asset", {"node_id": f"table:{e}.sales.orders"}, TOKEN)
        found = server.call("search_context", {"query": "orders join filter"}, TOKEN)
        p4_now = run_task(server, TOKEN, by_id["P4"])
        check(6, "a draft is invisible", not asset["facts"] and not any(i["truth_class"] == "asserted" for i in found["items"])
              and p4_now.value == 3600, f"get_asset facts: {len(asset['facts'])}; asserted search items: 0; P4 = {_fmt(p4_now.value)}")

        # -- 9. rejection -------------------------------------------------------------------------
        section("Rejection has no effect", "the sales-domain claim 'amount is in currency' is rejected by the reviewer")
        clock.tick()
        review.reject(store, p_cur, "reviewer", "contradicts the observed data", now=clock.now())
        after_reject = run_all()
        check(9, "rejection has no effect", F.current_release(store) == genesis and
              all(after_reject[t].value == base[t].value and after_reject[t].sql == base[t].sql for t in base),
              f"stable still {F.current_release(store)}; all 12 task outputs equal the baseline")

        # -- 7. gate ------------------------------------------------------------------------------
        section("The gate replays with controls")
        g4 = run_gate(store, cfg, p_t4)
        rows = store.query("SELECT task_id, arm, sql_text, value FROM {catalog}.loop.eval_case WHERE eval_run_id = ?",
                           [g4.eval_run_id])
        arms = {(r["task_id"], r["arm"]): r for r in rows}
        gate_tasks = sorted({r["task_id"] for r in rows})
        tagged = {"P1", "P4", "C1"}
        same_sql = all(arms[(t, "baseline")]["sql_text"] == arms[(t, "candidate")]["sql_text"] for t in gate_tasks if t not in tagged)
        check(7, "the gate replays with controls",
              g4.passed and arms[("P4", "baseline")]["value"] == 3600 and arms[("P4", "candidate")]["value"] == 1800
              and arms[("C1", "candidate")]["value"] == 4 and same_sql and not any(t.startswith("H") for t in gate_tasks),
              f"{g4.eval_run_id}: P4 {_fmt(arms[('P4', 'baseline')]['value'])} -> {_fmt(arms[('P4', 'candidate')]['value'])}, "
              f"C1 {_fmt(arms[('C1', 'candidate')]['value'])}, gate tasks {', '.join(gate_tasks)}")
        gate_rows = [(t, arms[(t, "baseline")]["value"], arms[(t, "candidate")]["value"],
                      arms[(t, "baseline")]["sql_text"] == arms[(t, "candidate")]["sql_text"]) for t in gate_tasks]

        # -- 8. harmful candidate -------------------------------------------------------------------
        section("The gate rejects a harmful candidate", "the T4 fact without its metric qualifier")
        bad = json.loads(json.dumps(shown[p_t4]["bundle"]))
        bad["facts"][0]["qualifiers"] = {}
        review.revise(store, p_t4, bad, now=clock.tick())
        g_bad = run_gate(store, cfg, p_t4)
        c1_bad = store.query("SELECT value FROM {catalog}.loop.eval_case WHERE eval_run_id = ? AND task_id = 'C1' "
                             "AND arm = 'candidate'", [g_bad.eval_run_id])[0]["value"]
        check(8, "the gate rejects a harmful candidate", not g_bad.passed and "control_changed" in g_bad.reasons,
              f"reasons {g_bad.reasons}; C1 would return {_fmt(c1_bad)}")
        review.revise(store, p_t4, shown[p_t4]["bundle"], now=clock.tick())

        # -- 10. approval binds to the digest ---------------------------------------------------------
        section("Approval binds to the digest")
        run_gate(store, cfg, p_t4)
        decisions_before = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.decision")
        try:
            review.approve(store, p_t4, "0" * 64, "reviewer", now=clock.tick())
            wrong = "accepted"
        except DigestMismatch:
            wrong = "DigestMismatch"
        decisions_after = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.decision")
        review.approve(store, p_t4, review.show(store, p_t4)["digest"], "reviewer", now=clock.tick())
        review.revise(store, p_t4, review.show(store, p_t4)["bundle"], now=clock.tick())
        try:
            publish(store, cfg, p_t4, now=clock.tick())
            voided = "published"
        except NotApproved:
            voided = "NotApproved"
        check(10, "approval binds to the digest", wrong == "DigestMismatch" and decisions_before == decisions_after
              and voided == "NotApproved", f"wrong digest -> {wrong}, {decisions_after - decisions_before} decisions recorded; "
              f"approve, revise, publish -> {voided}")

        # -- 12. stale base ----------------------------------------------------------------------------
        section("Stale base refuses", "T4 and T5 drafted on the same base; T5 gated, approved and published first, "
                "then T4 gated and approved on that old base")

        def gate_and_approve(pid: str) -> None:
            g = run_gate(store, cfg, pid)
            if not g.passed:
                raise RuntimeError(f"gate failed for {pid}: {g.reasons}")
            review.approve(store, pid, review.show(store, pid)["digest"], "reviewer", now=clock.tick())

        # T5 goes first; with T4 (a verified correction) already gated, the
        # publish order would put T4 first instead (phase 1c, OutOfOrder).
        gate_and_approve(p_t5)
        rel_t5 = publish(store, cfg, p_t5, now=clock.tick())
        gate_and_approve(p_t4)
        stable_before = F.current_release(store)
        try:
            publish(store, cfg, p_t4, now=clock.tick())
            stale = "published"
        except StaleBase:
            stale = "StaleBase"
        unchanged = F.current_release(store) == stable_before
        review.rebase(store, p_t4, now=clock.tick())
        gate_and_approve(p_t4)
        rel_t4 = publish(store, cfg, p_t4, now=clock.tick())
        check(12, "stale base refuses", stale == "StaleBase" and unchanged and rel_t4 != rel_t5,
              f"T5 -> {rel_t5}; T4 on the old base -> {stale}, channel unchanged; after rebase, gate and approval T4 -> {rel_t4}")

        # -- 11. publish changes the next task ------------------------------------------------------------
        section("Publish changes the next task")
        rel_row = store.query("SELECT * FROM {catalog}.loop.release WHERE release_id = ?", [rel_t4])[0]
        files = _git.files_in_commit(cfg.knowledge_dir, rel_row["git_commit"])
        fact_file = f"facts/{fact_t4.split(':', 1)[1]}.json"
        asset = server.call("get_asset", {"node_id": f"table:{e}.sales.orders"}, TOKEN)
        served = [f for f in asset["facts"] if f["fact_id"] == fact_t4]
        after_t4 = run_all()
        check(11, "publish changes the next task",
              fact_file in files and served and served[0]["release_id"] == rel_t4 and after_t4["P4"].passed
              and after_t4["H4"].passed and fact_t4 in after_t4["P4"].applied_fact_ids and after_t4["C1"].value == 4,
              f"{rel_t4} commit {rel_row['git_commit'][:12]} holds {fact_file}; P4 = {_fmt(after_t4['P4'].value)}, "
              f"H4 = {_fmt(after_t4['H4'].value)}, C1 = {_fmt(after_t4['C1'].value)}")

        # -- 16. rollback -----------------------------------------------------------------------------------
        section("Rollback restores", f"roll back to {rel_t5} (T5 only)")
        rel_rb = rollback(store, cfg, rel_t5, now=clock.tick())
        p4_rb, p5_rb = run_task(server, TOKEN, by_id["P4"]), run_task(server, TOKEN, by_id["P5"])
        check(16, "rollback restores", p4_rb.value == 3600 and p5_rb.value == 7,
              f"{rel_rb} equals {rel_t5}: P4 = {_fmt(p4_rb.value)}, P5 = {_fmt(p5_rb.value)}")
        rel_fwd = rollback(store, cfg, rel_t4, now=clock.tick())
        say(f"   rolled forward again: {rel_fwd} equals {rel_t4}")

        # -- 13. unrelated fact ---------------------------------------------------------------------------------
        section("Unrelated fact changes nothing", "publish the inventory fact (unit = pack_12)")
        before_inv = run_all()
        review.rebase(store, p_inv, now=clock.tick())
        g_inv = run_gate(store, cfg, p_inv)
        review.approve(store, p_inv, review.show(store, p_inv)["digest"], "reviewer", now=clock.tick())
        rel_inv = publish(store, cfg, p_inv, now=clock.tick())
        after_inv = run_all()
        check(13, "unrelated fact changes nothing", g_inv.passed and
              all(before_inv[t].sql == after_inv[t].sql for t in before_inv),
              f"gate reasons {g_inv.reasons}; {rel_inv}: all 12 sales task SQL byte-identical")

        # -- 14. every trap ---------------------------------------------------------------------------------------
        section("Every trap can be learned", "publish T1, T2 and T3 (rebase each onto the current release)")
        releases = {"T4": rel_t4, "T5": rel_t5}
        for name, pid in (("T1", p_t1), ("T2", p_t2), ("T3", p_t3)):
            review.rebase(store, pid, now=clock.tick())
            gate_and_approve(pid)
            releases[name] = publish(store, cfg, pid, now=clock.tick())
            say(f"   {name} -> {releases[name]}")
        final = run_all()
        check(14, "every trap can be learned", all(final[t].passed for t in final),
              "P1-P5, H1-H6 and C1 pass on " + F.current_release(store))

        # held-out measurement (plan fixed before the run)
        plan = data_dir / "plan.toml"
        plan.write_text('tasks = ["H1", "H2", "H3", "H4", "H5", "H6"]\nruns_per_task = 1\nmin_gain = 3\n'
                        'client = "deterministic"\n', encoding="utf-8")
        mrep = measure(store, cfg, plan, now=clock.tick())
        say(f"   held-out: genesis {mrep.baseline_passed}/{mrep.runs}, stable {mrep.release_passed}/{mrep.runs}, "
            f"wrong->right {mrep.wrong_to_right}, right->wrong {mrep.right_to_wrong}")

        # -- 17. stop -------------------------------------------------------------------------------------------------
        section("Stop is immediate and separate")
        releases_before = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release")
        stop(store, fact_t4, "demo: withdraw the join rule", now=clock.tick())
        p4_stop = run_task(server, TOKEN, by_id["P4"])
        lift(store, fact_t4, now=clock.tick())
        p4_lift = run_task(server, TOKEN, by_id["P4"])
        releases_after = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release")
        check(17, "stop is immediate and separate", p4_stop.value == 3600 and p4_lift.value == 1800
              and releases_before == releases_after, f"stopped: P4 = {_fmt(p4_stop.value)}; lifted: P4 = {_fmt(p4_lift.value)}; "
              f"no new release")

        # -- 18. change makes facts stale ---------------------------------------------------------------------------
        section("Change makes facts stale", "rename sales.customers.customer_key to ckey, then extract and verify")
        fact_t3 = review.show(store, p_t3)["fact_ids"][0]
        rename_column(cfg, "sales.customers", "customer_key", "ckey")
        ext = extract_all(store, cfg, now=clock.tick())
        ver = verify(store, cfg, now=clock.tick())
        asset = server.call("get_asset", {"node_id": f"table:{e}.sales.customers"}, TOKEN)
        p3_after = run_task(server, TOKEN, by_id["P3"])
        check(18, "change makes facts stale", fact_t3 in ver.stale_ids and not any(f["fact_id"] == fact_t3 for f in asset.get("facts", []))
              and p3_after.value == 4400, f"extract added {sum(ext.added.values())}, closed {sum(ext.closed.values())}; "
              f"verify checked {ver.checked}, stale {ver.stale_ids}; P3 = {_fmt(p3_after.value)}")

        unmatched = store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.receipt WHERE NOT matched")
        total_receipts = store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.receipt")
        rel_rows = store.query("SELECT release_id, parent_id, kind, proposal_id, git_commit, created_at "
                               "FROM {catalog}.loop.release ORDER BY release_id")
        n_calls = store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.context_call")

        if evidence_path is not None:
            md += [
                "# Evidence: phase 1a demo",
                "",
                "Written by `uv run vannus demo`. Every value below was read from the run; the run uses a fixed clock "
                "starting 2026-01-12 09:00 UTC, so release ids, digests and commits repeat across runs. "
                "**Maturity: emulated.** The planner is the deterministic client of DESIGN §7.7, the reviewer is "
                "this script, and the estate is synthetic.",
                "",
                "## Behaviours checked",
                "",
                "| # | Behaviour (DESIGN §7.9) | Holds | Observed |",
                "|---|---|---|---|",
                *[f"| {c.behaviour} | {c.title} | {'yes' if c.holds else '**no**'} | {c.detail.replace('|', '/')} |"
                  for c in sorted(result.checks, key=lambda c: c.behaviour)],
                "",
                "## Before and after",
                "",
                f"Before: the genesis release `{genesis}` (observed rows only). After: `{releases['T3']}`, with "
                "T1–T5 and the inventory fact approved. Expected values are the hidden `expected` field of "
                "`vannus/bench/tasks.yml`.",
                "",
                "| Task | Split | §7.8 baseline | Before | After | Expected | Before passes | After passes | Facts applied after |",
                "|---|---|---|---|---|---|---|---|---|",
                *[f"| {t.task_id} | {t.split} | {DESIGN_BASELINE[t.task_id]} | {_fmt(base[t.task_id].value)} | "
                  f"{_fmt(final[t.task_id].value)} | {_fmt(t.expected)} | {'yes' if base[t.task_id].passed else 'no'} | "
                  f"{'yes' if final[t.task_id].passed else 'no'} | {len(final[t.task_id].applied_fact_ids)} |" for t in tasks],
                "",
                "## Held-out measurement",
                "",
                f"Plan: tasks H1–H6, 1 run each, min_gain 3, deterministic client. Arms: genesis `{genesis}` and "
                f"stable `{releases['T3']}`.",
                "",
                "| Tasks | Runs per arm | Passed on genesis | Passed on stable | Wrong→right | Right→wrong |",
                "|---|---|---|---|---|---|",
                f"| {mrep.n_tasks} | {mrep.runs} | {mrep.baseline_passed} | {mrep.release_passed} | {mrep.wrong_to_right} | {mrep.right_to_wrong} |",
                "",
                "These held-out tasks were designed together with the traps, so this is a check of the mechanism, "
                "not a measure of value; phase 1b measures value with a real agent.",
                "",
                "## Harvest",
                "",
                f"- Receipts ingested: first run {ing1.accepted} accepted, {ing1.duplicates} duplicate, "
                f"{ing1.unmatched} unmatched, {ing1.rejected} rejected; re-run {ing2.accepted} accepted, "
                f"{ing2.duplicates} duplicates, {ing2.unmatched} unmatched.",
                f"- Unmatched share: {unmatched} of {total_receipts} stored receipts carry no issued work ref and "
                "never produce a signal.",
                f"- Context-server calls logged: {n_calls} (including the gate's and the measurement's own calls).",
                "",
                "## Gate replay of the T4 proposal",
                "",
                f"Eval run `{g4.eval_run_id}`: practice and control tasks only, base release and candidate channel.",
                "",
                "| Task | Base value | Candidate value | Same SQL |",
                "|---|---|---|---|",
                *[f"| {t} | {_fmt(b)} | {_fmt(c)} | {'yes' if s else 'no'} |" for t, b, c, s in gate_rows],
                "",
                f"Revised without its metric qualifier, the same fact failed with {g_bad.reasons}: C1 would return "
                f"{_fmt(c1_bad)} instead of 4.",
                "",
                "## Releases",
                "",
                "| Release | Parent | Kind | Proposal | Commit |",
                "|---|---|---|---|---|",
                *[f"| {r['release_id']} | {r['parent_id'] or ''} | {r['kind']} | {r['proposal_id'] or ''} | "
                  f"{(r['git_commit'] or '')[:12]} |" for r in rel_rows],
                "",
                f"The rollback `{rel_rb}` restored `{rel_t5}` (T5 only): P4 returned {_fmt(p4_rb.value)} and P5 "
                f"{_fmt(p5_rb.value)}. `{rel_fwd}` rolled forward to `{rel_t4}`.",
                "",
            ]
            evidence_path = Path(evidence_path)
            evidence_path.parent.mkdir(parents=True, exist_ok=True)
            evidence_path.write_text("\n".join(md), encoding="utf-8", newline="\n")
            result.evidence_path = evidence_path
            say("")
            say(f"Evidence written to {evidence_path}")
    finally:
        store.close()
    say(f"{sum(c.holds for c in result.checks)} of {len(result.checks)} behaviours hold.")
    return result


__all__ = ["run_demo", "DemoResult", "prepare_dir"]
