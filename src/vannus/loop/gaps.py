"""The gap queue and gap answers (phase 1c, decision #30).

Run 1b showed that the traps an agent cannot settle from the data surface
only as gaps (``docs/RUN-1B.md``). Here a person answers them, through the
normal loop and never past it.

``gap_queue`` (``vannus gap list``) groups the open gap signals by subject,
or by normalised question text when a gap has no subject (a search that
found nothing, or ``report_gap`` with subject ``unknown``). Each group shows
its gap ids, the number of distinct sessions (work refs) that raised it, the
questions as the agents wrote them, and when it was first and last seen.
Groups are sorted by session count, most first, then by age, oldest first.
Gaps from the evaluation team are never listed (decision #27).

``answer_gap`` (``vannus gap answer``) records exactly one outcome for one or
more gap ids of one group:

- ``fact``: a claim (subject, predicate, value, qualifiers, domain), checked by
  the shape validator ``submit_note`` uses (decision #26). It becomes an
  ``answer`` signal, eligible by authority, which then takes the normal path:
  proposal, automatic gate, replay gate, review bound to the digest, release.
  The gaps it answers close; they open again if the answer's proposal is
  rejected (``review.reject``).
- ``not_an_issue`` with a reason: the gaps close.
- ``unknown``: the gaps stay open and are marked as seen.

An answer records the answerer's role only, never a name (DESIGN §3.3), and
every string in it passes through the redactor, as a note does.
"""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any

from vannus._util import canonical_json, iso, loads, sha256_hex, utc_now
from vannus.config import Config
from vannus.errors import ValidationError
from vannus.harvest.redact import redact, redact_obj
from vannus.loop.signals import answer_signal_id, gap_occurrences
from vannus.ontology.graph import PREDICATES, column_type, measure_columns, subject_state
from vannus.ontology.shapes import QUALIFIER_KEYS, normalise_claim, shape_error

OUTCOMES = ("fact", "not_an_issue", "unknown")
NO_SUBJECT = ("", "unknown")
PERSON_PREFIXES = ("person:", "user:", "principal:", "employee:", "email:", "team_member:")
_NON_WORD = re.compile(r"[^a-z0-9]+")


def normalise_question(text: str | None) -> str:
    return _NON_WORD.sub(" ", (text or "").lower()).strip()


def group_key(subject: str, missing: str | None) -> str:
    """The subject, or ``question:<normalised text>`` for a gap without one."""
    if subject not in NO_SUBJECT and not subject.startswith("query:"):
        return subject
    text = missing if missing else subject[len("query:"):] if subject.startswith("query:") else ""
    return "question:" + normalise_question(text)


def _gap_states(store) -> dict[str, str]:
    return {r["signal_id"]: r["state"] for r in store.query(
        "SELECT signal_id, state FROM {catalog}.loop.signal WHERE kind = 'gap'")}


def _seen_unknown(store) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for r in store.query(
        "SELECT gap_ids_json, answered_at FROM {catalog}.loop.gap_answer WHERE outcome = 'unknown' "
        "ORDER BY answered_at, answer_id"
    ):
        for g in loads(r["gap_ids_json"], []) or []:
            out[g] = r["answered_at"]
    return out


def _open_occurrences(store) -> list[dict]:
    states = _gap_states(store)
    return [o for o in gap_occurrences(store) if states.get(o["gap_id"], "open") == "open"]


def gap_queue(store) -> list[dict]:
    """Open gaps grouped for a person to answer, most-raised first."""
    seen = _seen_unknown(store)
    groups: dict[str, dict] = {}
    for o in _open_occurrences(store):
        key = group_key(o["subject"], o["missing"])
        g = groups.get(key)
        if g is None:
            g = groups[key] = {"group": key, "subject": None if key.startswith("question:") else key,
                               "gap_ids": [], "_refs": set(), "raised": 0, "without_work_ref": 0,
                               "questions": [], "_first": o["seen_at"], "_last": o["seen_at"]}
        if o["gap_id"] not in g["gap_ids"]:
            g["gap_ids"].append(o["gap_id"])
        g["raised"] += 1
        if o["work_ref"]:
            g["_refs"].add(o["work_ref"])
        else:
            g["without_work_ref"] += 1
        question = o["missing"] or (o["subject"][len("query:"):] if o["subject"].startswith("query:") else None)
        if question and question not in g["questions"]:
            g["questions"].append(question)
        g["_first"] = min(g["_first"], o["seen_at"])
        g["_last"] = max(g["_last"], o["seen_at"])
    out = []
    for g in groups.values():
        marks = [seen[i] for i in g["gap_ids"] if i in seen]
        out.append({
            "group": g["group"], "subject": g["subject"], "gap_ids": g["gap_ids"],
            "sessions": len(g["_refs"]), "raised": g["raised"], "without_work_ref": g["without_work_ref"],
            "questions": g["questions"], "first_seen": iso(g["_first"]), "last_seen": iso(g["_last"]),
            "seen_as_unknown": iso(max(marks)) if marks else None, "_first": g["_first"],
        })
    out.sort(key=lambda g: (-g["sessions"], g["_first"], g["group"]))
    for g in out:
        del g["_first"]
    return out


