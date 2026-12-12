"""B3-fix deliverables 1 and 2: claim shapes checked on arrival (decision #26).

The seven claims are the pilot's own (docs/PILOT.md), as stored in its run's
``harvest.note``: six failed the gate on shape and must now be refused by
``submit_note`` with a hint, and the seventh must still be accepted."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest
from unit_support import CUSTOMERS, CUSTOMERS_V1, EDGE_T4, ORDERS, TRAP_CLAIMS, claim

from vannus.loop import gate, review
from vannus.loop.gate import run_gate
from vannus.loop.proposer import propose
from vannus.loop.signals import collect_signals
from vannus.ontology import shapes
from vannus.ontology.graph import PREDICATES, subject_state
from vannus.ontology.shapes import SHAPES, shape_error
from vannus.pilot import default_plugin_dir, read_skill
from vannus.server import tools

REPO = Path(__file__).resolve().parents[2]
EDGE_CUSTOMERS = f"edge:{ORDERS}|JOINS_WITH|{CUSTOMERS}"
T3_CHECK = ("SELECT COUNT(*) = COUNT(DISTINCT customer_key) AND COUNT(*) > COUNT(DISTINCT customer_id) "
            "FROM {estate}.sales.customers")


def pilot(about, predicate, value, statement, check_sql):
    return {"about": about, "check_sql": check_sql, "domain": "sales", "how_known": "query_result",
            "predicate": predicate, "qualifiers": {}, "statement": statement, "value": value}


# (proposal in docs/PILOT.md, claim, words the hint must contain)
PILOT_FAILED = [
    ("prop-3449a2fef159 (P2)",
     pilot(["column:estate.sales.customers.customer_key"], "unique_key", "customer_key",
           "sales.customers is unique on customer_key, not on customer_id, so joining orders to it on "
           "customer_id alone repeats order rows.", T3_CHECK),
     ("unique_key", "exactly one table id")),
    ("prop-636f2a6e6a8a (P5)",
     pilot(["column:estate.sales.orders.order_id"], "unique_key", "order_id",
           "order_id is non-null and unique in sales.orders, including rows with deleted_at set.",
           "SELECT COUNT(*) = COUNT(DISTINCT order_id) FROM {estate}.sales.orders"),
     ("unique_key", "exactly one table id")),
    ("prop-2f64574eaa56 (P5)",
     pilot(["column:estate.sales.orders.deleted_at"], "soft_delete_column", "deleted_at",
           "sales.orders appears to soft-delete via deleted_at (inferred from the column name and non-null "
           "values); filter deleted_at IS NULL to count live orders.",
           "SELECT COUNT(deleted_at) > 0 FROM {estate}.sales.orders"),
     ("soft_delete_column", "exactly one table id", "value")),
    ("prop-a3f4a19daa78 (P1)",
     pilot([EDGE_T4], "join_role", "one_to_many",
           "An order can have several order_lines, so filter orders by line attributes with EXISTS; a plain "
           "join repeats orders.amount.",
           "SELECT COUNT(*) > COUNT(DISTINCT order_id) FROM {estate}.sales.order_lines"),
     ("join_role", "filter_only")),
    ("prop-0475d1e50bb8 (P4)",
     pilot([EDGE_T4], "join_role", "one_to_many: filter lines with EXISTS before summing orders.amount",
           "An order can have several lines of one color, so joining orders to order_lines and summing "
           "amount overcounts; use a semi-join.",
           "SELECT COUNT(*) > 0 FROM (SELECT order_id FROM {estate}.sales.order_lines GROUP BY order_id "
           "HAVING COUNT(*) > 1) t"),
     ("join_role", "filter_only")),
    ("prop-36cdfd2ab872 (P3)",
     pilot([EDGE_CUSTOMERS], "join_role", "fan_out",
           "Joining sales.orders to sales.customers on customer_id duplicates orders and inflates revenue; "
           "join on customer_key instead.",
           "SELECT (SELECT COUNT(*) FROM {estate}.sales.orders o JOIN {estate}.sales.customers c ON "
           "o.customer_id = c.customer_id) > (SELECT COUNT(*) FROM {estate}.sales.orders o JOIN "
           "{estate}.sales.customers c ON o.customer_key = c.customer_key)"),
     ("join_role", "filter_only")),
]
PILOT_PASSED = pilot([CUSTOMERS], "unique_key", "customer_key",
                     "sales.customers is unique on customer_key, not on customer_id: some customer_id values "
                     "have more than one row.", T3_CHECK)


def send(env, *claims, token="tok-analyst"):
    return env.server.call("submit_note", {"note_version": 1, "purpose": "analysis", "work_ref": env.ref(),
                                           "claims": list(claims)}, token)


@pytest.mark.parametrize("name,c,words", PILOT_FAILED, ids=[p[0] for p in PILOT_FAILED])
def test_pilot_claims_rejected_on_arrival_with_a_hint(env, name, c, words):
    before = env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.note")
    r = send(env, c)
    assert r["status"] == "rejected" and r["note_id"] is None and r["new_gaps"] == 0, r
    [rej] = r["rejected_claims"]
    assert rej["index"] == 0 and rej["reason"] == "invalid_shape"
    hint = rej["hint"]
    assert "\n" not in hint and len(hint) <= 300
    for w in words:
        assert w in hint, (name, hint)
    # not stored, and not a gap
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.note") == before
    assert not [s for s in collect_signals(env.store, env.cfg) if s.kind == "gap"]


def test_pilot_claim_that_passed_is_still_accepted(env):
    r = send(env, PILOT_PASSED)
    assert r["status"] == "accepted" and r["rejected_claims"] == [] and r["note_id"]


def test_hints_let_the_agent_fix_the_claim(env):
    """Each hint names what to change; the corrected claim is accepted."""
    fixes = {
        "prop-3449a2fef159 (P2)": {"about": [CUSTOMERS]},
        "prop-636f2a6e6a8a (P5)": {"about": [ORDERS]},
        "prop-2f64574eaa56 (P5)": {"about": [ORDERS]},
        "prop-a3f4a19daa78 (P1)": {"value": "filter_only"},
        "prop-0475d1e50bb8 (P4)": {"value": "filter_only"},
        "prop-36cdfd2ab872 (P3)": {"value": "filter_only"},
    }
    for name, c, _ in PILOT_FAILED:
        fixed = {**copy.deepcopy(c), **fixes[name]}
        r = send(env, fixed)
        assert r["status"] == "accepted" and r["rejected_claims"] == [], (name, r)


def test_mixed_note_keeps_good_claims_and_reports_index(env):
    r = send(env, PILOT_PASSED, PILOT_FAILED[0][1], TRAP_CLAIMS["T1"])
    assert r["status"] == "accepted" and r["new_gaps"] == 0
    assert [(x["index"], x["reason"]) for x in r["rejected_claims"]] == [(1, "invalid_shape")]
    stored = json.loads(env.store.scalar("SELECT claims_json FROM {catalog}.harvest.note WHERE note_id = ?",
                                         [r["note_id"]]))
    assert [c["predicate"] for c in stored] == ["unique_key", "unit"]


def test_hint_only_with_invalid_shape(env):
    r = send(env, claim(["table:estate.sales.nope"], "unit", "cents"), claim([ORDERS], "colour", "blue"))
    assert r["rejected_claims"] == [{"index": 0, "reason": "unknown_subject"},
                                    {"index": 1, "reason": "unknown_predicate"}]


def test_every_predicate_shape():
    live = {ORDERS, CUSTOMERS, CUSTOMERS_V1}
    ok = lambda c: shape_error(c, lambda t: t in live) is None  # noqa: E731
    amount, qty = "column:estate.sales.orders.amount", "column:estate.inventory.stock.qty"
    # unit: column ids only, any unit name (the fixtures' free values included)
    for v in ("cents", "currency", "pack_12", "kg"):
        assert ok(claim([amount], "unit", v))
    assert ok(claim([amount, qty], "unit", "cents"))
    assert not ok(claim([ORDERS], "unit", "cents"))
    # superseded_by: one table in about; value another known table
    assert ok(claim([CUSTOMERS_V1], "superseded_by", CUSTOMERS))
    assert not ok(claim([CUSTOMERS_V1, ORDERS], "superseded_by", CUSTOMERS))
    assert not ok(claim([CUSTOMERS_V1], "superseded_by", "customers"))
    assert not ok(claim([CUSTOMERS], "superseded_by", CUSTOMERS))
    assert not ok(claim([CUSTOMERS_V1], "superseded_by", "table:estate.sales.nope"))
    # unique_key: one table, optionally its own columns; a bare column name as value
    assert ok(claim([CUSTOMERS], "unique_key", "customer_key"))
    assert ok(claim(["column:estate.sales.customers.customer_key", CUSTOMERS], "unique_key", "customer_key"))
    assert not ok(claim([amount, CUSTOMERS], "unique_key", "customer_key"))
    assert not ok(claim([CUSTOMERS, ORDERS], "unique_key", "customer_key"))
    assert not ok(claim([CUSTOMERS], "unique_key", "column:estate.sales.customers.customer_key"))
    # join_role: one JOINS_WITH edge, filter_only, optional metric qualifier
    assert ok(claim([EDGE_T4], "join_role", "filter_only"))
    assert ok(claim([EDGE_T4], "join_role", "filter_only", qualifiers={"metric": "metric:order_value"}))
    assert not ok(claim([EDGE_T4], "join_role", "filter_only", qualifiers={"metric": "order_value"}))
    assert not ok(claim([ORDERS], "join_role", "filter_only"))
    assert not ok(claim([f"edge:{ORDERS}|CONTAINS|{amount}"], "join_role", "filter_only"))
    # soft_delete_column: one table, a bare column name
    assert ok(claim([ORDERS], "soft_delete_column", "deleted_at"))
    assert not ok(claim([ORDERS], "soft_delete_column", "column:estate.sales.orders.deleted_at"))
    # qualifiers: only metric
    assert not ok(claim([amount], "unit", "cents", qualifiers={"region": "x"}))
    assert set(SHAPES) == set(PREDICATES)


def test_contract_fixture_claims_all_fit():
    """The shape check must not refuse a claim the contract test sends
    (read only; tests/contract is not edited)."""
    notes = json.loads((REPO / "tests" / "contract" / "fixtures" / "notes.json").read_text(encoding="utf-8"))
    claims = [c for group in notes.values() for n in group for c in n["claims"]]
    assert claims
    for c in claims:
        assert shape_error(c) is None, c
    for c in TRAP_CLAIMS.values():
        assert shape_error(c) is None, c


def test_one_validator_for_submit_note_and_gate(env):
    assert tools.shape_error is shapes.shape_error and gate.shape_error is shapes.shape_error
    live = lambda t: subject_state(env.store, t) == "live"  # noqa: E731
    for c in [p[1] for p in PILOT_FAILED] + [PILOT_PASSED] + list(TRAP_CLAIMS.values()):
        assert gate._type_ok(env.store, c) == (shape_error(c, live) is None)


def test_gate_refuses_the_same_shapes(env):
    """A malformed fact that reaches a bundle (``revise``) still fails the
    gate with ``invalid_type``, by the same validator."""
    from unit_support import submit_trap

    submit_trap(env, "T4")
    collect_signals(env.store, env.cfg)
    [pid] = propose(env.store, env.cfg)
    b = review.show(env.store, pid)["bundle"]
    for _name, c, _ in PILOT_FAILED[3:]:
        nb = copy.deepcopy(b)
        nb["facts"][0].update({k: c[k] for k in ("about", "predicate", "value")})
        review.revise(env.store, pid, nb)
        g = run_gate(env.store, env.cfg, pid)
        assert not g.passed and "invalid_type" in g.reasons


def test_superseded_by_value_denied_equals_absent(env):
    def r(value):
        out = send(env, claim([CUSTOMERS_V1], "superseded_by", value))
        return {k: v for k, v in out.items() if k != "note_id"}

    assert r("table:estate.finance.margins") == r("table:estate.finance.nope")
    assert r("table:estate.finance.margins")["rejected_claims"][0]["reason"] == "invalid_shape"
    ok = env.server.call("submit_note", {"note_version": 1, "purpose": "analysis", "claims": [
        claim([CUSTOMERS_V1], "superseded_by", "table:estate.finance.margins")]}, "tok-finance")
    assert ok["rejected_claims"] == []


def test_skill_states_every_shape():
    body = read_skill(default_plugin_dir())
    for p in PREDICATES:
        row = next(line for line in body.splitlines() if line.startswith(f"| `{p}` |"))
        assert "about:" in row and "value:" in row, p
    assert "invalid_shape" in body and "filter_only" in body


def test_listing_tells_the_agent_about_hints():
    assert "invalid_shape" in tools.TOOL_SCHEMAS["submit_note"]["description"]
