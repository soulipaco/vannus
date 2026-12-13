import copy
import json

import pytest
from unit_support import (AMOUNT, CUSTOMERS, CUSTOMERS_V1, EDGE_T4, LINES, ORDERS, TRAP_CLAIMS, claim,
                          correction_receipts, learn, plan_desc, proposal_for, ship, submit_trap)

from vannus import _git
from vannus.client.runner import run_task
from vannus.errors import DigestMismatch, NotApproved, StaleBase, ValidationError
from vannus.harvest.receipts import ingest_receipts
from vannus.loop import facts as F
from vannus.loop import review
from vannus.loop.bundle import bundle_digest, validate_bundle
from vannus.loop.gate import run_gate
from vannus.loop.proposer import propose
from vannus.loop.release import lift, publish, rollback, stop
from vannus.loop.signals import _correction_fact, collect_signals
from vannus.ontology.verify import verify


def value(env, task_id):
    return run_task(env.server, "tok-analyst", env.tasks()[task_id]).value


def t4_proposal(env):
    wr = env.ref()
    ingest_receipts(env.store, env.receipts(correction_receipts(wr, plan_desc(), plan_desc(strategy="exists"))))
    collect_signals(env.store, env.cfg)
    propose(env.store, env.cfg)
    return proposal_for(env, "join_role", "filter_only")


@pytest.mark.parametrize("before,after,expected", [
    (plan_desc(), plan_desc(strategy="exists"),
     {"about": [EDGE_T4], "predicate": "join_role", "value": "filter_only",
      "qualifiers": {"metric": "metric:order_value"}, "domain": "sales"}),
    (plan_desc(metric="revenue_by_region", sources=[ORDERS, CUSTOMERS], join_key="customer_id"),
     plan_desc(metric="revenue_by_region", sources=[ORDERS, CUSTOMERS], join_key="customer_key"),
     {"about": ["column:estate.sales.customers.customer_key", CUSTOMERS], "predicate": "unique_key",
      "value": "customer_key", "qualifiers": {}, "domain": "sales"}),
    (plan_desc(), plan_desc(row_filters=["deleted_at"]),
     {"about": [ORDERS], "predicate": "soft_delete_column", "value": "deleted_at", "qualifiers": {}, "domain": "sales"}),
    (plan_desc(), plan_desc(unit="cents_to_currency"),
     {"about": [AMOUNT], "predicate": "unit", "value": "cents", "qualifiers": {}, "domain": "sales"}),
    (plan_desc(metric="revenue_by_region", sources=[ORDERS, CUSTOMERS_V1], join_key="customer_id"),
     plan_desc(metric="revenue_by_region", sources=[ORDERS, CUSTOMERS], join_key="customer_id"),
     {"about": [CUSTOMERS_V1], "predicate": "superseded_by", "value": CUSTOMERS, "qualifiers": {}, "domain": "sales"}),
    (plan_desc(), plan_desc(strategy="exists", row_filters=["deleted_at"]), None),
])
def test_correction_maps_one_field(env, before, after, expected):
    assert _correction_fact(env.store, env.cfg, before, after) == expected


def test_signal_thresholds(env):
    env.note(TRAP_CLAIMS["T1"], env.ref())
    env.note(TRAP_CLAIMS["T2"], None)
    env.note(TRAP_CLAIMS["T2"], "wr-not-issued")
    sigs = {s.predicate: s for s in collect_signals(env.store, env.cfg) if s.kind == "note_claim"}
    assert sigs["unit"].state == "open" and sigs["superseded_by"].state == "open"
    env.note(TRAP_CLAIMS["T1"], env.ref())
    sigs = {s.predicate: s for s in collect_signals(env.store, env.cfg) if s.kind == "note_claim"}
    assert sigs["unit"].state == "eligible" and len(sigs["unit"].work_refs) == 2
    env.note(TRAP_CLAIMS["T5"], env.ref())  # one work ref, but its check passes
    sigs = {s.predicate: s for s in collect_signals(env.store, env.cfg) if s.kind == "note_claim"}
    assert sigs["soft_delete_column"].state == "eligible" and sigs["soft_delete_column"].check_passed is True