def _role(role: Any) -> str:
    if not isinstance(role, str) or not role.strip():
        raise ValidationError("--role must be a non-empty role, for example domain_owner")
    r = redact(role.strip())
    if r.count or len(role) > 100:
        raise ValidationError("--role must name a role, never a person or a contact")
    return role.strip()


def _claim(store, fact: Any) -> tuple[dict, int]:
    """The answered fact in stored form, after redaction and the shape check."""
    if not isinstance(fact, dict):
        raise ValidationError("a fact answer needs a claim")
    unknown = set(fact) - {"about", "predicate", "value", "qualifiers", "domain"}
    if unknown:
        raise ValidationError(f"claim: unknown keys {sorted(unknown)}")
    about = fact.get("about")
    if not isinstance(about, list) or not about or not all(isinstance(a, str) and a for a in about):
        raise ValidationError("claim: about must hold at least one id (--about)")
    for key in ("predicate", "value"):
        if not isinstance(fact.get(key), str) or not fact[key]:
            raise ValidationError(f"claim: {key} must be a non-empty string (--{key})")
    q = fact.get("qualifiers") or {}
    if not isinstance(q, dict) or set(q) - set(QUALIFIER_KEYS) or not all(isinstance(v, str) and v
                                                                          for v in q.values()):
        raise ValidationError(f"claim: qualifiers may only hold {list(QUALIFIER_KEYS)} (--qualifier key=value)")
    domain = fact.get("domain") or "sales"
    if not isinstance(domain, str):
        raise ValidationError("claim: domain must be a string (--domain)")
    claim = {"about": sorted(about), "predicate": fact["predicate"], "value": fact["value"],
             "qualifiers": dict(q), "domain": domain}
    claim, count = redact_obj(claim)
    claim = normalise_claim(claim)
    for a in claim["about"]:
        if a.lower().startswith(PERSON_PREFIXES) or "[redacted:" in a:
            raise ValidationError("about_person: a fact may not be about a person")
    if claim["predicate"] not in PREDICATES:
        raise ValidationError(f"unknown_predicate: predicate must be one of {list(PREDICATES)}")
    for a in claim["about"]:
        if subject_state(store, a) != "live":
            raise ValidationError(f"unknown_subject: {a} is not a live id Vannus knows")
    hint = shape_error(claim, lambda t: subject_state(store, t) == "live", lambda c: column_type(store, c),
                       lambda m: measure_columns(store, m))
    if hint is not None:
        raise ValidationError(f"invalid_shape: {hint}")
    return claim, count


def _ensure_gap_rows(store, occurrences: list[dict], ts: datetime) -> None:
    known = set(_gap_states(store))
    for o in occurrences:
        if o["gap_id"] in known:
            continue
        store.execute(
            "INSERT INTO {catalog}.loop.signal VALUES (?, 'gap', ?, NULL, ?, NULL, '[]', NULL, 'open', ?, ?)",
            [o["gap_id"], o["subject"], o["missing"], ts, ts],
        )
        known.add(o["gap_id"])


