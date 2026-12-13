"""The context server's four tools, transport-free (DESIGN §6.2, §7.6).

``ContextServer(store, cfg, auth).call(tool, args, token)`` is the only read
path clients have. Identity comes from the token, never from an argument;
the channel is always ``stable`` for clients. ``view(channel)`` exists for
the gate and the measurement runner only.
"""

from __future__ import annotations

import json
import math
import secrets
import uuid
from datetime import datetime
from typing import Any, Callable

from vannus._util import canonical_json, iso, loads, sha256_hex, utc_now
from vannus.config import Config
from vannus.errors import ValidationError
from vannus.harvest.redact import redact, redact_obj
from vannus.loop import facts as F
from vannus.ontology.graph import (PHASE1_KINDS, PREDICATES, column_type, kind_of, measure_columns, parse_edge_id,
                                   subject_state, table_of, table_parts)
from vannus.ontology.shapes import QUALIFIER_KEYS, normalise_claim, shape_error
from vannus.server.auth import LocalAuth, Principal, pseudonym
from vannus.store import Store

TOOLS = ("search_context", "get_asset", "report_gap", "submit_note")
FORBIDDEN_ARGS = ("principal", "user", "role", "channel", "release")
PURPOSES = ("pipeline", "dashboard", "analysis", "genie_agent", "app", "debugging", "documentation", "review", "other")
HOW_KNOWN = ("query_result", "error_message", "code", "documentation", "user_said")
CLAIM_KEYS = {"about", "predicate", "value", "qualifiers", "domain", "statement", "how_known", "check_sql"}
NOTE_KEYS = {"note_version", "work_ref", "purpose", "assets", "claims", "gaps"}
PERSON_PREFIXES = ("person:", "user:", "principal:", "employee:", "email:", "team_member:")
NOT_AVAILABLE = {"status": "not_available"}

TOOL_SCHEMAS: dict[str, dict] = {
    "search_context": {
        "description": "Search the approved and observed knowledge about the data estate.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "minLength": 1, "maxLength": 200},
                "kinds": {"type": "array", "items": {"type": "string", "enum": list(PHASE1_KINDS)}},
                "limit": {"type": "integer", "minimum": 1, "maximum": 20, "default": 5},
            },
            "required": ["query"],
            "additionalProperties": False,
        },
    },
    "get_asset": {
        "description": "Get one asset with its edges and the approved facts about it, its columns and its edges.",
        "inputSchema": {
            "type": "object",
            "properties": {"node_id": {"type": "string", "minLength": 1}},
            "required": ["node_id"],
            "additionalProperties": False,
        },
    },
    "report_gap": {
        "description": "Report something you needed to know and could not find.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "subject": {"type": "string", "minLength": 1},
                "missing": {"type": "string", "minLength": 1, "maxLength": 300},
                "work_ref": {"type": "string"},
            },
            "required": ["subject", "missing"],
            "additionalProperties": False,
        },
    },
    "submit_note": {
        "description": ("Leave a structured note about what you learned. The note is shown to you before it is sent. "
                        "Each predicate has a fixed claim shape; a claim that does not fit comes back in "
                        "rejected_claims with reason invalid_shape and a hint, and can be sent again corrected."),
        "inputSchema": {
            "type": "object",
            "properties": {
                "note_version": {"type": "integer", "const": 1},
                "work_ref": {"type": "string"},
                "purpose": {"type": "string", "enum": list(PURPOSES)},
                "assets": {"type": "array", "items": {"type": "string"}},
                "claims": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "about": {"type": "array", "items": {"type": "string"}, "minItems": 1},
                            "predicate": {"type": "string", "enum": list(PREDICATES)},
                            "value": {"type": "string"},
                            "qualifiers": {"type": "object", "properties": {"metric": {"type": "string"},
                                                                            "alias": {"type": "string"}},
                                           "additionalProperties": False},
                            "domain": {"type": "string"},
                            "statement": {"type": "string", "minLength": 1, "maxLength": 300},
                            "how_known": {"type": "string", "enum": list(HOW_KNOWN)},
                            "check_sql": {"type": "string"},
                        },
                        "required": ["about", "predicate", "value", "domain", "statement", "how_known"],
                        "additionalProperties": False,
                    },
                },
                "gaps": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"subject": {"type": "string"},
                                       "missing": {"type": "string", "minLength": 1, "maxLength": 300}},
                        "required": ["subject", "missing"],
                        "additionalProperties": False,
                    },
                },
            },
            "required": ["note_version", "purpose"],
            "additionalProperties": False,
        },
    },
}


