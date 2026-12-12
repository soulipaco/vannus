import pytest
from unit_support import AMOUNT, ORDERS, claim

from vannus.errors import ValidationError
from vannus.harvest.redact import redact


def calls(env):
    return env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.context_call")


def test_denied_equals_absent(env):
    a = env.server.call("get_asset", {"node_id": "table:estate.finance.margins"}, "tok-analyst")
    b = env.server.call("get_asset", {"node_id": "table:estate.finance.nope"}, "tok-analyst")
    assert a == b == {"status": "not_available"}
    f = env.server.call("get_asset", {"node_id": "table:estate.finance.margins"}, "tok-finance")
    assert f["status"] == "ok" and f["node"]["id"] == "table:estate.finance.margins"
    s = env.server.call("search_context", {"query": "finance margins margin_ratio", "limit": 20}, "tok-analyst")
    assert not any("finance" in i["id"] for i in s["items"])


def test_get_asset_shape(env):
    r = env.server.call("get_asset", {"node_id": ORDERS}, "tok-analyst")
    assert set(r) == {"status", "release_id", "node", "edges", "facts", "truncated"}
    assert r["release_id"] == "rel-0000" and r["facts"] == [] and r["truncated"] is False
    joins = [e for e in r["edges"] if e["rel"] == "JOINS_WITH"]
    assert {e["other_id"] for e in joins} == {"table:estate.sales.order_lines", "table:estate.sales.customers",
                                              "table:estate.sales.customers_v1"}
    assert all(e["direction"] == "out" and e["props"]["on"] for e in joins)


@pytest.mark.parametrize("name", ["principal", "user", "role", "channel"])
def test_no_caller_chosen_identity_or_channel(env, name):
    for tool, args in (("get_asset", {"node_id": ORDERS}), ("search_context", {"query": "orders"}),
                       ("report_gap", {"subject": "x", "missing": "y"}),
                       ("submit_note", {"note_version": 1, "purpose": "analysis"})):
        with pytest.raises(ValidationError):
            env.server.call(tool, {**args, name: "x"}, "tok-analyst")


def test_invalid_args_and_tokens(env):
    before = calls(env)
    with pytest.raises(ValidationError):
        env.server.call("get_asset", {"node_id": ORDERS, "extra": 1}, "tok-analyst")
    with pytest.raises(ValidationError):
        env.server.call("search_context", {"query": "x" * 201}, "tok-analyst")
    with pytest.raises(ValidationError):
        env.server.call("search_context", {"query": "x", "limit": 21}, "tok-analyst")
    with pytest.raises(ValidationError):
        env.server.call("get_asset", {"node_id": ORDERS}, "tok-nobody")
    with pytest.raises(ValidationError):
        env.server.call("drop_table", {}, "tok-analyst")
    assert calls(env) == before + 5
    outcomes = env.store.query("SELECT DISTINCT outcome FROM {catalog}.harvest.context_call")
    assert outcomes == [{"outcome": "invalid"}]


def test_every_call_writes_one_row(env):
    env.server.call("get_asset", {"node_id": ORDERS}, "tok-analyst")
    env.server.call("search_context", {"query": "orders amount"}, "tok-analyst")
    env.server.call("report_gap", {"subject": "sales.returns", "missing": "where are returns?"}, "tok-analyst")
    rows = env.store.query("SELECT tool, outcome, session_key, team FROM {catalog}.harvest.context_call ORDER BY called_at, tool")
    assert sorted((r["tool"], r["outcome"]) for r in rows) == [("get_asset", "ok"), ("report_gap", "gap"),
                                                                ("search_context", "ok")]
    assert all(r["team"] == "analyst" and len(r["session_key"]) == 16 for r in rows)


def test_search_scores_and_gaps(env):
    r = env.server.call("search_context", {"query": "orders amount"}, "tok-analyst")
    assert r["items"][0]["id"] == AMOUNT and r["items"][0]["score"] == 1.0 and r["gap_logged"] is False
    r = env.server.call("search_context", {"query": "returns refunds"}, "tok-analyst")
    assert r["items"] == [] and r["gap_logged"] is True
    r = env.server.call("search_context", {"query": "orders", "kinds": ["Table"]}, "tok-analyst")
    assert [i["kind"] for i in r["items"]] == ["Table"]
    assert env.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.context_call WHERE outcome = 'gap'") == 1


def test_response_cap_truncates(tmp_path):
    from unit_support import make_env
    e = make_env(tmp_path, response_token_cap=100)
    r = e.server.call("get_asset", {"node_id": ORDERS}, "tok-analyst")
    assert r["truncated"] is True
    e.store.close()


