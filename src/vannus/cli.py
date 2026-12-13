"""Command line (DESIGN §7.5). Exit codes: 0 success, 2 invalid input or
configuration, 3 refused (gate, digest, base, plan)."""

from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from vannus.config import load_config
from vannus.errors import ConfigError, VannusError


def _print(obj: Any) -> None:
    if is_dataclass(obj):
        obj = asdict(obj)
    print(json.dumps(obj, indent=2, default=str, sort_keys=True))


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="vannus", description="Vannus: the model-free loop on a synthetic estate "
                                                          "(phase 1a) and the pieces for a real agent (phase 1b).")
    p.add_argument("--config", help="path to vannus.toml (default: $VANNUS_CONFIG, else ./vannus.toml)")
    p.add_argument("--data-dir", help="override data_dir from the configuration")
    p.add_argument("--estate-set", choices=["estate1", "estate2"],
                   help="override estate_set from the configuration (which synthetic estate)")
    p.add_argument("--backend", choices=["duckdb", "databricks"], help="override backend from the configuration")
    p.add_argument("--catalog", help="override catalog (the knowledge layer's catalog)")
    p.add_argument("--estate-catalog", help="override estate_catalog (the estate's catalog)")
    p.add_argument("--warehouse-id", help="databricks backend: the SQL warehouse id (default: warehouse_id, "
                                          "$VANNUS_WAREHOUSE_ID)")
    p.add_argument("--profile", help="databricks backend: the Databricks CLI profile (default: databricks_profile, "
                                     "$DATABRICKS_CONFIG_PROFILE, else the SDK's default authentication)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the store, the genesis release and the knowledge repository")
    est = sub.add_parser("estate", help="the synthetic estate").add_subparsers(dest="sub", required=True)
    b = est.add_parser("build", help="(re)build the synthetic estate")
    b.add_argument("--scale", type=int, default=1)
    b.add_argument("--seed", type=int, default=0)
    sub.add_parser("extract", help="extract observed rows from the estate")
    sub.add_parser("verify", help="re-check approved facts; mark stale ones")
    s = sub.add_parser("serve", help="run the context server (MCP, Streamable HTTP on 127.0.0.1)")
    s.add_argument("--port", type=int, default=8765)
    s.add_argument("--note-preview", choices=["client_prompt", "none"],
                   help="override note_preview from the configuration")
    s.add_argument("--release", help="operator option: serve this release id instead of stable (for a "
                                     "measurement's baseline arm); clients can never choose one")
    bs = sub.add_parser("bench-serve", help="run the bench server (emulated SQL tools; MCP on 127.0.0.1)")
    bs.add_argument("--port", type=int, default=8766)
    bs.add_argument("--max-rows", type=int, default=200)
    bs.add_argument("--timeout", type=float, default=10.0, help="seconds before a query is stopped")
    bs.add_argument("--answers", help="answers file (default: <data_dir>/bench/answers.jsonl)")

    pl = sub.add_parser("pilot", help="phase 1b: one headless Claude Code session per practice task")
    pl.add_argument("--tasks", required=True, help="comma-separated practice task ids, at most 5 (e.g. P1,P4)")
    pl.add_argument("--model", required=True, help="model id passed to the client")
    pl.add_argument("--dry-run", action="store_true", help="print the commands and prompts; run nothing")
    pl.add_argument("--agent-cli", help="path of the Claude Code CLI (default: agent_cli, $VANNUS_AGENT_CLI, PATH)")
    pl.add_argument("--plugin-dir", help="plugin directory with skills/vannus/SKILL.md (default: ./plugin of the checkout)")
    pl.add_argument("--max-turns", type=int, default=20)
    pl.add_argument("--timeout", type=float, default=600.0, help="seconds per session before it is stopped")
    pl.add_argument("--context-port", type=int, default=8765)
    pl.add_argument("--bench-port", type=int, default=8766)
    pl.add_argument("--max-budget-usd", type=float, help="passed to the client as --max-budget-usd")
    pl.add_argument("--run-id", help="name of the run directory (default: timestamp)")
    pl.add_argument("--token-in-config", action="store_true",
                    help="write the synthetic pilot token into the run's mcp.json instead of ${VANNUS_TOKEN} "
                         "(fallback if the client does not expand variables in --mcp-config files)")

    ing = sub.add_parser("ingest", help="ingest receipts or usage").add_subparsers(dest="sub", required=True)
    ing.add_parser("receipts").add_argument("file")
    ing.add_parser("usage").add_argument("file")
    co = ing.add_parser("client-output", help="usage from `claude -p --output-format json` (usage_source = client_output)")
    co.add_argument("file")
    co.add_argument("--requester", required=True, help="principal name, e.g. analyst1")
    co.add_argument("--work-ref")
    co.add_argument("--model", help="model to record when the output names none")

    loop = sub.add_parser("loop", help="signals, proposals, gate").add_subparsers(dest="sub", required=True)
    loop.add_parser("signals")
    loop.add_parser("propose")
    loop.add_parser("gate").add_argument("id")

    rv = sub.add_parser("review", help="show, approve or reject a proposal").add_subparsers(dest="sub", required=True)
    rv.add_parser("show").add_argument("id")
    ap = rv.add_parser("approve")
    ap.add_argument("id")
    ap.add_argument("--digest", required=True)
    ap.add_argument("--role", required=True)
    rj = rv.add_parser("reject")
    rj.add_argument("id")
    rj.add_argument("--role", required=True)
    rj.add_argument("--reason", required=True)
    rv.add_parser("rebase").add_argument("id")
    rv.add_parser("list", help="open proposals in publish order, the tasks each touches, counts by state")

    gp = sub.add_parser("gap", help="the gap queue: gaps agents raised, answered by a person (phase 1c)")
    gsub = gp.add_subparsers(dest="sub", required=True)
    gl = gsub.add_parser("list", help="open gaps grouped by subject, most-raised first")
    gl.add_argument("--json", action="store_true", help="print JSON instead of text")
    ga = gsub.add_parser("answer", help="answer open gaps of one group: a fact, not an issue, or unknown")
    ga.add_argument("ids", nargs="+", help="gap ids from vannus gap list (one group)")
    ga.add_argument("--role", required=True, help="the answerer's role, for example domain_owner; never a name")
    outcome = ga.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--fact", action="store_true", help="answer with a claim (--about, --predicate, --value)")
    outcome.add_argument("--not-an-issue", action="store_true", help="close the gaps; needs --reason")
    outcome.add_argument("--unknown", action="store_true", help="leave the gaps open, marked as seen")
    ga.add_argument("--about", action="append", help="--fact: an id the claim is about (repeat for several)")
    ga.add_argument("--predicate", help="--fact: a predicate of the closed vocabulary")
    ga.add_argument("--value", help="--fact: the value")
    ga.add_argument("--qualifier", action="append", metavar="KEY=VALUE", help="--fact: metric=<id> or alias=<value>")
    ga.add_argument("--domain", help="--fact: the business area (default sales)")
    ga.add_argument("--reason", help="--not-an-issue: why the gap is not an issue")

    hv = sub.add_parser("harvest", help="phase 2: read usage from the workspace").add_subparsers(dest="sub",
                                                                                                 required=True)
    gu = hv.add_parser("gateway-usage", help="Unity Gateway usage (system.ai_gateway.usage), level 1 only; "
                                             "databricks backend")
    gu.add_argument("--hours", type=float, default=24.0, help="the window: the last N hours, ending now (UTC)")

    rl = sub.add_parser("release", help="publish, roll back, stop").add_subparsers(dest="sub", required=True)
    rl.add_parser("publish").add_argument("id")
    rb = rl.add_parser("rollback")
    rb.add_argument("--to", required=True)
    st = rl.add_parser("stop")
    st.add_argument("fact")
    st.add_argument("--reason", required=True)
    rl.add_parser("lift").add_argument("fact")

    m = sub.add_parser("measure", help="measure held-out tasks under a fixed plan")
    m.add_argument("--plan", required=True)
    ma = m.add_argument_group("client = agent (phase 1b): headless Claude Code sessions in two arms")
    ma.add_argument("--model", help="model id passed to the client (required for client = agent)")
    ma.add_argument("--dry-run", action="store_true", help="print every planned session and the total; run nothing")
    ma.add_argument("--agent-cli", help="path of the Claude Code CLI (default: agent_cli, $VANNUS_AGENT_CLI, PATH)")
    ma.add_argument("--plugin-dir", help="plugin directory with skills/vannus/SKILL.md")
    ma.add_argument("--max-turns", type=int, default=20)
    ma.add_argument("--timeout", type=float, default=600.0, help="seconds per session before it is stopped")
    ma.add_argument("--context-port", type=int, default=8765)
    ma.add_argument("--bench-port", type=int, default=8766)
    ma.add_argument("--max-budget-usd", type=float, help="passed to the client as --max-budget-usd")
    ma.add_argument("--run-id", help="name of the run directory (default: timestamp)")
    ma.add_argument("--token-in-config", action="store_true",
                    help="write the synthetic evaluation token into the run's mcp.json")

    d = sub.add_parser("demo", help="run behaviours 2-18 of DESIGN §7.9 and write docs/EVIDENCE.md")
    d.add_argument("--data-dir", help="empty directory for the run (default: <data_dir>/demo)")
    d.add_argument("--evidence", default="docs/EVIDENCE.md", help="where to write the evidence file")
    return p