def test_failing_check_is_not_enough(env):
    bad = claim([ORDERS], "soft_delete_column", "deleted_at",
                check_sql="SELECT COUNT(*) = 0 FROM {estate}.sales.orders")
    env.note(bad, env.ref())
    (s,) = [s for s in collect_signals(env.store, env.cfg) if s.kind == "note_claim"]
    assert s.state == "open" and s.check_passed is False


def test_unmatched_receipts_never_signal(env):
    ingest_receipts(env.store, env.receipts(correction_receipts("wr-unknown", plan_desc(), plan_desc(strategy="exists"))))
    assert [s for s in collect_signals(env.store, env.cfg) if s.kind == "correction"] == []


def test_proposal_bundle_and_digest(env):
    pid = t4_proposal(env)
    s = review.show(env.store, pid)
    assert s["state"] == "drafted" and s["rev"] == 1
    assert s["bundle"]["base_release_id"] == "rel-0000" and s["digest"] == bundle_digest(s["bundle"])
    f = s["bundle"]["facts"][0]
    assert set(f) == {"about", "predicate", "value", "qualifiers", "domain", "statement", "check_sql", "evidence"}
    assert [e["source_system"] for e in f["evidence"]] == ["receipt"] * 3
    assert s["fact_ids"] == [F.fact_id(f)] and s["fact_ids"][0].startswith("fact:")
    assert propose(env.store, env.cfg) == []  # nothing new


def test_bundle_schema():
    good = {"bundle_version": 1, "base_release_id": "rel-0000",
            "facts": [{"about": [ORDERS], "predicate": "soft_delete_column", "value": "deleted_at", "qualifiers": {},
                       "domain": "sales", "statement": "s", "check_sql": None, "evidence": []}]}
    validate_bundle(good)
    for mutate in (lambda b: b.pop("facts"), lambda b: b.update(extra=1), lambda b: b["facts"][0].pop("check_sql"),
                   lambda b: b["facts"][0].update(fact_id="fact:x"), lambda b: b["facts"][0].update(statement=""),
                   lambda b: b["facts"][0].update(qualifiers={"team": "x"}), lambda b: b.update(bundle_version=2),
                   lambda b: b["facts"][0]["evidence"].append({"source_system": "chat", "source_ref": "x"})):
        b = copy.deepcopy(good)
        mutate(b)
        with pytest.raises(ValidationError):
            validate_bundle(b)


def test_draft_invisible_gate_and_publish(env):
    pid = t4_proposal(env)
    assert env.server.call("get_asset", {"node_id": ORDERS}, "tok-analyst")["facts"] == []
    assert value(env, "P4") == 3600
    g = run_gate(env.store, env.cfg, pid)
    assert g.passed and g.reasons == []
    rows = env.store.query("SELECT DISTINCT task_id FROM {catalog}.loop.eval_case WHERE eval_run_id = ?", [g.eval_run_id])
    assert sorted(r["task_id"] for r in rows) == ["C1", "P1", "P2", "P3", "P4", "P5"]
    review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    rid = publish(env.store, env.cfg, pid)
    fid = review.show(env.store, pid)["fact_ids"][0]
    commit = env.store.scalar("SELECT git_commit FROM {catalog}.loop.release WHERE release_id = ?", [rid])
    assert f"facts/{fid[5:]}.json" in _git.files_in_commit(env.cfg.knowledge_dir, commit)
    served = env.server.call("get_asset", {"node_id": LINES}, "tok-analyst")["facts"]
    assert [(f["fact_id"], f["release_id"]) for f in served] == [(fid, rid)]
    r = run_task(env.server, "tok-analyst", env.tasks()["H4"])
    assert r.passed and r.applied_fact_ids == [fid]
    assert value(env, "C1") == 4
    hits = env.server.call("search_context", {"query": "filter-only order_value"}, "tok-analyst")["items"]
    assert any(i["truth_class"] == "asserted" and i["id"] == fid for i in hits)


