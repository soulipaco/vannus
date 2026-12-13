"""Phase 1c (C1-build Part A): the gap queue and answers, the ``answer``
signal, the publish order, ``subsumed``, three arms in ``measure``, the
estate selector, and the four new predicates' shapes. No model is called."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest
from unit_support import (AMOUNT, CUSTOMERS, ORDERS, TRAP_CLAIMS, claim, learn, make_env,
                          proposal_for, submit_trap)

from vannus.bench import load_tasks
from vannus.client.runner import run_task
from vannus.config import ESTATE_SETS, load_config
from vannus.errors import ConfigError, OutOfOrder, ValidationError
from vannus.loop import facts as F
from vannus.loop import review
from vannus.loop.gaps import answer_gap, gap_queue, group_key
from vannus.loop.gate import run_gate
from vannus.loop.order import queue
from vannus.loop.proposer import propose
from vannus.loop.release import publish
from vannus.loop.signals import collect_signals
from vannus.ontology.shapes import normalise_claim, shape_error

REVENUE = "metric:revenue_by_region"
ORDER_COUNT = "metric:order_count"
EDGE_CUST = f"edge:{ORDERS}|JOINS_WITH|{CUSTOMERS}"
CENTS = {"about": [AMOUNT], "predicate": "unit", "value": "cents", "qualifiers": {}, "domain": "sales"}


def gap(env, subject, missing, ref=None, token="tok-analyst"):
    args = {"subject": subject, "missing": missing}
    if ref:
        args["work_ref"] = ref
    assert env.server.call("report_gap", args, token)["status"] == "accepted"


def note_gap(env, subject, missing, ref):
    r = env.server.call("submit_note", {"note_version": 1, "purpose": "analysis", "work_ref": ref,
                                        "gaps": [{"subject": subject, "missing": missing}]}, "tok-analyst")
    assert r["status"] == "accepted"


def seed_gaps(env):
    """Gaps as run 1b left them: the unit of amount from two sessions, a
    metric question from one, searches without a subject, and evaluation
    traffic that must never be listed."""
    r1, r2, r3 = env.ref(), env.ref(), env.ref()
    gap(env, AMOUNT, "No approved unit for amount.", r1)
    note_gap(env, AMOUNT, "Is amount in cents or whole units?", r2)
    note_gap(env, ORDER_COUNT, "Are rows with deleted_at set counted?", r3)
    env.server.call("search_context", {"query": "zzz qqq unknown"}, "tok-analyst")
    gap(env, "unknown", "Which Fiscal calendar applies?")
    gap(env, "unknown", "which fiscal  calendar applies")
    gap(env, AMOUNT, "held-out question", None, token="tok-eval")
    return r1, r2, r3


def groups_by_key(env):
    return {g["group"]: g for g in gap_queue(env.store)}


# -- 1. the gap queue ------------------------------------------------------------------------------

def test_gap_list_groups_counts_and_sorts(env):
    seed_gaps(env)
    groups = gap_queue(env.store)
    keys = [g["group"] for g in groups]
    assert keys[:2] == [AMOUNT, ORDER_COUNT]  # most sessions first
    amount = groups[0]
    assert amount["sessions"] == 2 and amount["raised"] == 2 and len(amount["gap_ids"]) == 2
    assert amount["questions"] == ["No approved unit for amount.", "Is amount in cents or whole units?"]
    assert "held-out question" not in json.dumps(groups)  # evaluation team never listed
    assert amount["first_seen"] <= amount["last_seen"]
    # no subject: grouped by normalised question text, oldest first among equals
    q = "question:which fiscal calendar applies"
    assert keys[2:] == ["question:zzz qqq unknown", q]
    assert groups_by_key(env)[q]["raised"] == 2 and groups_by_key(env)[q]["without_work_ref"] == 2
    assert group_key("query:Revenue, by region!", None) == "question:revenue by region"


def test_cli_gap_list_and_answer(env, capsys):
    from vannus.cli import run

    seed_gaps(env)
    ids = groups_by_key(env)[ORDER_COUNT]["gap_ids"]
    env.store.close()
    data = ["--data-dir", str(env.cfg.data_dir)]
    assert run(data + ["gap", "list"]) == 0
    out = capsys.readouterr().out
    assert out.index(AMOUNT) < out.index(ORDER_COUNT) and "sessions 2" in out
    assert run(data + ["gap", "answer", *ids, "--role", "domain_owner", "--fact", "--about", ORDERS,
                       "--predicate", "soft_delete_column", "--value", "deleted_at"]) == 0
    answer = json.loads(capsys.readouterr().out)
    assert answer["outcome"] == "fact" and answer["signal_id"].startswith("sig-")
    with pytest.raises(ValidationError, match="only go with --fact"):
        run(data + ["gap", "answer", ids[0], "--role", "r", "--unknown", "--value", "x"])


# -- 2. answering ------------------------------------------------------------------------------------

def test_answer_that_fails_the_shape_check_is_refused_and_changes_nothing(env):
    seed_gaps(env)
    ids = groups_by_key(env)[AMOUNT]["gap_ids"]
    bad = [
        ({**CENTS, "about": [ORDERS]}, "invalid_shape: unit"),
        ({**CENTS, "predicate": "colour_of"}, "unknown_predicate"),
        ({**CENTS, "about": ["column:estate.sales.orders.nope"]}, "unknown_subject"),
        ({**CENTS, "predicate": "soft_delete_column", "about": [ORDERS], "value": "column:x.y.z.w"},
         "invalid_shape: soft_delete_column"),
    ]
    for fact, msg in bad:
        with pytest.raises(ValidationError, match=msg):
            answer_gap(env.store, env.cfg, ids, "domain_owner", fact=fact)
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.gap_answer") == 0
    assert groups_by_key(env)[AMOUNT]["gap_ids"] == ids


def test_answer_gated_and_published(env):
    seed_gaps(env)
    ids = groups_by_key(env)[AMOUNT]["gap_ids"]
    p1 = env.tasks()["P1"]
    assert not run_task(env.server, "tok-analyst", p1).passed
    out = answer_gap(env.store, env.cfg, ids, "domain_owner", fact=CENTS)
    assert AMOUNT not in groups_by_key(env)  # the group's gaps are closed
    sig = env.store.query("SELECT * FROM {catalog}.loop.signal WHERE signal_id = ?", [out["signal_id"]])[0]
    assert sig["kind"] == "answer" and sig["state"] == "eligible" and sig["check_passed"] is None
    assert json.loads(sig["work_refs_json"]) == sorted(f"gap:{g}" for g in ids)
    # eligible by authority, then the normal path; nothing publishes it directly
    assert F.release_items(env.store, F.current_release(env.store)) == []
    signals = collect_signals(env.store, env.cfg)
    assert signals[0].kind == "answer" and signals[0].state == "eligible"
    [pid] = propose(env.store, env.cfg)
    shown = review.show(env.store, pid)
    assert shown["bundle"]["facts"][0]["evidence"] == [{"source_system": "answer", "source_ref": out["answer_id"]}]
    assert run_gate(env.store, env.cfg, pid).passed
    review.approve(env.store, pid, shown["digest"], "domain_owner")
    rel = publish(env.store, env.cfg, pid)
    assert env.store.scalar("SELECT order_key FROM {catalog}.loop.release WHERE release_id = ?",
                            [rel]) == f"0:answer:{pid}"
    r = run_task(env.server, "tok-analyst", p1)
    assert r.passed and r.applied_fact_ids == shown["fact_ids"]


def test_answer_whose_gate_fails_and_rejection_reopens_the_gaps(env):
    seed_gaps(env)
    ids = groups_by_key(env)[AMOUNT]["gap_ids"]
    answer_gap(env.store, env.cfg, ids, "domain_owner", fact={**CENTS, "value": "pack_12"})
    collect_signals(env.store, env.cfg)
    [pid] = propose(env.store, env.cfg)
    g = run_gate(env.store, env.cfg, pid)
    assert not g.passed and g.reasons == ["no_fix"]
    assert review.show(env.store, pid)["state"] == "gate_failed"
    assert AMOUNT not in groups_by_key(env)
    review.reject(env.store, pid, "domain_owner", "the unit is not pack_12")
    assert groups_by_key(env)[AMOUNT]["gap_ids"] == ids  # the question is open again


def test_not_an_issue_closes_a_group_and_refuses_two_groups(env):
    seed_gaps(env)
    groups = groups_by_key(env)
    q = "question:which fiscal calendar applies"
    with pytest.raises(ValidationError, match="one group"):
        answer_gap(env.store, env.cfg, [groups[q]["gap_ids"][0], groups[AMOUNT]["gap_ids"][0]], "owner",
                   not_an_issue="no")
    with pytest.raises(ValidationError, match="exactly one"):
        answer_gap(env.store, env.cfg, groups[q]["gap_ids"], "owner", not_an_issue="no", unknown=True)
    out = answer_gap(env.store, env.cfg, groups[q]["gap_ids"], "domain_owner",
                     not_an_issue="Ask analyst@example.com: calendar years only here.")
    assert out["redactions"] == 1 and "example.com" not in out["reason"]
    assert q not in groups_by_key(env)
    for gid in groups[q]["gap_ids"]:
        assert env.store.scalar("SELECT state FROM {catalog}.loop.signal WHERE signal_id = ?", [gid]) == "closed"
    # closed gaps stay closed when signals are collected again, and are not open gaps any more
    collect_signals(env.store, env.cfg)
    assert q not in groups_by_key(env)
    with pytest.raises(ValidationError, match="not an open gap"):
        answer_gap(env.store, env.cfg, groups[q]["gap_ids"], "domain_owner", unknown=True)


def test_unknown_leaves_the_gap_open_and_marks_it_seen(env):
    seed_gaps(env)
    ids = groups_by_key(env)[ORDER_COUNT]["gap_ids"]
    answer_gap(env.store, env.cfg, ids, "domain_owner", unknown=True)
    g = groups_by_key(env)[ORDER_COUNT]
    assert g["gap_ids"] == ids and g["seen_as_unknown"] is not None
    assert env.store.scalar("SELECT state FROM {catalog}.loop.signal WHERE signal_id = ?", [ids[0]]) == "open"


def test_answer_records_role_only_and_redacts(env):
    seed_gaps(env)
    ids = groups_by_key(env)[AMOUNT]["gap_ids"]
    for role in ("jane.doe@example.com", "", "   "):
        with pytest.raises(ValidationError, match="role"):
            answer_gap(env.store, env.cfg, ids, role, fact=CENTS)
    answer_gap(env.store, env.cfg, ids, "domain_owner", fact=CENTS)
    row = env.store.query("SELECT * FROM {catalog}.loop.gap_answer")[0]
    assert row["answerer_role"] == "domain_owner" and row["outcome"] == "fact"
    assert set(row) == {"answer_id", "gap_ids_json", "outcome", "claim_json", "reason", "answerer_role",
                        "redactions", "signal_id", "answered_at"}


# -- 4. publish order ------------------------------------------------------------------------------

def test_publish_order_on_overlapping_proposals(env):
    """T1 (claim with two work refs) and T5 (claim with a passing check) both
    touch the orders tasks: T5 goes first, whatever order they are gated in."""
    submit_trap(env, "T1")
    submit_trap(env, "T5")
    collect_signals(env.store, env.cfg)
    propose(env.store, env.cfg)
    t1 = proposal_for(env, "unit", "cents")
    t5 = proposal_for(env, "soft_delete_column", "deleted_at")
    for pid in (t1, t5):
        assert run_gate(env.store, env.cfg, pid).passed
        review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    listed = queue(env.store, env.cfg)
    assert [p["proposal_id"] for p in listed["proposals"]] == [t5, t1]
    assert listed["proposals"][0]["order_key"] == f"2:checked_claim:{t5}"
    assert listed["proposals"][1]["order_key"] == f"3:supported_claim:{t1}"
    assert listed["proposals"][1]["after"] == [t5] and "P1" in listed["proposals"][1]["tasks"]
    before = F.current_release(env.store)
    with pytest.raises(OutOfOrder):
        publish(env.store, env.cfg, t1)
    assert F.current_release(env.store) == before  # refused: nothing changed
    rel = publish(env.store, env.cfg, t5)
    assert env.store.scalar("SELECT order_key FROM {catalog}.loop.release WHERE release_id = ?",
                            [rel]) == f"2:checked_claim:{t5}"
    review.rebase(env.store, t1)
    assert run_gate(env.store, env.cfg, t1).passed
    review.approve(env.store, t1, review.show(env.store, t1)["digest"], "reviewer")
    publish(env.store, env.cfg, t1)


def test_order_does_not_block_proposals_that_touch_other_tasks(env):
    """The inventory fact touches no sales task, so it never waits."""
    inv = claim(["column:estate.inventory.stock.qty"], "unit", "pack_12", domain="inventory")
    env.note(inv, env.ref())
    env.note(inv, env.ref())
    submit_trap(env, "T5")
    collect_signals(env.store, env.cfg)
    propose(env.store, env.cfg)
    pinv = proposal_for(env, "unit", "pack_12", "inventory")
    t5 = proposal_for(env, "soft_delete_column", "deleted_at")
    for pid in (pinv, t5):
        run_gate(env.store, env.cfg, pid)
        review.approve(env.store, pid, review.show(env.store, pid)["digest"], "reviewer")
    publish(env.store, env.cfg, pinv)  # class 3, but overlaps nothing: accepted


# -- 5. subsumed (RUN-1B section 2) --------------------------------------------------------------------

def test_subsumed_after_rebase_in_the_run_1b_pattern(env):
    """Run 1b: unique_key on customers was published first; the join_role
    claim on orders -> customers for revenue_by_region then failed no_fix
    after its rebase, although on its original base it fixed P3."""
    jr = claim([EDGE_CUST], "join_role", "filter_only", qualifiers={"metric": REVENUE})
    env.note(TRAP_CLAIMS["T3"], env.ref())
    env.note(jr, env.ref())
    env.note(jr, env.ref())
    collect_signals(env.store, env.cfg)
    propose(env.store, env.cfg)
    t3 = proposal_for(env, "unique_key", "customer_key")
    pjr = proposal_for(env, "join_role", "filter_only")
    genesis = F.current_release(env.store)
    for pid in (t3, pjr):
        assert run_gate(env.store, env.cfg, pid).passed  # both fix P3 on genesis, as in 1b
    review.approve(env.store, t3, review.show(env.store, t3)["digest"], "reviewer")
    publish(env.store, env.cfg, t3)
    review.rebase(env.store, pjr)
    g = run_gate(env.store, env.cfg, pjr)
    assert not g.passed and g.reasons == ["no_fix", "subsumed"]
    shown = review.show(env.store, pjr)
    assert shown["state"] == "subsumed"
    assert shown["gate"]["subsumed"]["original_base_release_id"] == genesis
    assert "P3" in shown["gate"]["subsumed"]["tasks"]
    counts = queue(env.store, env.cfg)["counts"]
    assert counts["subsumed"] == 1 and counts["published"] == 1 and "gate_failed" not in counts
    # a subsumed proposal blocks nothing and is not proposed again
    assert propose(env.store, env.cfg) == []


def test_no_fix_without_rebase_stays_gate_failed(env):
    env.note(claim([AMOUNT], "unit", "pack_12"), env.ref())
    env.note(claim([AMOUNT], "unit", "pack_12"), env.ref())
    collect_signals(env.store, env.cfg)
    [pid] = propose(env.store, env.cfg)
    g = run_gate(env.store, env.cfg, pid)
    assert g.reasons == ["no_fix"] and review.show(env.store, pid)["state"] == "gate_failed"


# -- 6. three arms in measure --------------------------------------------------------------------------

THREE_ARMS = ('tasks = ["H1", "H4"]\nruns_per_task = 1\nmin_gain = 1\nclient = "agent"\n'
              'arms = [{{name = "baseline", release = "genesis"}}, {{name = "claims", release = "{claims}"}}, '
              '{{name = "answers", release = "stable"}}]\n')


def test_three_arm_plan_checks():
    from vannus.loop.measure import read_plan

    def write(text):
        p = Path("plan.toml")
        p.write_text(text, encoding="utf-8")
        return p

    plan, _ = read_plan(write(THREE_ARMS.format(claims="rel-0001")))
    assert [a["name"] for a in plan["arms"]] == ["baseline", "claims", "answers"]
    bad = [
        THREE_ARMS.format(claims="rel-0001").replace('name = "baseline"', 'name = "zero"'),
        THREE_ARMS.format(claims="rel-0001").replace('name = "claims"', 'name = "answers"'),
        THREE_ARMS.format(claims="rel-0001").replace('client = "agent"', 'client = "deterministic"'),
        'tasks = ["H1"]\nruns_per_task = 1\nmin_gain = 1\nclient = "agent"\narms = []\n',
    ]
    for text in bad:
        with pytest.raises(ValidationError):
            read_plan(write(text))


def test_three_arm_dry_run_and_the_1b_plan_unchanged(tmp_path, capsys):
    from vannus.agent_measure import dry_run
    from vannus.cli import run
    from test_agent_measure import opts

    env = make_env(tmp_path)
    claims = learn(env, "T1")["T1"]
    learn(env, "T4")
    genesis, stable = F.genesis_release(env.store), F.current_release(env.store)
    plan = tmp_path / "plan3.toml"
    plan.write_text(THREE_ARMS.format(claims=claims), encoding="utf-8")
    env.store.close()
    text = dry_run(env.cfg, plan, opts())
    rows = re.findall(r"^\s+\d+\s+1\s+(baseline|claims|answers)\s+(H\d)\s+(\S+)$", text, re.M)
    assert rows == [(a, t, r) for a, r in (("baseline", genesis), ("claims", claims), ("answers", stable))
                    for t in ("H1", "H4")]
    assert "Total: 6 sessions = 2 tasks x 3 arms x 1 runs per task" in text
    assert f"claims:   release {claims}" in text and "reported against the baseline" in text
    unknown = tmp_path / "plan_bad.toml"
    unknown.write_text(THREE_ARMS.format(claims="rel-9999"), encoding="utf-8")
    # a dry run may come before the release it names (the claims arm); it says so, and a real run refuses
    assert "unknown release rel-9999" in dry_run(env.cfg, unknown, opts())
    from vannus.agent_measure import _prepare

    with pytest.raises(ValidationError, match="unknown release"):
        _prepare(env.cfg, unknown, None)
    # the 1b plan: two arms, the same lines as before phase 1c
    repo = Path(__file__).resolve().parents[2]
    assert run(["--data-dir", str(tmp_path / "x"), "measure", "--plan", str(repo / "bench" / "plan.full.toml"),
                "--model", "m", "--dry-run", "--agent-cli", "claude"]) == 0
    out = capsys.readouterr().out
    assert "baseline: genesis release <genesis" in out and "release:  stable, pinned at the start" in out
    assert "reported against the baseline" not in out
    assert "Total: 36 sessions = 6 tasks x 2 arms x 3 runs per task" in out


def test_three_arm_measure_end_to_end_with_stub(tmp_path):
    from vannus.agent_measure import run_agent_measure
    from vannus.store import open_store
    from test_agent_measure import MeasureStub, opts

    env = make_env(tmp_path, note_preview="none", usage_source="client_output")
    claims = learn(env, "T1")["T1"]
    learn(env, "T4")
    genesis, stable = F.genesis_release(env.store), F.current_release(env.store)
    env.store.close()
    plan = tmp_path / "plan3.toml"
    plan.write_text(THREE_ARMS.format(claims=claims), encoding="utf-8")
    stub = MeasureStub()
    summary = run_agent_measure(env.cfg, plan, opts(), launcher=stub)
    assert len(stub.calls) == 6
    want = {"baseline": genesis, "claims": claims, "answers": stable}
    assert summary["releases"] == want
    recs = [json.loads(x) for x in Path(summary["records"]).read_text(encoding="utf-8").splitlines()]
    assert [(r["arm"], r["task_id"]) for r in recs] == [(a, t) for a in want for t in ("H1", "H4")]
    for r in recs:
        assert stub.seen[r["work_ref"]] == want[r["arm"]]
    arms = summary["arms_against_baseline"]
    assert set(arms) == {"claims", "answers"}
    for name in arms:
        assert arms[name]["release"] == want[name]
        assert arms[name]["report"]["wrong_to_right"] == 2 and arms[name]["tasks_moved_fail_to_pass"] == ["H1", "H4"]
    assert summary["report"] == arms["answers"]["report"]
    store = open_store(env.cfg)
    try:
        metrics = {r["metric"]: r["proposal_id"] for r in store.query(
            "SELECT metric, proposal_id FROM {catalog}.loop.effect")}
        assert metrics == {"heldout_pass_rate_agent:claims": claims, "heldout_pass_rate_agent:answers": stable}
    finally:
        store.close()


# -- 7. estate selector -----------------------------------------------------------------------------------

def test_estate_selector(monkeypatch, tmp_path):
    cfg = load_config(None, data_dir=tmp_path / "d")
    assert cfg.estate_set == "estate1"
    assert (cfg.estate_package, cfg.tasks_package) == ("vannus.estate", "vannus.bench")
    with pytest.raises(ConfigError, match="estate_set"):
        load_config(None, estate_set="estate3")
    # estate2 is written by another lane; until its package exists, selecting it fails clearly
    monkeypatch.setitem(ESTATE_SETS, "estate2", ("vannus.estate2_not_here", "vannus.estate2_not_here"))
    with pytest.raises(ConfigError, match="vannus.estate2_not_here"):
        load_config(None, estate_set="estate2")
    # the selector is what every reader follows: point it at estate1's packages under another name
    monkeypatch.setitem(ESTATE_SETS, "estate2", ("vannus.estate", "vannus.bench"))
    env = make_env(tmp_path / "e2", estate_set="estate2")
    try:
        assert env.cfg.estate_set == "estate2"
        assert [t.task_id for t in load_tasks(cfg=env.cfg)] == [t.task_id for t in load_tasks()]
        assert env.server.auth.resolve("tok-analyst").name == "analyst1"
        assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.ontology.node WHERE node_id = 'metric:order_value'")
    finally:
        env.store.close()


def test_estate1_reads_the_same_files_as_before(env):
    """estate_set = estate1 changes nothing: same tasks, traps and principals."""
    from vannus.estate.build import load_traps

    assert load_traps(env.cfg) == load_traps()
    assert load_tasks(cfg=env.cfg) == load_tasks()


# -- new predicates (decision #30), shape validator and submit_note ---------------------------------------

def test_new_predicate_shapes():
    date_col = "column:estate.sales.orders.deleted_at"
    ok = lambda c, **kw: shape_error(c, **kw) is None  # noqa: E731
    fy = claim([date_col], "fiscal_year_start", "04-01")
    assert ok(fy) and ok(fy, column_type=lambda _c: "DATE")
    assert not ok(fy, column_type=lambda _c: "INTEGER")
    for v in ("4-01", "13-01", "02-30", "02-29", "04/01"):
        assert not ok({**fy, "value": v}), v
    assert not ok({**fy, "about": [ORDERS]}) and not ok({**fy, "qualifiers": {"metric": "metric:order_value"}})

    ev = claim([AMOUNT], "excluded_values", '["X2","X1"]')
    assert not ok(ev)  # not in stored form
    assert normalise_claim(ev)["value"] == '["X1","X2"]' and ok(normalise_claim(ev))
    assert normalise_claim({**ev, "value": "[3, 1, 3]"})["value"] == '["1","3"]'
    assert ok({**normalise_claim(ev), "qualifiers": {"metric": "metric:order_value"}})
    for v in ("X1", "[]", '[""]', '{"a": 1}'):
        assert not ok(normalise_claim({**ev, "value": v})), v

    va = claim([AMOUNT], "value_alias", "NE", qualifiers={"alias": "N"})
    assert ok(va)
    assert not ok({**va, "qualifiers": {}}) and not ok({**va, "qualifiers": {"alias": "NE"}})
    assert not ok({**va, "qualifiers": {"alias": "N", "metric": "metric:order_value"}})

    no = claim(["metric:order_value"], "net_of", "deleted_at")
    assert ok(no) and ok(no, measure_columns=lambda _m: ["amount", "deleted_at"])
    assert not ok(no, measure_columns=lambda _m: ["amount"]) and not ok(no, measure_columns=lambda _m: None)
    assert not ok({**no, "about": [AMOUNT]}) and not ok({**no, "value": "column:estate.sales.orders.amount"})


def test_submit_note_accepts_new_predicates_and_stores_the_list_form(env):
    def send(c):
        return env.server.call("submit_note", {"note_version": 1, "purpose": "analysis", "claims": [c]},
                               "tok-analyst")

    r = send(claim([AMOUNT], "excluded_values", "[900, 1200]"))
    assert r["rejected_claims"] == []
    stored = json.loads(env.store.scalar("SELECT claims_json FROM {catalog}.harvest.note WHERE note_id = ?",
                                         [r["note_id"]]))
    assert stored[0]["value"] == '["1200","900"]'
    assert send(claim([AMOUNT], "value_alias", "a", qualifiers={"alias": "b"}))["rejected_claims"] == []
    assert send(claim(["metric:order_value"], "net_of", "deleted_at"))["rejected_claims"] == []
    bad = send(claim(["metric:order_value"], "net_of", "color"))  # not on the measure table
    assert bad["rejected_claims"][0]["reason"] == "invalid_shape"
    bad = send(claim(["column:estate.sales.orders.amount"], "fiscal_year_start", "04-01"))  # not a date column
    assert bad["rejected_claims"][0]["reason"] == "invalid_shape"


def test_old_store_is_migrated_and_stays_readable(tmp_path):
    """A store made before phase 1c (no order_key, no gap_answer) opens,
    lists its gaps and keeps its releases."""
    from vannus.store import open_store

    env = make_env(tmp_path)
    learn(env, "T5")
    env.store.execute("DROP TABLE {catalog}.loop.gap_answer")
    env.store.execute("ALTER TABLE {catalog}.loop.release DROP COLUMN order_key")
    releases = env.store.query("SELECT release_id, kind FROM {catalog}.loop.release ORDER BY release_id")
    cfg = env.cfg
    env.store.close()
    store = open_store(cfg)
    try:
        assert store.query("SELECT release_id, kind FROM {catalog}.loop.release ORDER BY release_id") == releases
        assert store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release WHERE order_key IS NULL") == 2
        assert gap_queue(store) == []
    finally:
        store.close()


def test_baseline_only_plan_with_stub(tmp_path):
    """A headroom plan (PHASE-1C section 4): the baseline arm alone, and the
    tasks it already passes."""
    from vannus.agent_measure import run_agent_measure
    from test_agent_measure import MeasureStub, opts

    env = make_env(tmp_path, note_preview="none", usage_source="client_output")
    env.store.close()
    plan = tmp_path / "headroom.toml"
    plan.write_text('tasks = ["H1", "H4"]\nruns_per_task = 1\nmin_gain = 0\nclient = "agent"\n'
                    'arms = [{name = "baseline", release = "genesis"}]\n', encoding="utf-8")
    stub = MeasureStub()
    summary = run_agent_measure(env.cfg, plan, opts(), launcher=stub)
    assert len(stub.calls) == 2 and summary["releases"] == {"baseline": "rel-0000"}
    assert summary["arms_against_baseline"] == {} and summary["baseline_tasks_passed"] == []
