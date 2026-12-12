"""Phase 1a black-box contract. Numerical oracles come directly from §7.8."""

import hashlib
import json
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "tests" / "contract" / "fixtures"
ORACLE = json.loads((FIXTURES / "expected.json").read_text(encoding="utf-8"))
BASELINE = ORACLE["baseline"]
EXPECTED = ORACLE["expected"]
ORDERS = "table:estate.sales.orders"
LINES = "table:estate.sales.order_lines"
CUSTOMERS = "table:estate.sales.customers"
AMOUNT = "column:estate.sales.orders.amount"
JOIN = f"edge:{ORDERS}|JOINS_WITH|{LINES}"
TABLES = {
    "ontology": "type_registry node edge evidence",
    "harvest_restricted": "usage_request work",
    "harvest": "context_call note receipt usage_daily level_policy",
    "loop": "signal proposal decision release release_item channel stop eval_case "
            "heldout_use measure_plan effect",
}


def assert_task(result, value, passed):
    if result.task_id in ("P1", "H1"):
        assert result.value == pytest.approx(value, abs=0.005, rel=0)
    else:
        assert result.value == value
    assert result.passed == passed, result


def check_tasks(rig, *, learned=False):
    values = EXPECTED if learned else BASELINE
    assert set(rig.tasks) >= values.keys()
    results = {}
    for task_id, value in values.items():
        result = rig.run(task_id)
        assert result.task_id == task_id
        assert_task(result, value, learned or task_id == "C1")
        results[task_id] = result
    return results


def fact_status(rig, fact_id):
    [row] = rig.query("SELECT status FROM {catalog}.ontology.node WHERE node_id = ?", fact_id)
    return row["status"]


def gate_cases(rig, run_id):
    rows = rig.query(
        "SELECT * FROM {catalog}.loop.eval_case WHERE eval_run_id = ? AND purpose = 'gate'",
        run_id,
    )
    return {(r["task_id"], r["arm"]): r for r in rows}


def columns(rig):
    return rig.query(
        "SELECT table_schema, table_name, column_name, data_type "
        "FROM information_schema.columns WHERE table_catalog = ?", rig.cfg.catalog
    )


def knowledge_git(rig, *args):
    repo = rig.root / "knowledge"
    assert (repo / ".git").exists()
    return subprocess.check_output(["git", "-C", str(repo), *args])


def test_b01_catalog_is_configuration(make_rig):
    from vannus.config import load_config
    from vannus.errors import ConfigError

    rig = make_rig(catalog="x_hub")
    default = ORACLE["default_catalog"]
    assert load_config(None).catalog == default
    assert rig.cfg.catalog == "x_hub"
    actual = {(r["table_schema"], r["table_name"]) for r in columns(rig)}
    required = {(schema, name) for schema, names in TABLES.items() for name in names.split()}
    assert required <= actual, required - actual
    assert not rig.query(
        "SELECT * FROM information_schema.tables WHERE table_catalog = ?", default
    )
    # This source invariant is checked only when the contract is executed.
    src = ROOT / "src"
    assert src.is_dir()
    for path in src.rglob("*"):
        if path.is_file() and "__pycache__" not in path.parts and path != src / "vannus/config.py":
            assert default.encode() not in path.read_bytes(), path
    with pytest.raises(ConfigError):
        load_config(None, catalog="bad-name")


def test_b02_baseline_is_wrong(rig):
    check_tasks(rig)


def test_b03_extraction_is_observed_and_idempotent(rig):
    from vannus.extract import extract_all

    tables = {
        "sales.customers": "customer_key customer_id region",
        "sales.customers_v1": "customer_id region",
        "sales.orders": "order_id customer_id customer_key amount deleted_at",
        "sales.order_lines": "line_id order_id color",
        "finance.margins": "product margin_ratio",
        "inventory.stock": "sku qty",
    }
    metrics = {"order_value", "line_count", "order_count", "revenue_by_region", "customer_count"}
    nodes = {f"table:estate.{name}" for name in tables} | {f"metric:{m}" for m in metrics}
    nodes.update(f"column:estate.{name}.{col}" for name, cols in tables.items() for col in cols.split())
    edges = {
        JOIN, f"edge:{ORDERS}|JOINS_WITH|{CUSTOMERS}", f"edge:{ORDERS}|JOINS_WITH|{CUSTOMERS}_v1",
        f"edge:metric:order_value|MEASURES|{AMOUNT}",
        f"edge:metric:revenue_by_region|MEASURES|{AMOUNT}",
    }

    def observed_ids(table):
        rows = rig.query(
            f"SELECT {table}_id AS id FROM {{catalog}}.ontology.{table} "
            "WHERE truth_class = 'observed' ORDER BY id"
        )
        return [r["id"] for r in rows]

    before = observed_ids("node"), observed_ids("edge")
    assert nodes <= set(before[0]) and edges <= set(before[1])
    report = extract_all(rig.store, rig.cfg)
    assert not any(report.added.values()) and not any(report.closed.values())
    assert before == (observed_ids("node"), observed_ids("edge"))