def _store(cfg):
    from vannus.store import open_store

    return open_store(cfg)


def run(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    overrides: dict[str, Any] = {}
    if args.data_dir:
        overrides["data_dir"] = args.data_dir
    if args.estate_set:
        overrides["estate_set"] = args.estate_set
    for flag, key in (("backend", "backend"), ("catalog", "catalog"), ("estate_catalog", "estate_catalog"),
                      ("warehouse_id", "warehouse_id"), ("profile", "databricks_profile")):
        if getattr(args, flag):
            overrides[key] = getattr(args, flag)
    if args.cmd == "serve" and args.note_preview:
        overrides["note_preview"] = args.note_preview
    if args.cmd in ("pilot", "measure"):
        # A headless run denies a tool flagged for user interaction (DESIGN §3.4),
        # and its usage comes from the client's own output.
        overrides.update(note_preview="none", usage_source="client_output")
    cfg = load_config(args.config, **overrides)

    if args.cmd == "demo":
        from vannus.demo import run_demo

        if any(getattr(args, f) for f in ("backend", "catalog", "estate_catalog", "warehouse_id", "profile")):
            # run_demo reads its own configuration (VANNUS_CONFIG, else ./vannus.toml).
            print("error: demo ignores --backend/--catalog/--estate-catalog/--warehouse-id/--profile; set them "
                  "in the file VANNUS_CONFIG points at", file=sys.stderr)
            return 2

        data_dir = Path(args.data_dir) if args.data_dir else cfg.data_path / "demo"
        try:
            result = run_demo(data_dir, Path(args.evidence))
        except FileExistsError as exc:
            print(f"error: {exc}", file=sys.stderr)
            return 2
        return 0 if result.ok else 1

    if args.cmd == "estate":
        from vannus.estate.build import build_estate

        _print(build_estate(cfg, scale=args.scale, seed=args.seed))
        return 0

    if args.cmd == "serve":
        from vannus.server.mcp_app import serve

        serve(cfg, port=args.port, release=args.release)
        return 0

    if args.cmd == "bench-serve":
        from vannus.bench.server import bench_serve

        bench_serve(cfg, port=args.port, max_rows=args.max_rows, timeout_seconds=args.timeout,
                    answers_path=Path(args.answers) if args.answers else None)
        return 0

    if args.cmd == "pilot":
        from vannus.pilot import PilotOptions, format_dry_run, plan_pilot, resolve_agent_cli, run_pilot

        opts = PilotOptions(
            tasks=tuple(args.tasks.split(",")), model=args.model,
            agent_cli=resolve_agent_cli(cfg, args.agent_cli),
            plugin_dir=Path(args.plugin_dir) if args.plugin_dir else None,
            max_turns=args.max_turns, timeout_seconds=args.timeout, context_port=args.context_port,
            bench_port=args.bench_port, max_budget_usd=args.max_budget_usd, run_id=args.run_id,
            config_path=args.config, token_in_config=args.token_in_config,
        )
        if args.dry_run:
            print(format_dry_run(plan_pilot(cfg, opts)))
            if not opts.agent_cli:
                print("warning: no Claude Code CLI configured (agent_cli, VANNUS_AGENT_CLI or --agent-cli)",
                      file=sys.stderr)
            return 0
        _print(run_pilot(cfg, opts))
        return 0

    if args.cmd == "measure":
        from vannus.loop.measure import read_plan

        plan, _digest = read_plan(args.plan)
        if plan["client"] == "agent":
            return _measure_agent(cfg, args)
        if args.dry_run:
            print("error: --dry-run applies to plans with client = 'agent'", file=sys.stderr)
            return 2

    store = _store(cfg)
    try:
        if args.cmd == "init":
            from vannus.store import init_store

            init_store(store, cfg)
            print(f"initialised {cfg.data_path} (catalog {cfg.catalog})")
        elif args.cmd == "extract":
            from vannus.extract import extract_all

            _print(extract_all(store, cfg))
        elif args.cmd == "verify":
            from vannus.ontology.verify import verify

            _print(verify(store, cfg))
        elif args.cmd == "ingest":
            if args.sub == "receipts":
                from vannus.harvest.receipts import ingest_receipts

                _print(ingest_receipts(store, args.file))
            elif args.sub == "client-output":
                from datetime import datetime, timezone

                from vannus.harvest.client_output import ingest_client_output, parse_result

                result = parse_result(Path(args.file).read_text(encoding="utf-8"))
                spool = cfg.data_path / "usage_spool" / (Path(args.file).stem + ".jsonl")
                _print(ingest_client_output(store, cfg, [{
                    "result": result, "requester": args.requester, "work_ref": args.work_ref,
                    "event_time": datetime.fromtimestamp(Path(args.file).stat().st_mtime, timezone.utc),
                    "model_hint": args.model}], spool))
            else:
                from vannus.harvest.usage import ingest_usage

                _print(ingest_usage(store, cfg, args.file))
        elif args.cmd == "loop":
            if args.sub == "signals":
                from vannus.loop.signals import collect_signals

                _print([asdict(s) for s in collect_signals(store, cfg)])
            elif args.sub == "propose":
                from vannus.loop.proposer import propose

                _print(propose(store, cfg))
            else:
                from vannus.loop.gate import run_gate

                res = run_gate(store, cfg, args.id)
                _print(res)
                return 0 if res.passed else 3
        elif args.cmd == "review":
            from vannus.loop import review

            if args.sub == "show":
                _print(review.show(store, args.id))
            elif args.sub == "approve":
                review.approve(store, args.id, args.digest, args.role)
                print(f"approved {args.id}")
            elif args.sub == "reject":
                review.reject(store, args.id, args.role, args.reason)
                print(f"rejected {args.id}")
            elif args.sub == "list":
                from vannus.loop.order import queue

                _print(queue(store, cfg))
            else:
                print(f"{args.id} is now rev {review.rebase(store, args.id)}")
        elif args.cmd == "gap":
            return _gap(store, cfg, args)
        elif args.cmd == "harvest":
            return _harvest_gateway(store, cfg, args)
        elif args.cmd == "release":
            from vannus.loop import release

            if args.sub == "publish":
                print(release.publish(store, cfg, args.id))
            elif args.sub == "rollback":
                print(release.rollback(store, cfg, args.to))
            elif args.sub == "stop":
                release.stop(store, args.fact, args.reason)
                print(f"stopped {args.fact}")
            else:
                release.lift(store, args.fact)
                print(f"lifted {args.fact}")
        elif args.cmd == "measure":
            from vannus.loop.measure import measure

            _print(measure(store, cfg, args.plan))
    finally:
        store.close()
    return 0


def _harvest_gateway(store, cfg, args) -> int:
    """``vannus harvest gateway-usage``: one half-open UTC window, ending now."""
    from datetime import datetime, timedelta, timezone

    from vannus.harvest.gateway_usage import ensure_relayed_column, harvest_gateway_usage

    if cfg.backend != "databricks":
        print("error: harvest gateway-usage reads system.ai_gateway.usage; it needs backend = databricks",
              file=sys.stderr)
        return 2
    if not args.hours > 0:
        print("error: --hours must be positive", file=sys.stderr)
        return 2
    end = datetime.now(timezone.utc).replace(tzinfo=None, microsecond=0)
    ensure_relayed_column(store)
    _print(harvest_gateway_usage(store, cfg, store.executor(), end - timedelta(hours=args.hours), end))
    return 0


def format_gap_queue(groups: list[dict]) -> str:
    if not groups:
        return "No open gaps."
    out = [f"{len(groups)} open gap group(s), most-raised first (sessions = distinct work refs)."]
    for i, g in enumerate(groups, 1):
        head = g["subject"] or f"no subject: {g['group'][len('question:'):]}"
        out += ["", f"{i}. {head}",
                f"   sessions {g['sessions']}, raised {g['raised']} ({g['without_work_ref']} without a work ref), "
                f"first {g['first_seen']}, last {g['last_seen']}"]
        if g["seen_as_unknown"]:
            out.append(f"   marked unknown at {g['seen_as_unknown']}")
        out.append(f"   gap ids: {' '.join(g['gap_ids'])}")
        out += [f"   - {q}" for q in g["questions"]]
    return "\n".join(out)


def _gap(store, cfg, args) -> int:
    from vannus.errors import ValidationError
    from vannus.loop.gaps import answer_gap, gap_queue

    if args.sub == "list":
        groups = gap_queue(store)
        if args.json:
            _print(groups)
        else:
            print(format_gap_queue(groups))
        return 0
    claim_flags = [n for n in ("about", "predicate", "value", "qualifier", "domain") if getattr(args, n)]
    if claim_flags and not args.fact:
        raise ValidationError(f"--{', --'.join(claim_flags)} only go with --fact")
    if args.reason is not None and not args.not_an_issue:
        raise ValidationError("--reason only goes with --not-an-issue")
    fact = None
    if args.fact:
        qualifiers = {}
        for q in args.qualifier or []:
            key, sep, value = q.partition("=")
            if not sep or not key or not value:
                raise ValidationError(f"--qualifier must be KEY=VALUE, got {q!r}")
            qualifiers[key] = value
        fact = {"about": args.about or [], "predicate": args.predicate, "value": args.value,
                "qualifiers": qualifiers, "domain": args.domain or "sales"}
    if args.not_an_issue and not args.reason:
        raise ValidationError("--not-an-issue needs --reason")
    _print(answer_gap(store, cfg, args.ids, args.role, fact=fact,
                      not_an_issue=args.reason if args.not_an_issue else None, unknown=args.unknown))
    return 0


def _measure_agent(cfg, args) -> int:
    from vannus.agent_measure import dry_run, run_agent_measure
    from vannus.pilot import PilotOptions, resolve_agent_cli

    if not args.model:
        print("error: --model is required for a plan with client = 'agent'", file=sys.stderr)
        return 2
    from vannus.loop.measure import read_plan

    plan, _digest = read_plan(args.plan)
    opts = PilotOptions(
        tasks=tuple(plan["tasks"]), model=args.model, agent_cli=resolve_agent_cli(cfg, args.agent_cli),
        plugin_dir=Path(args.plugin_dir) if args.plugin_dir else None,
        max_turns=args.max_turns, timeout_seconds=args.timeout, context_port=args.context_port,
        bench_port=args.bench_port, max_budget_usd=args.max_budget_usd, run_id=args.run_id,
        config_path=args.config, token_in_config=args.token_in_config,
    )
    if args.dry_run:
        print(dry_run(cfg, args.plan, opts))
        if not opts.agent_cli:
            print("warning: no Claude Code CLI configured (agent_cli, VANNUS_AGENT_CLI or --agent-cli)",
                  file=sys.stderr)
        return 0
    _print(run_agent_measure(cfg, args.plan, opts))
    return 0


def main(argv: list[str] | None = None) -> None:
    try:
        code = run(argv)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        code = 2
    except VannusError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        code = exc.exit_code
    if code:
        sys.exit(code)  # a clean run returns normally: Databricks wheel tasks count SystemExit(0) as a failure


if __name__ == "__main__":  # pragma: no cover
    main()