# -- validation helpers --------------------------------------------------------

def _str(args: dict, key: str, lo: int = 1, hi: int | None = None, required: bool = True) -> str | None:
    if key not in args or args[key] is None:
        if required:
            raise ValidationError(f"missing argument: {key}")
        return None
    v = args[key]
    if not isinstance(v, str):
        raise ValidationError(f"{key} must be a string")
    if len(v) < lo or (hi is not None and len(v) > hi):
        raise ValidationError(f"{key} must be {lo}..{hi} characters")
    return v


def _check_keys(args: Any, allowed: set[str], where: str) -> None:
    if not isinstance(args, dict):
        raise ValidationError(f"{where} must be an object")
    for name in FORBIDDEN_ARGS:
        if name in args:
            raise ValidationError(f"argument '{name}' is not accepted: identity and channel come from the connection")
    unknown = set(args) - allowed
    if unknown:
        raise ValidationError(f"unknown argument(s) in {where}: {sorted(unknown)}")


def _approx_tokens(obj: Any) -> int:
    return math.ceil(len(canonical_json(obj)) / 4)


class _Snapshot:
    """One request's view: the release it reads and the facts it serves."""

    def __init__(self, release_id: str, facts: list[dict]):
        self.release_id = release_id
        self.facts = facts


class ContextServer:
    def __init__(self, store: Store, cfg: Config, auth: LocalAuth, clock: Callable[[], datetime] | None = None):
        self.store = store
        self.cfg = cfg
        self.auth = auth
        self._clock = clock
        self._key = cfg.pseudonym_key() or secrets.token_bytes(32)

    # -- public API ---------------------------------------------------------------
    def call(self, tool: str, args: dict | None, token: str | None) -> dict:
        """Call a tool as the principal the token resolves to, on ``stable``."""
        return self._call("stable", tool, args, token)

    def view(self, channel: str) -> "ServerView":
        """A server bound to an internal channel: ``stable``,
        ``release:<release_id>`` or ``candidate:<proposal_id>``. Used by the
        gate and the measurement runner; never reachable through arguments."""
        if not isinstance(channel, str) or not (
            channel == "stable" or channel.startswith("release:") or channel.startswith("candidate:")
        ):
            raise ValidationError(f"unknown channel: {channel!r}")
        return ServerView(self, channel)

    def tool_listing(self) -> list[dict]:
        """The tools as an MCP listing would show them, including the
        ``requiresUserInteraction`` flag on ``submit_note``."""
        out = []
        for name in TOOLS:
            entry = {"name": name, **json.loads(json.dumps(TOOL_SCHEMAS[name]))}
            if name == "submit_note" and self.cfg.note_preview == "client_prompt":
                entry["_meta"] = {"anthropic/requiresUserInteraction": True}
            out.append(entry)
        return out

    # -- internals ------------------------------------------------------------------
    def _now(self) -> datetime:
        return utc_now(self._clock() if self._clock else None)

    def _snapshot(self, channel: str) -> _Snapshot:
        if channel == "stable":
            rid = F.current_release(self.store)
            return _Snapshot(rid, F.served_facts(self.store, rid))
        if channel.startswith("release:"):
            rid = channel[len("release:"):]
            if not self.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release WHERE release_id = ?", [rid]):
                raise ValidationError(f"unknown release: {rid}")
            return _Snapshot(rid, F.served_facts(self.store, rid))
        # ``candidate:<proposal_id>`` serves the latest rev on its own base;
        # ``candidate:<proposal_id>@<release_id>`` the same bundle on another
        # base (the gate's ``subsumed`` replay on the original base, phase 1c).
        pid, _, other_base = channel[len("candidate:"):].partition("@")
        rows = self.store.query(
            "SELECT bundle_json, base_release_id FROM {catalog}.loop.proposal WHERE proposal_id = ? "
            "ORDER BY rev DESC LIMIT 1",
            [pid],
        )
        if not rows:
            raise ValidationError(f"unknown proposal: {pid}")
        bundle = json.loads(rows[0]["bundle_json"])
        base = rows[0]["base_release_id"]
        if other_base:
            if not self.store.scalar("SELECT COUNT(*) FROM {catalog}.loop.release WHERE release_id = ?", [other_base]):
                raise ValidationError(f"unknown release: {other_base}")
            base = other_base
        return _Snapshot(channel, F.served_facts(self.store, base, candidate_facts=bundle["facts"]))

    def _log(self, principal: Principal | None, tool: str, query: str | None, returned: list[str] | None,
             release_id: str | None, outcome: str, ts: datetime) -> None:
        if principal is not None:
            session_key = pseudonym(self._key, principal.name, ts.date().isoformat())
            team = self.auth.team(principal)
        else:
            session_key, team = None, None
        self.store.execute(
            "INSERT INTO {catalog}.harvest.context_call VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                "call-" + uuid.uuid4().hex[:16],
                session_key,
                team,
                ts,
                tool if tool in TOOLS else "unknown",
                query,
                canonical_json(returned) if returned is not None else None,
                release_id,
                outcome,
            ],
        )

    def _call(self, channel: str, tool: str, args: dict | None, token: str | None) -> dict:
        ts = self._now()
        principal = self.auth.resolve(token)
        try:
            if tool not in TOOLS:
                raise ValidationError(f"unknown tool: {tool!r}")
            if principal is None:
                raise ValidationError("unauthenticated: unknown or missing token")
            args = {} if args is None else args
            if not isinstance(args, dict):
                raise ValidationError("arguments must be an object")
            for name in FORBIDDEN_ARGS:
                if name in args:
                    raise ValidationError(
                        f"argument '{name}' is not accepted: identity and channel come from the connection")
            handler = getattr(self, "_t_" + tool)
            snap = self._snapshot(channel)
            return handler(principal, args, snap, ts)
        except ValidationError:
            self._log(principal, tool, None, None, None, "invalid", ts)
            raise

    # -- visibility -------------------------------------------------------------------
    def _visible_fn(self, principal: Principal) -> Callable[[str], bool]:
        schemas = self.auth.schemas(principal)
        estate = self.cfg.estate_catalog
        cache: dict[str, bool] = {}

        def visible(nid: str) -> bool:
            if nid in cache:
                return cache[nid]
            result = False
            kind = kind_of(nid)
            if kind in ("Table", "Column"):
                p = table_parts(nid)
                result = bool(p) and p[0] == estate and p[1] in schemas
            elif kind == "Edge":
                parts = parse_edge_id(nid)
                result = bool(parts) and visible(parts[0]) and visible(parts[2])
            elif kind == "CodeUnit":
                st = nid.rsplit("#", 1)[-1]
                result = st.split(".")[0] in schemas
            elif kind == "Metric":
                rows = self.store.query(
                    "SELECT dst_id FROM {catalog}.ontology.edge WHERE src_id = ? AND rel = 'MEASURES' "
                    "AND valid_to IS NULL AND status = 'live'",
                    [nid],
                )
                result = all(visible(r["dst_id"]) for r in rows)
            elif kind in ("Repository", "Job"):
                result = True
            cache[nid] = result
            return result

        return visible

    @staticmethod
    def _fact_out(f: dict, release_id: str) -> dict:
        return {
            "fact_id": f["fact_id"],
            "about": list(f["about"]),
            "predicate": f["predicate"],
            "value": f["value"],
            "qualifiers": dict(f.get("qualifiers") or {}),
            "domain": f["domain"],
            "statement": f["statement"],
            "release_id": release_id,
            "last_verified_at": f.get("last_verified_at"),
        }

    def _cap(self, resp: dict, lists: tuple[str, ...]) -> dict:
        cap = self.cfg.response_token_cap
        while _approx_tokens(resp) > cap:
            for key in lists:
                if resp.get(key):
                    resp[key].pop()
                    resp["truncated"] = True
                    break
            else:
                break
        return resp

    # -- tools -------------------------------------------------------------------------
    def _t_get_asset(self, principal: Principal, args: dict, snap: _Snapshot, ts: datetime) -> dict:
        _check_keys(args, {"node_id"}, "get_asset")
        node_id = _str(args, "node_id", 1, 500)
        visible = self._visible_fn(principal)
        resp = self._asset(node_id, visible, snap)
        if resp is None:
            self._log(principal, "get_asset", node_id, [], snap.release_id, "not_available", ts)
            return dict(NOT_AVAILABLE)
        returned = [node_id] + [f["fact_id"] for f in resp["facts"]]
        self._log(principal, "get_asset", node_id, returned, snap.release_id, "ok", ts)
        return resp

    def _asset(self, node_id: str, visible: Callable[[str], bool], snap: _Snapshot) -> dict | None:
        served = {f["fact_id"]: f for f in snap.facts if all(visible(a) for a in f["about"])}
        if node_id.startswith("fact:"):
            f = served.get(node_id)
            if f is None:
                return None
            return {
                "status": "ok",
                "release_id": snap.release_id,
                "node": {"id": node_id, "kind": "Fact", "name": f"{f['predicate']}={f['value']}",
                         "props": {"statement": f["statement"], "domain": f["domain"]}},
                "edges": [],
                "facts": [self._fact_out(f, snap.release_id)],
                "truncated": False,
            }
        if not visible(node_id):
            return None
        rows = self.store.query(
            "SELECT * FROM {catalog}.ontology.node WHERE node_id = ? AND truth_class = 'observed' "
            "AND valid_to IS NULL AND status = 'live'",
            [node_id],
        )
        if not rows:
            return None
        row = rows[0]
        erows = self.store.query(
            "SELECT * FROM {catalog}.ontology.edge WHERE (src_id = ? OR dst_id = ?) AND truth_class = 'observed' "
            "AND valid_to IS NULL AND status = 'live' ORDER BY edge_id",
            [node_id, node_id],
        )
        edges = []
        related = {node_id}
        for e in erows:
            if not visible(e["edge_id"]):
                continue
            out = e["src_id"] == node_id
            edges.append({
                "id": e["edge_id"],
                "rel": e["rel"],
                "other_id": e["dst_id"] if out else e["src_id"],
                "direction": "out" if out else "in",
                "props": loads(e["props_json"], {}) or {},
            })
            related.add(e["edge_id"])
            if out and e["rel"] == "CONTAINS":
                related.add(e["dst_id"])  # the node's columns
        facts = [self._fact_out(f, snap.release_id) for fid, f in sorted(served.items())
                 if set(f["about"]) & related]
        resp = {
            "status": "ok",
            "release_id": snap.release_id,
            "node": {"id": node_id, "kind": row["kind"], "name": row["name"],
                     "props": loads(row["props_json"], {}) or {}},
            "edges": edges,
            "facts": facts,
            "truncated": False,
        }
        return self._cap(resp, ("edges", "facts"))

    def _t_search_context(self, principal: Principal, args: dict, snap: _Snapshot, ts: datetime) -> dict:
        _check_keys(args, {"query", "kinds", "limit"}, "search_context")
        query = _str(args, "query", 1, 200)
        kinds = args.get("kinds")
        if kinds is not None:
            if not isinstance(kinds, list) or not all(isinstance(k, str) for k in kinds):
                raise ValidationError("kinds must be an array of strings")
            lookup = {k.lower(): k for k in PHASE1_KINDS}
            bad = [k for k in kinds if k.lower() not in lookup]
            if bad:
                raise ValidationError(f"unknown kind(s): {bad}")
            kinds = {lookup[k.lower()] for k in kinds}
        limit = args.get("limit", 5)
        if limit is None:
            limit = 5
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
            raise ValidationError("limit must be an integer 1..20")

        tokens = list(dict.fromkeys(query.lower().split()))
        visible = self._visible_fn(principal)
        served = [f for f in snap.facts if all(visible(a) for a in f["about"])]
        statements: dict[str, list[str]] = {}
        for f in served:
            for a in f["about"]:
                statements.setdefault(a, []).append(f["statement"])

        candidates = []
        if kinds is None or kinds - {"Fact"}:
            rows = self.store.query(
                "SELECT node_id, kind, name, props_json, last_verified_at FROM {catalog}.ontology.node "
                "WHERE truth_class = 'observed' AND valid_to IS NULL AND status = 'live' ORDER BY node_id"
            )
            for r in rows:
                if kinds is not None and r["kind"] not in kinds:
                    continue
                if not visible(r["node_id"]):
                    continue
                hay = " ".join([r["node_id"], r["name"], *statements.get(r["node_id"], [])]).lower()
                candidates.append((hay, {
                    "id": r["node_id"], "kind": r["kind"], "name": r["name"],
                    "summary": self._summary(r), "truth_class": "observed",
                    "last_verified_at": iso(r["last_verified_at"]),
                }))
        if kinds is None or "Fact" in kinds:
            for f in served:
                name = f"{f['predicate']}={f['value']}"
                hay = " ".join([f["fact_id"], name, f["statement"]]).lower()
                candidates.append((hay, {
                    "id": f["fact_id"], "kind": "Fact", "name": name, "summary": f["statement"],
                    "truth_class": "asserted", "last_verified_at": f.get("last_verified_at"),
                }))
        scored = []
        for hay, item in candidates:
            found = sum(1 for t in tokens if t in hay)
            score = round(found / len(tokens), 4) if tokens else 0.0
            if score > 0:
                scored.append({**item, "score": score})
        scored.sort(key=lambda it: (-it["score"], it["id"]))
        items = scored[:limit]
        best = items[0]["score"] if items else 0.0
        gap = best < self.cfg.gap_score_threshold
        resp = {"status": "ok", "release_id": snap.release_id, "items": items, "gap_logged": gap, "truncated": False}
        resp = self._cap(resp, ("items",))
        self._log(principal, "search_context", redact(query).text, [i["id"] for i in resp["items"]],
                  snap.release_id, "gap" if gap else "ok", ts)
        return resp

    @staticmethod
    def _summary(row: dict) -> str:
        props = loads(row.get("props_json"), {}) or {}
        kind = row["kind"]
        if kind == "Table":
            return f"Table {row['name']} with columns {', '.join(props.get('columns', []))}"
        if kind == "Column":
            return f"Column {row['name']} ({props.get('data_type', 'unknown type')})"
        if kind == "Metric":
            return f"Metric {row['name']} at grain {props.get('grain')}, revision {props.get('rev')}"
        return f"{kind} {row['name']}"

    def _t_report_gap(self, principal: Principal, args: dict, snap: _Snapshot, ts: datetime) -> dict:
        _check_keys(args, {"subject", "missing", "work_ref"}, "report_gap")
        subject = _str(args, "subject", 1, 500)
        missing = _str(args, "missing", 1, 300)
        work_ref = _str(args, "work_ref", 1, 200, required=False)
        record, _n = redact_obj({"subject": subject, "missing": missing, "work_ref": work_ref})
        self._log(principal, "report_gap", canonical_json(record), [], snap.release_id, "gap", ts)
        return {"status": "accepted"}

    def _t_submit_note(self, principal: Principal, args: dict, snap: _Snapshot, ts: datetime) -> dict:
        _check_keys(args, NOTE_KEYS, "submit_note")
        version = args.get("note_version")
        if isinstance(version, bool) or version != 1:
            raise ValidationError("note_version must be 1")
        purpose = args.get("purpose")
        if purpose not in PURPOSES:
            raise ValidationError(f"purpose must be one of {list(PURPOSES)}")
        work_ref = _str(args, "work_ref", 1, 200, required=False)
        assets = args.get("assets", []) or []
        if not isinstance(assets, list) or not all(isinstance(a, str) for a in assets):
            raise ValidationError("assets must be an array of node ids")
        claims = args.get("claims", []) or []
        gaps = args.get("gaps", []) or []
        if not isinstance(claims, list) or not isinstance(gaps, list):
            raise ValidationError("claims and gaps must be arrays")
        for i, c in enumerate(claims):
            self._validate_claim(c, i)
        for g in gaps:
            _check_keys(g, {"subject", "missing"}, "gap")
            _str(g, "subject", 1, 500)
            _str(g, "missing", 1, 300)

        # Redact every string before anything is stored.
        redacted, count = redact_obj({"work_ref": work_ref, "assets": assets, "claims": claims, "gaps": gaps})
        visible = self._visible_fn(principal)
        accepted_claims: list[dict] = []
        rejected: list[dict] = []
        out_gaps = [dict(g) for g in redacted["gaps"]]
        new_gaps = len(out_gaps)
        for i, c in enumerate(redacted["claims"]):
            c = normalise_claim(c)  # the stored form of a value (excluded_values only)
            reason, hint = self._claim_reason(c, visible)
            if reason is not None:
                rejected.append({"index": i, "reason": reason, **({"hint": hint} if hint else {})})
                if reason == "unknown_subject":
                    out_gaps.append({"subject": c["about"][0], "missing": c["statement"][:300]})
                    new_gaps += 1
                continue
            claim = {
                "about": sorted(c["about"]),
                "predicate": c["predicate"],
                "value": c["value"],
                "qualifiers": dict(c.get("qualifiers") or {}),
                "domain": c.get("domain") or "sales",
                "statement": c["statement"],
                "how_known": c.get("how_known"),
                "check_sql": c.get("check_sql"),
            }
            accepted_claims.append(claim)

        if claims and not accepted_claims and new_gaps == 0:
            self._log(principal, "submit_note", None, [], snap.release_id, "ok", ts)
            return {"status": "rejected", "note_id": None, "redactions": count,
                    "rejected_claims": rejected, "new_gaps": 0}

        seq = self.store.scalar("SELECT COUNT(*) FROM {catalog}.harvest.note") or 0
        body = {"purpose": purpose, "claims": accepted_claims, "gaps": out_gaps}
        note_id = "note-" + sha256_hex(f"{canonical_json(body)}|{iso(ts)}|{seq}")[:16]
        self.store.execute(
            "INSERT INTO {catalog}.harvest.note VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [
                note_id,
                pseudonym(self._key, principal.name, ts.date().isoformat()),
                self.auth.team(principal),
                redacted["work_ref"],
                ts,
                purpose,
                canonical_json(accepted_claims),
                canonical_json(out_gaps),
                count,
            ],
        )
        self._log(principal, "submit_note", None, [note_id], snap.release_id, "ok", ts)
        return {"status": "accepted", "note_id": note_id, "redactions": count,
                "rejected_claims": rejected, "new_gaps": new_gaps}

    @staticmethod
    def _validate_claim(c: Any, i: int) -> None:
        if not isinstance(c, dict):
            raise ValidationError(f"claim {i} must be an object")
        _check_keys(c, CLAIM_KEYS, f"claim {i}")
        about = c.get("about")
        if not isinstance(about, list) or not about or not all(isinstance(a, str) and a for a in about):
            raise ValidationError(f"claim {i}: about must be a non-empty array of ids")
        for key in ("predicate", "value", "statement"):
            if not isinstance(c.get(key), str) or not c[key]:
                raise ValidationError(f"claim {i}: {key} must be a non-empty string")
        if "domain" in c and c["domain"] is not None and (not isinstance(c["domain"], str) or not c["domain"]):
            raise ValidationError(f"claim {i}: domain must be a non-empty string")
        q = c.get("qualifiers")
        if q is not None:
            if not isinstance(q, dict) or set(q) - set(QUALIFIER_KEYS) or not all(isinstance(v, str) for v in q.values()):
                raise ValidationError(f"claim {i}: qualifiers may only hold 'metric' (a metric id) or 'alias'")
        hk = c.get("how_known")
        if hk is not None and hk not in HOW_KNOWN:
            raise ValidationError(f"claim {i}: how_known must be one of {list(HOW_KNOWN)}")
        cs = c.get("check_sql")
        if cs is not None and not isinstance(cs, str):
            raise ValidationError(f"claim {i}: check_sql must be a string")

    def _claim_reason(self, c: dict, visible: Callable[[str], bool]) -> tuple[str | None, str | None]:
        """(reason, hint) for a rejected claim, (None, None) for an accepted one."""
        about = c["about"]
        for a in about:
            if a.lower().startswith(PERSON_PREFIXES) or "[redacted:" in a:
                return "about_person", None
        if c["predicate"] not in PREDICATES:
            return "unknown_predicate", None
        if len(c["statement"]) > 300:
            return "too_long", None
        # Denied and absent look the same (DESIGN §6.2, §7.11 item 7): a subject
        # the caller cannot see is answered exactly like one that does not exist.
        for a in about:
            if not visible(a) or subject_state(self.store, a) != "live":
                return "unknown_subject", None
        # The shape the gate checks too (§7.11 item 10, decision #26). Not
        # stored, not a gap: the agent can send it again corrected.
        live = lambda t: visible(t) and subject_state(self.store, t) == "live"  # noqa: E731

        def measure(metric_id: str) -> list[str] | None:
            # Denied equals absent here too: a measure table the caller cannot see has no columns for it.
            cols = measure_columns(self.store, metric_id)
            rows = self.store.query(
                "SELECT dst_id FROM {catalog}.ontology.edge WHERE src_id = ? AND rel = 'MEASURES' "
                "AND valid_to IS NULL AND status = 'live'", [metric_id])
            if cols is None or not rows or not live(table_of(rows[0]["dst_id"]) or ""):
                return None
            return cols

        hint = shape_error(c, live, lambda cid: column_type(self.store, cid), measure)
        if hint is not None:
            return "invalid_shape", hint
        return None, None


class ServerView:
    """The server bound to one internal channel (gate and measure only)."""

    def __init__(self, server: ContextServer, channel: str):
        self.server = server
        self.channel = channel

    def call(self, tool: str, args: dict | None, token: str | None) -> dict:
        return self.server._call(self.channel, tool, args, token)

    def check(self) -> str:
        """The release id this view serves; ``ValidationError`` if the release
        or proposal does not exist."""
        return self.server._snapshot(self.channel).release_id


__all__ = ["ContextServer", "ServerView", "TOOLS", "TOOL_SCHEMAS"]