def test_b04_linking_without_guessing(rig):
    from vannus.harvest.receipts import ingest_receipts
    from vannus.loop.signals import collect_signals

    path = rig.jsonl("receipts.jsonl")
    report = ingest_receipts(rig.store, path)
    assert (report.accepted, report.duplicates, report.unmatched, report.rejected) == (3, 1, 1, 0)
    sql = "SELECT * FROM {catalog}.harvest.receipt ORDER BY receipt_id"
    before = rig.query(sql)
    assert len(before) == 4
    assert {r["receipt_id"] for r in before if not r["matched"]} == {"p4-unissued"}
    again = ingest_receipts(rig.store, path)
    assert (again.accepted, again.duplicates, again.unmatched, again.rejected) == (0, 5, 0, 0)
    assert rig.query(sql) == before
    collect_signals(rig.store, rig.cfg)
    signals = rig.query("SELECT work_refs_json FROM {catalog}.loop.signal")
    assert signals
    for row in signals:
        assert set(json.loads(row["work_refs_json"])) == {rig.refs["1"]}


def test_b05_verified_correction_drafts_a_fact(rig):
    proposal = rig.show(rig.draft("T4"))
    assert proposal["state"] == "drafted"
    [fact] = proposal["bundle"]["facts"]
    assert fact["about"] == [JOIN]
    assert (fact["predicate"], fact["value"]) == ("join_role", "filter_only")
    assert fact["qualifiers"] == {"metric": "metric:order_value"}
    assert fact["domain"] == "sales"


def test_b06_draft_is_invisible(rig):
    rig.draft("T4")
    asset = rig.asset(ORDERS)
    assert asset["status"] == "ok" and asset["facts"] == []
    for query in ("orders", "filter_only", "order_value"):
        search = rig.search(query)
        assert search["status"] == "ok"
        assert all(item["truth_class"] != "asserted" for item in search["items"])
    assert_task(rig.run("P4"), 3600, False)


def test_b07_gate_replays_with_controls(rig):
    result = rig.gate(rig.draft("T4"))
    cases = gate_cases(rig, result.eval_run_id)
    assert not rig.query(
        "SELECT * FROM {catalog}.loop.eval_case WHERE purpose = 'gate' AND task_id LIKE 'H%'"
    )
    for arm, value, passed in (("baseline", 3600, False), ("candidate", 1800, True)):
        p4 = cases["P4", arm]
        assert (p4["value"], p4["passed"]) == (value, passed)
        assert cases["C1", arm]["value"] == 4
    # P1, P4 and C1 all touch the orders / order_lines edge.
    for task_id in ("P2", "P3", "P5"):
        sql = cases[task_id, "baseline"]["sql_text"]
        assert sql and sql == cases[task_id, "candidate"]["sql_text"]


def test_b08_gate_rejects_harmful_candidate(rig):
    from vannus.loop.gate import run_gate
    from vannus.loop.review import revise

    proposal = rig.draft("T4")
    original = rig.show(proposal)
    bundle = original["bundle"]
    bundle["facts"][0]["qualifiers"] = {}
    revise(rig.store, proposal, bundle)
    [new_id] = rig.show(proposal)["fact_ids"]
    assert new_id not in original["fact_ids"]
    result = run_gate(rig.store, rig.cfg, proposal)
    assert not result.passed and "control_changed" in result.reasons
    cases = gate_cases(rig, result.eval_run_id)
    assert cases["C1", "baseline"]["value"] == 4
    assert cases["C1", "candidate"]["value"] == 2


def test_b09_rejection_has_no_effect(rig):
    from vannus.loop.review import reject

    original = rig.current()
    proposal = rig.draft("T4")
    rig.gate(proposal)
    reject(rig.store, proposal, "reviewer", "Insufficient review evidence")
    assert rig.show(proposal)["state"] == "rejected"
    assert rig.current() == original
    check_tasks(rig)


