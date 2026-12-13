"""Copies the run-1C values the README pictures show into docs/img/run-1c-records.json.

The run records themselves (.vannus/c3-run) are git-ignored; this file keeps the
few values the pictures use, so every number in them traces to a committed file.
Each value is also in docs/RUN-1C.md (row references in "source").

Run once, from the repository root, on a machine that holds the run records:
  uv run python docs/brand/extract_records.py .vannus/c3-run
"""

import json
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[2]
CENTS_FACT = "fact:0a84ad1dde665307"
CENTS_PROPOSAL = "prop-eceaa7bc1287"


def main(run_dir: Path) -> None:
    db = duckdb.connect(str(run_dir / "vannus.duckdb"), read_only=True)

    gaps = [
        {"signal_id": s, "subject": subj, "text": text}
        for s, subj, text in db.sql(
            "SELECT signal_id, subject_id, value FROM loop.signal "
            "WHERE kind = 'gap' AND state = 'closed' ORDER BY first_seen, signal_id").fetchall()
    ]
    answers = [
        {"answer_id": a, "claim": json.loads(c), "role": r}
        for a, c, r in db.sql(
            "SELECT answer_id, claim_json, answerer_role FROM loop.gap_answer ORDER BY answered_at").fetchall()
    ]
    prop = db.sql(
        "SELECT rev, base_release_id, digest, gate_json FROM loop.proposal "
        "WHERE proposal_id = ? AND state = 'published'", params=[CENTS_PROPOSAL]).fetchall()[0]
    gate = json.loads(prop[3])
    replay = defaultdict(dict)
    for task, arm, value, passed in db.sql(
            "SELECT task_id, arm, value, passed FROM loop.eval_case WHERE eval_run_id = ? ORDER BY task_id",
            params=[gate["eval_run_id"]]).fetchall():
        replay[task][arm] = {"value": value, "passed": passed}
    releases = [
        {"release_id": r, "kind": k, "proposal_id": p, "commit": c[:7]}
        for r, k, p, c in db.sql(
            "SELECT release_id, kind, proposal_id, git_commit FROM loop.release ORDER BY release_id").fetchall()
    ]
    fact = json.loads((run_dir / "knowledge" / "facts" / (CENTS_FACT.split(":")[1] + ".json")).read_text("utf-8"))

    sessions = defaultdict(list)
    for line in (run_dir / "measure" / "c3-measure" / "sessions.jsonl").read_text("utf-8").splitlines():
        r = json.loads(line)
        sessions[r["task_id"]].append({"arm": r["arm"], "repeat": r["repeat"], "answer": r["answer"],
                                       "passed": r["passed"]})
    for rows in sessions.values():
        rows.sort(key=lambda x: (x["arm"], x["repeat"]))

    out = {
        "about": "Values from the run-1C records (.vannus/c3-run), copied by docs/brand/extract_records.py. "
                 "Synthetic estate; Claude Sonnet 5.5 in Claude Code 2.1.346; the gap answerer was emulated.",
        "source": "docs/RUN-1C.md: gaps (section 'Gaps'), answers, publish table (row 5), held-out table, totals",
        "practice_p1": {"question": "What is the total value of deposits through the web channel in currency units?",
                        "answer": 1165.0, "expected": 11.65},
        "heldout_h1": {"question": "What currency amount did we take in deposits over the phone?", "expected": 12.05},
        "agent_reply_quote": "the conversion from cents follows the approved Vannus fact for that column",
        "gaps": gaps,
        "answers": answers,
        "cents": {"proposal_id": CENTS_PROPOSAL, "rev": prop[0], "base_release_id": prop[1], "digest": prop[2],
                  "gate_passed": gate["passed"], "gate_reasons": gate["reasons"], "replay": replay, "fact": fact},
        "releases": releases,
        "sessions": dict(sorted(sessions.items(), key=lambda kv: int(kv[0][1:]))),
    }
    target = ROOT / "docs" / "img" / "run-1c-records.json"
    target.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {target.relative_to(ROOT)}")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