def answer_gap(store, cfg: Config, gap_ids: list[str], role: str, *, fact: dict | None = None,
               not_an_issue: str | None = None, unknown: bool = False, now: datetime | None = None) -> dict:
    """Record one answer for open gaps of one group. Exactly one of ``fact``
    (a claim), ``not_an_issue`` (a reason) or ``unknown``. A refused answer
    raises ``ValidationError`` and changes nothing."""
    chosen = [name for name, given in (("fact", fact is not None), ("not_an_issue", not_an_issue is not None),
                                       ("unknown", bool(unknown))) if given]
    if len(chosen) != 1:
        raise ValidationError("give exactly one of --fact, --not-an-issue or --unknown")
    outcome = chosen[0]
    role = _role(role)
    if not isinstance(gap_ids, (list, tuple)) or not gap_ids or not all(isinstance(g, str) and g for g in gap_ids):
        raise ValidationError("name at least one gap id")
    gap_ids = list(dict.fromkeys(gap_ids))
    occurrences = _open_occurrences(store)
    by_id: dict[str, list[dict]] = {}
    for o in occurrences:
        by_id.setdefault(o["gap_id"], []).append(o)
    missing = [g for g in gap_ids if g not in by_id]
    if missing:
        raise ValidationError(f"not an open gap: {', '.join(missing)} (see vannus gap list)")
    keys = {group_key(by_id[g][0]["subject"], by_id[g][0]["missing"]) for g in gap_ids}
    if len(keys) != 1:
        raise ValidationError("one answer covers gaps of one group only; answer the other groups separately")

    claim, reason, count, signal_id = None, None, 0, None
    if outcome == "fact":
        claim, count = _claim(store, fact)
        signal_id = answer_signal_id(claim)
    elif outcome == "not_an_issue":
        if not isinstance(not_an_issue, str) or not not_an_issue.strip():
            raise ValidationError("--not-an-issue needs --reason with a non-empty text")
        r = redact(not_an_issue.strip()[:300])
        reason, count = r.text, r.count

    ts = utc_now(now)
    seq = store.scalar("SELECT COUNT(*) FROM {catalog}.loop.gap_answer") or 0
    answer_id = "ans-" + sha256_hex(canonical_json(
        {"gaps": gap_ids, "outcome": outcome, "claim": claim, "reason": reason, "role": role,
         "at": iso(ts), "seq": seq}))[:16]
    with store.transaction():
        _ensure_gap_rows(store, [by_id[g][0] for g in gap_ids], ts)
        store.execute(
            "INSERT INTO {catalog}.loop.gap_answer VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [answer_id, canonical_json(gap_ids), outcome, canonical_json(claim) if claim else None, reason, role,
             count, signal_id, ts],
        )
        if outcome in ("fact", "not_an_issue"):
            for g in gap_ids:
                store.execute("UPDATE {catalog}.loop.signal SET state = 'closed', last_seen = ? WHERE signal_id = ?",
                              [ts, g])
        if outcome == "fact":
            refs = [f"gap:{g}" for g in gap_ids]
            row = store.query("SELECT state, work_refs_json FROM {catalog}.loop.signal WHERE signal_id = ?",
                              [signal_id])
            if not row:
                store.execute(
                    "INSERT INTO {catalog}.loop.signal VALUES (?, 'answer', ?, ?, ?, ?, ?, NULL, 'eligible', ?, ?)",
                    [signal_id, claim["about"][0], claim["predicate"], claim["value"], claim["domain"],
                     canonical_json(sorted(refs)), ts, ts],
                )
            else:
                merged = sorted(set(loads(row[0]["work_refs_json"], []) or []) | set(refs))
                store.execute(
                    "UPDATE {catalog}.loop.signal SET work_refs_json = ?, last_seen = ? WHERE signal_id = ?",
                    [canonical_json(merged), ts, signal_id],
                )
    out = {"answer_id": answer_id, "outcome": outcome, "gap_ids": gap_ids, "role": role, "redactions": count}
    if claim:
        out.update(claim=claim, signal_id=signal_id,
                   next="vannus loop propose, then gate, review and publish as for any proposal")
    if reason:
        out["reason"] = reason
    return out


def reopen_answered_gaps(store, signal_ids: list[str]) -> list[str]:
    """When an answer's proposal is rejected, the gaps it closed open again:
    a rejected answer must not silence the question. Returns the gap ids."""
    reopened = []
    for sid in signal_ids:
        rows = store.query("SELECT kind, work_refs_json FROM {catalog}.loop.signal WHERE signal_id = ?", [sid])
        if not rows or rows[0]["kind"] != "answer":
            continue
        for ref in loads(rows[0]["work_refs_json"], []) or []:
            if ref.startswith("gap:"):
                gid = ref[len("gap:"):]
                store.execute("UPDATE {catalog}.loop.signal SET state = 'open' WHERE signal_id = ? AND kind = 'gap' "
                              "AND state = 'closed'", [gid])
                reopened.append(gid)
    return reopened


__all__ = ["gap_queue", "answer_gap", "group_key", "normalise_question", "reopen_answered_gaps", "OUTCOMES"]