def test_b10_approval_binds_to_digest(rig):
    from vannus.errors import DigestMismatch, NotApproved
    from vannus.loop.release import publish
    from vannus.loop.review import approve, revise

    proposal = rig.draft("T4")
    rig.gate(proposal)
    shown = rig.show(proposal)
    bundle = shown["bundle"]
    canonical = json.dumps(bundle, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(canonical.encode()).hexdigest()
    assert shown["digest"] == digest
    wrong = ("1" if digest[0] == "0" else "0") + digest[1:]
    with pytest.raises(DigestMismatch):
        approve(rig.store, proposal, wrong, "reviewer")
    assert not rig.query("SELECT * FROM {catalog}.loop.decision")
    assert rig.show(proposal)["state"] == "gated"
    rig.approve(proposal)
    assert rig.show(proposal)["state"] == "approved"
    bundle["facts"][0]["qualifiers"] = {}
    revise(rig.store, proposal, bundle)
    revised = rig.show(proposal)
    assert revised["rev"] > shown["rev"] and revised["state"] == "drafted"
    assert revised["digest"] != digest
    with pytest.raises(NotApproved):
        publish(rig.store, rig.cfg, proposal)


def test_b11_publish_changes_next_task(rig):
    original = rig.current()
    release, fact_id = rig.publish("T4")
    assert release != original
    [row] = rig.query("SELECT git_commit FROM {catalog}.loop.release WHERE release_id = ?", release)
    commit = row["git_commit"]
    assert commit and knowledge_git(rig, "cat-file", "-t", commit).strip() == b"commit"
    path = f"facts/{fact_id.removeprefix('fact:')}.json"
    json.loads(knowledge_git(rig, "cat-file", "blob", f"{commit}:{path}"))
    facts = rig.asset(ORDERS)["facts"]
    assert any(f["fact_id"] == fact_id and f["release_id"] == release for f in facts)
    for task_id in ("P4", "H4"):
        result = rig.run(task_id)
        assert_task(result, EXPECTED[task_id], True)
        assert fact_id in result.applied_fact_ids
    assert_task(rig.run("C1"), 4, True)


def test_b12_stale_base_refuses(rig):
    from vannus.errors import StaleBase
    from vannus.loop.release import publish
    from vannus.loop.review import rebase

    base = rig.current()
    drafts = rig.drafts("T4", "T5")
    first, second = drafts["T4"], drafts["T5"]
    assert first != second
    for proposal in (first, second):
        assert rig.show(proposal)["bundle"]["base_release_id"] == base
        rig.gate(proposal)
        rig.approve(proposal)
    moved = publish(rig.store, rig.cfg, first)
    assert moved != base and rig.current() == moved

    def snapshot():
        tables = {
            (schema, table): rig.query(f"SELECT * FROM {{catalog}}.{schema}.{table} ORDER BY ALL")
            for schema, names in TABLES.items() for table in names.split()
        }
        files = {p.name: p.read_bytes() for p in (rig.root / "knowledge/facts").glob("*.json")}
        return tables, knowledge_git(rig, "rev-parse", "HEAD"), files

    before = snapshot()
    with pytest.raises(StaleBase):
        publish(rig.store, rig.cfg, second)
    assert snapshot() == before and rig.current() == moved
    rebase(rig.store, second)
    rebased = rig.show(second)
    assert rebased["bundle"]["base_release_id"] == moved and rebased["state"] == "drafted"
    assert rig.publish_draft(second) != moved
    assert_task(rig.run("P5"), 7, True)


def test_b13_unrelated_fact_changes_nothing(rig):
    before = {task: rig.run(task).sql for task in BASELINE}
    release = rig.current()
    new, fact_id = rig.publish("inventory")
    assert new != release
    assert rig.query(
        "SELECT fact_id FROM {catalog}.loop.release_item WHERE release_id = ? AND fact_id = ?",
        new, fact_id,
    )
    for task, sql in before.items():
        assert sql and rig.run(task).sql == sql, task


def learn_all(rig):
    """Learn the estate, then present the competing sales claim against published T1."""
    from vannus.harvest.usage import ingest_usage
    from vannus.loop.gate import run_gate

    ingest_usage(rig.store, rig.cfg, rig.jsonl("usage.jsonl"))
    names = ("T1", "T3", "T2", "T4", "T5", "inventory", "finance")
    drafts = rig.drafts(*names)
    fact_ids = set()
    for proposal in dict.fromkeys(drafts[name] for name in names):
        rig.publish_draft(proposal)
        fact_ids.update(rig.show(proposal)["fact_ids"])
    conflict = rig.draft("conflict")
    assert not run_gate(rig.store, rig.cfg, conflict).passed
    fact_ids.update(rig.show(conflict)["fact_ids"])
    return fact_ids


def test_b14_every_trap_can_be_learned(rig):
    learn_all(rig)
    check_tasks(rig, learned=True)


def test_b15_support_thresholds_hold(rig):
    from vannus.loop.signals import collect_signals

    [note] = rig.notes("T1", count=1)
    assert rig.submit(note)["status"] == "accepted"
    collect_signals(rig.store, rig.cfg)
    rows = rig.query(
        "SELECT state FROM {catalog}.loop.signal WHERE subject_id = ? AND predicate = 'unit'",
        AMOUNT,
    )
    assert {row["state"] for row in rows} == {"open"}


def test_b16_rollback_restores(rig):
    from vannus.loop.release import rollback

    t5, _ = rig.publish("T5")
    t4, _ = rig.publish("T4")
    assert_task(rig.run("P4"), 1800, True)
    assert_task(rig.run("P5"), 7, True)
    restored = rollback(rig.store, rig.cfg, t5)
    assert restored not in (t5, t4) and rig.current() == restored
    assert_task(rig.run("P4"), 3600, False)
    assert_task(rig.run("P5"), 7, True)


def test_b17_stop_is_immediate_and_separate(rig):
    from vannus.loop.release import lift, stop

    release, fact_id = rig.publish("T4")
    assert_task(rig.run("P4"), 1800, True)
    releases = "SELECT release_id FROM {catalog}.loop.release ORDER BY release_id"
    before = rig.query(releases)
    stop(rig.store, fact_id, "Recheck the order grain")
    assert_task(rig.run("P4"), 3600, False)
    assert rig.current() == release and rig.query(releases) == before
    lift(rig.store, fact_id)
    assert_task(rig.run("P4"), 1800, True)
    assert rig.current() == release and rig.query(releases) == before


def test_b18_change_makes_facts_stale(rig):
    from vannus.estate.build import rename_column
    from vannus.extract import extract_all
    from vannus.ontology.verify import verify

    _, fact_id = rig.publish("T3")
    assert_task(rig.run("P3"), 3500, True)
    assert fact_id in {f["fact_id"] for f in rig.asset(CUSTOMERS)["facts"]}
    rename_column(rig.cfg, "sales.customers", "customer_key", "ckey")
    extract_all(rig.store, rig.cfg)
    verify(rig.store, rig.cfg)
    assert fact_status(rig, fact_id) == "stale"
    assert fact_id not in {f["fact_id"] for f in rig.asset(CUSTOMERS)["facts"]}
    assert_task(rig.run("P3"), 4400, False)


def test_b19_failed_check_makes_facts_stale(rig):
    from vannus.ontology.verify import verify

    _, fact_id = rig.publish("T5")
    assert fact_status(rig, fact_id) == "approved"
    rig.store.execute(
        f"DELETE FROM {rig.cfg.estate_catalog}.sales.orders WHERE deleted_at IS NOT NULL", []
    )
    verify(rig.store, rig.cfg)
    assert fact_status(rig, fact_id) == "stale"


def test_b20_denied_equals_absent(rig):
    margins = "table:estate.finance.margins"
    assert rig.asset(margins) == rig.asset("table:estate.finance.nope") == {"status": "not_available"}
    for query in ("finance", "margins", "margin_ratio", margins):
        assert all(".finance." not in item["id"] for item in rig.search(query)["items"])
    allowed = rig.asset(margins, "tok-finance")
    assert allowed["status"] == "ok" and allowed["node"]["id"] == margins


def test_b21_no_caller_chosen_identity_or_channel(rig):
    from vannus.errors import ValidationError

    tools = {
        "search_context": {"query": "orders"},
        "get_asset": {"node_id": ORDERS},
        "report_gap": {"subject": ORDERS, "missing": "Order grain"},
        "submit_note": rig.notes("T1", count=1)[0],
    }
    for tool, args in tools.items():
        for key, value in (("principal", "finance1"), ("user", "finance1"),
                           ("role", "finance"), ("channel", "stable")):
            with pytest.raises(ValidationError):
                rig.server.call(tool, {**args, key: value}, "tok-analyst")


def test_b22_disagreement_is_data(rig):
    from vannus.loop.gate import run_gate
    from vannus.loop.release import publish

    _, sales_id = rig.publish("T1")
    finance = rig.draft("finance")
    assert "no_tagged_tasks" in rig.gate(finance).reasons
    rig.approve(finance)
    release = publish(rig.store, rig.cfg, finance)
    [finance_id] = rig.show(finance)["fact_ids"]
    facts = rig.asset(ORDERS)["facts"]
    assert {(f["fact_id"], f["domain"], f["value"]) for f in facts if f["predicate"] == "unit"} >= {
        (sales_id, "sales", "cents"), (finance_id, "finance_reporting", "currency")
    }
    assert_task(rig.run("P1"), 3.00, True)
    conflict = rig.draft("conflict")
    result = run_gate(rig.store, rig.cfg, conflict)
    assert not result.passed and "contradiction" in result.reasons
    [candidate] = rig.show(conflict)["fact_ids"]
    assert fact_status(rig, candidate) == "candidate"
    assert rig.current() == release
    assert candidate not in {f["fact_id"] for f in rig.asset(ORDERS)["facts"]}


def assert_absent_from_storage(rig, forbidden):
    """Scan all string fields, including other schemas and newly added tables."""
    scanned = set()
    for col in columns(rig):
        if col["data_type"].upper() not in ("VARCHAR", "STRING", "TEXT"):
            continue
        schema, table, column = (col[key] for key in ("table_schema", "table_name", "column_name"))
        scanned.add((schema, table))
        name = ".".join('"' + s.replace('"', '""') + '"' for s in (schema, table))
        field = '"' + column.replace('"', '""') + '"'
        for row in rig.query(f"SELECT {field} AS content FROM {{catalog}}.{name}"):
            for marker in forbidden:
                assert marker not in (row["content"] or ""), (schema, table, column)
    assert {(schema, t) for schema, names in TABLES.items() for t in names.split()} <= scanned


def test_b23_level_one_stores_no_content(rig):
    from vannus.harvest.usage import ingest_usage

    path = rig.jsonl("usage.jsonl")
    rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    forbidden = [row[key] for row in rows for key in ("prompt", "response") if key in row]
    report = ingest_usage(rig.store, rig.cfg, path)
    assert report.rejected == len(forbidden) == 2
    assert rig.query("SELECT request_id FROM {catalog}.harvest_restricted.usage_request") == [
        {"request_id": "usage-ok"}
    ]
    assert_absent_from_storage(rig, forbidden)
    for col in columns(rig):
        if col["table_schema"] in ("harvest", "ontology", "loop"):
            assert col["column_name"].lower() not in {"requester", "principal", "user", "email"}, col


def test_b24_secrets_never_land(rig):
    markers = [
        "ghp_" + "x" * 36, "dapi" + "a" * 32, "fake@example.invalid",
        "postgresql://fake:dummy_password@db.invalid/demo",
    ]
    text = " ".join(markers)
    [note] = rig.notes("T1", count=1)
    note["claims"][0]["statement"] = text
    result = rig.submit(note)
    assert result["status"] == "accepted" and not result["rejected_claims"]
    assert result["redactions"] >= len(markers)
    assert rig.search(text)["status"] == "ok"
    [saved] = rig.query(
        "SELECT claims_json, redactions FROM {catalog}.harvest.note WHERE note_id = ?",
        result["note_id"],
    )
    assert json.loads(saved["claims_json"]) and saved["redactions"] == result["redactions"]
    [search] = rig.query(
        "SELECT query FROM {catalog}.harvest.context_call WHERE tool = 'search_context'"
    )
    assert search["query"] is not None
    assert_absent_from_storage(rig, [*markers, "dummy_password"])


def test_b25_held_out_discipline(rig):
    from vannus.errors import HeldOutConsumed, PlanChanged, PlanMissing
    from vannus.loop.measure import mark_consumed, measure

    rig.publish("T4")
    path = rig.root / "plan.toml"
    with pytest.raises(PlanMissing):
        measure(rig.store, rig.cfg, path)
    original = (FIXTURES / "plan.toml").read_bytes()
    path.write_bytes(original)
    measure(rig.store, rig.cfg, path)
    # Keep both versions valid to isolate digest enforcement from TOML validation.
    path.write_bytes(original.replace(b"min_gain = 1", b"min_gain = 2"))
    with pytest.raises(PlanChanged):
        measure(rig.store, rig.cfg, path)
    path.write_bytes(original)
    mark_consumed(rig.store, "H4", "Exposed during practice")
    with pytest.raises(HeldOutConsumed):
        measure(rig.store, rig.cfg, path)


def test_b26_determinism(make_rig):
    def sequence(directory):
        rig = make_rig(directory)
        before = check_tasks(rig)
        ids = learn_all(rig)
        after = check_tasks(rig, learned=True)
        outputs = [
            (r.task_id, r.sql, r.value, sorted(r.applied_fact_ids))
            for results in (before, after) for r in results.values()
        ]
        return outputs, ids

    assert sequence("first") == sequence("second")