def test_harmful_revision_fails_gate(env):
    pid = t4_proposal(env)
    b = review.show(env.store, pid)["bundle"]
    b["facts"][0]["qualifiers"] = {}
    assert review.revise(env.store, pid, b) == 2
    g = run_gate(env.store, env.cfg, pid)
    assert not g.passed and g.reasons == ["control_changed"]
    b2 = copy.deepcopy(b)
    b2["base_release_id"] = "rel-9999"
    with pytest.raises(ValidationError):
        review.revise(env.store, pid, b2)


def test_digest_binding_and_void_on_revise(env):
    pid = t4_proposal(env)
    with pytest.raises(NotApproved):
        review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")  # not gated yet
    run_gate(env.store, env.cfg, pid)
    with pytest.raises(DigestMismatch):
        review.approve(env.store, pid, "0" * 64, "reviewer")
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.decision") == 0
    review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    review.revise(env.store, pid, review.show(env.store, pid)["bundle"])
    with pytest.raises(NotApproved):
        publish(env.store, env.cfg, pid)
    assert F.current_release(env.store) == "rel-0000"


def test_reject_has_no_effect(env):
    pid = t4_proposal(env)
    review.reject(env.store, pid, "reviewer", "not convinced")
    assert review.show(env.store, pid)["state"] == "rejected"
    assert F.current_release(env.store) == "rel-0000" and value(env, "P4") == 3600
    with pytest.raises(ValidationError):
        review.reject(env.store, pid, "reviewer", "again")


def test_stale_base_then_rebase(env):
    submit_trap(env, "T5")
    pid4 = t4_proposal(env)
    pid5 = proposal_for(env, "soft_delete_column", "deleted_at")
    assert review.show(env.store, pid4)["bundle"]["base_release_id"] == review.show(env.store, pid5)["bundle"][
        "base_release_id"]
    # T5 first: gated and approved before T4 is, so the publish order (phase 1c) lets it go
    for pid in (pid5,):
        assert run_gate(env.store, env.cfg, pid).passed
        review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    r1 = publish(env.store, env.cfg, pid5)
    assert run_gate(env.store, env.cfg, pid4).passed  # still on the old base
    review.approve(env.store, pid4, review.show(env.store, pid4)["digest"], "reviewer")
    n = env.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release")
    with pytest.raises(StaleBase):
        publish(env.store, env.cfg, pid4)
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release") == n and F.current_release(env.store) == r1
    assert review.rebase(env.store, pid4) == 2
    assert review.show(env.store, pid4)["state"] == "drafted"
    r2 = ship(env, pid4)
    assert r2 == "rel-0002" and value(env, "H6") == 1900


def test_rollback_stop_lift(env):
    rel = learn(env, "T5", "T4")
    assert value(env, "P4") == 1800
    rollback(env.store, env.cfg, rel["T5"])
    assert value(env, "P4") == 3600 and value(env, "P5") == 7
    rollback(env.store, env.cfg, rel["T4"])
    fid = [f for f in F.served_facts(env.store, F.current_release(env.store)) if f["predicate"] == "join_role"][0]["fact_id"]
    n = env.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release")
    stop(env.store, fid, "test")
    assert value(env, "P4") == 3600
    lift(env.store, fid)
    assert value(env, "P4") == 1800
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release") == n
    with pytest.raises(ValidationError):
        rollback(env.store, env.cfg, "rel-9999")


def test_every_trap_in_any_order(env):
    learn(env, "T2", "T3", "T1", "T5", "T4")
    results = {tid: run_task(env.server, "tok-analyst", t) for tid, t in env.tasks().items()}
    assert all(r.passed for r in results.values()), {k: r.value for k, r in results.items()}