def test_submit_note_reasons_and_redaction(env):
    note = {
        "note_version": 1, "purpose": "debugging", "work_ref": env.ref(),
        "claims": [
            claim([AMOUNT], "unit", "cents", statement="amount in cents, ask jane.doe@example.org or use ghp_abcdefghijklmnopqrstuvwxyz0123"),
            claim(["table:estate.sales.nope"], "unit", "cents"),
            claim([AMOUNT], "colour", "blue"),
            claim(["person:jane"], "unit", "cents"),
            claim([AMOUNT], "unit", "cents", statement="x" * 301),
            claim(["table:estate.finance.margins"], "unique_key", "product"),
        ],
        "gaps": [{"subject": "sales.returns", "missing": "no returns table"}],
    }
    r = env.server.call("submit_note", note, "tok-analyst")
    assert r["status"] == "accepted" and r["note_id"].startswith("note-")
    assert r["redactions"] == 2
    assert r["rejected_claims"] == [{"index": 1, "reason": "unknown_subject"}, {"index": 2, "reason": "unknown_predicate"},
                                    {"index": 3, "reason": "about_person"}, {"index": 4, "reason": "too_long"},
                                    {"index": 5, "reason": "unknown_subject"}]
    assert r["new_gaps"] == 3
    stored = env.store.query("SELECT claims_json, gaps_json, redactions FROM {catalog}.harvest.note")[0]
    assert "jane.doe" not in stored["claims_json"] and "ghp_" not in stored["claims_json"]
    assert stored["redactions"] == 2


def test_submit_note_denied_equals_absent(env):
    """A claim about a subject the caller cannot see is answered exactly like
    one about a subject that does not exist (DESIGN §7.11 item 7)."""
    def send(about):
        return env.server.call("submit_note", {"note_version": 1, "purpose": "analysis",
                                               "claims": [claim([about], "unique_key", "product")]}, "tok-analyst")

    denied = send("table:estate.finance.margins")
    absent = send("table:estate.finance.nope")
    strip = lambda r: {k: v for k, v in r.items() if k != "note_id"}  # noqa: E731 - note ids are content hashes
    assert strip(denied) == strip(absent) == {"status": "accepted", "redactions": 0,
                                              "rejected_claims": [{"index": 0, "reason": "unknown_subject"}],
                                              "new_gaps": 1}
    assert denied["note_id"].startswith("note-") and absent["note_id"].startswith("note-")
    visible = env.server.call("submit_note", {"note_version": 1, "purpose": "analysis",
                                              "claims": [claim(["table:estate.finance.margins"], "unique_key", "product")]},
                              "tok-finance")
    assert visible["rejected_claims"] == []


def test_submit_note_all_rejected(env):
    r = env.server.call("submit_note", {"note_version": 1, "purpose": "analysis",
                                        "claims": [claim([AMOUNT], "colour", "blue")]}, "tok-analyst")
    assert r == {"status": "rejected", "note_id": None, "redactions": 0,
                 "rejected_claims": [{"index": 0, "reason": "unknown_predicate"}], "new_gaps": 0}


def test_submit_note_schema(env):
    with pytest.raises(ValidationError):
        env.server.call("submit_note", {"note_version": 2, "purpose": "analysis"}, "tok-analyst")
    with pytest.raises(ValidationError):
        env.server.call("submit_note", {"note_version": 1, "purpose": "gossip"}, "tok-analyst")
    with pytest.raises(ValidationError):
        env.server.call("submit_note", {"note_version": 1, "purpose": "analysis",
                                        "claims": [{**claim([AMOUNT], "unit", "cents"), "secret": 1}]}, "tok-analyst")


def test_tool_listing_flag(env):
    listing = {t["name"]: t for t in env.server.tool_listing()}
    assert set(listing) == {"search_context", "get_asset", "report_gap", "submit_note"}
    assert listing["submit_note"]["_meta"] == {"anthropic/requiresUserInteraction": True}
    assert "_meta" not in listing["get_asset"]


def test_queries_are_stored_redacted(env):
    env.server.call("search_context", {"query": "dapi0123456789abcdef0123456789abcdef bob@example.com"}, "tok-analyst")
    q = env.store.scalar("SELECT query FROM {catalog}.harvest.context_call")
    assert "dapi" not in q and "bob@" not in q


def test_view_channels(env):
    with pytest.raises(ValidationError):
        env.server.view("beta")
    v = env.server.view("release:rel-0000")
    assert v.call("get_asset", {"node_id": ORDERS}, "tok-eval")["release_id"] == "rel-0000"


@pytest.mark.parametrize("text,kinds", [
    ("token ghp_ABCDEFGHIJKLMNOPQRSTUVWXYZ012345 here", ["secret"]),
    ("pat dapi0123456789abcdef0123456789abcdef-2", ["secret"]),
    ("postgresql://svc:s3cret@db.example.net:5432/app", ["secret"]),
    ("Server=tcp:db.example.net,1433;Database=app;User ID=svc;Password=hunter2;", ["secret"]),
    ("jdbc:databricks://host.example:443/default;transportMode=http;AuthMech=3;UID=token;PWD=x", ["secret"]),
    ("mail ann@example.org", ["email"]),
    ("call +30 210 123 4567", ["phone"]),
    ("ask Dr. Smith", ["person"]),
    ("password: hunter2", ["secret"]),
])
def test_redact_finds(text, kinds):
    r = redact(text)
    assert r.count >= 1 and r.kinds == kinds


@pytest.mark.parametrize("text", [
    "edge:table:estate.sales.orders|JOINS_WITH|table:estate.sales.order_lines",
    "SELECT SUM(CASE WHEN deleted_at IS NOT NULL THEN 1 ELSE 0 END) > 0 FROM {estate}.sales.orders",
    "amount 1200 on 2026-01-05 for order 7", "wr-0123456789abcdef0123456789abcdef", "metric:order_value",
])
def test_redact_leaves_alone(text):
    assert redact(text).count == 0 and redact(text).text == text