def test_unrelated_fact_changes_no_sql(env):
    before = {tid: run_task(env.server, "tok-analyst", t).sql for tid, t in env.tasks().items()}
    inv = claim(["column:estate.inventory.stock.qty"], "unit", "pack_12", domain="inventory")
    env.note(inv, env.ref())
    env.note(inv, env.ref())
    collect_signals(env.store, env.cfg)
    (pid,) = propose(env.store, env.cfg)
    g = run_gate(env.store, env.cfg, pid)
    assert g.passed and g.reasons == ["no_tagged_tasks"]
    review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    publish(env.store, env.cfg, pid)
    assert {tid: run_task(env.server, "tok-analyst", t).sql for tid, t in env.tasks().items()} == before


def test_disagreement_is_data(env):
    learn(env, "T1")
    fin = claim([AMOUNT], "unit", "currency", domain="finance_reporting")
    same = claim([AMOUNT], "unit", "currency", domain="sales")
    for c in (fin, fin, same, same):
        env.note(c, env.ref())
    collect_signals(env.store, env.cfg)
    propose(env.store, env.cfg)
    p_fin = proposal_for(env, "unit", "currency", "finance_reporting")
    assert ship(env, p_fin)
    facts = env.server.call("get_asset", {"node_id": ORDERS}, "tok-analyst")["facts"]
    assert sorted((f["value"], f["domain"]) for f in facts) == [("cents", "sales"), ("currency", "finance_reporting")]
    assert run_task(env.server, "tok-analyst", env.tasks()["P1"]).passed
    p_same = proposal_for(env, "unit", "currency", "sales")
    review.rebase(env.store, p_same)
    g = run_gate(env.store, env.cfg, p_same)
    assert not g.passed and "contradiction" in g.reasons
    fid = review.show(env.store, p_same)["fact_ids"][0]
    assert env.store.scalar("SELECT status FROM {catalog}.ontology.node WHERE node_id = ?", [fid]) == "candidate"


def test_automatic_gate_reasons(env):
    pid = t4_proposal(env)
    b = review.show(env.store, pid)["bundle"]
    cases = [
        ({"predicate": "unit", "value": "cents"}, "invalid_type"),
        ({"about": ["table:estate.sales.nope"], "predicate": "soft_delete_column", "value": "deleted_at",
          "qualifiers": {}}, "unknown_subject"),
        ({"about": [ORDERS], "predicate": "soft_delete_column", "value": "deleted_at", "qualifiers": {},
          "check_sql": "SELECT 1 = 0"}, "check_failed"),
        ({"statement": "ask jane.doe@example.org"}, "personal_data"),
    ]
    for change, reason in cases:
        nb = copy.deepcopy(b)
        nb["facts"][0].update(change)
        review.revise(env.store, pid, nb)
        g = run_gate(env.store, env.cfg, pid)
        assert not g.passed and reason in g.reasons, (reason, g.reasons)


def test_verify_marks_stale(env):
    learn(env, "T5", "T3")
    assert verify(env.store, env.cfg).stale_ids == []
    from vannus.estate.build import rename_column
    from vannus.extract import extract_all
    rename_column(env.cfg, "sales.customers", "customer_key", "ckey")
    extract_all(env.store, env.cfg)
    rep = verify(env.store, env.cfg)
    assert len(rep.stale_ids) == 1 and value(env, "P3") == 4400
    env.store.execute("DELETE FROM {estate}.sales.orders WHERE deleted_at IS NOT NULL")
    rep = verify(env.store, env.cfg)
    assert len(rep.stale_ids) == 1 and value(env, "P5") == 7  # stale: served no more, and the row is gone anyway
    t5 = [r["node_id"] for r in env.store.query("SELECT node_id FROM {catalog}.ontology.node WHERE kind = 'Fact' "
                                                 "AND status = 'stale' ORDER BY node_id")]
    assert len(t5) == 2


def test_proposals_survive_json_roundtrip(env):
    pid = t4_proposal(env)
    s = review.show(env.store, pid)
    assert json.loads(json.dumps(s)) == s
