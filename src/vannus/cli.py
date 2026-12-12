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
    p = argparse.ArgumentParser(prog="vannus", description="Vannus phase 1a: the model-free loop on a synthetic estate.")
    p.add_argument("--config", help="path to vannus.toml (default: $VANNUS_CONFIG, else ./vannus.toml)")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("init", help="create the store, the genesis release and the knowledge repository")
    est = sub.add_parser("estate", help="the synthetic estate").add_subparsers(dest="sub", required=True)
    b = est.add_parser("build", help="(re)build the synthetic estate")
    b.add_argument("--scale", type=int, default=1)
    b.add_argument("--seed", type=int, default=0)
    sub.add_parser("extract", help="extract observed rows from the estate")
    sub.add_parser("verify", help="re-check approved facts; mark stale ones")
    s = sub.add_parser("serve", help="run the MCP server (Streamable HTTP on localhost)")
    s.add_argument("--port", type=int, default=8765)

    ing = sub.add_parser("ingest", help="ingest receipts or usage").add_subparsers(dest="sub", required=True)
    ing.add_parser("receipts").add_argument("file")
    ing.add_parser("usage").add_argument("file")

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

    d = sub.add_parser("demo", help="run behaviours 2-18 of DESIGN §7.9 and write docs/EVIDENCE.md")
    d.add_argument("--data-dir", help="empty directory for the run (default: <data_dir>/demo)")
    d.add_argument("--evidence", default="docs/EVIDENCE.md", help="where to write the evidence file")
    return p


def _store(cfg):
    from vannus.store import open_store

    return open_store(cfg)


def run(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    cfg = load_config(args.config)

    if args.cmd == "demo":
        from vannus.demo import run_demo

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

        serve(cfg, port=args.port)
        return 0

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
            else:
                print(f"{args.id} is now rev {review.rebase(store, args.id)}")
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


def main(argv: list[str] | None = None) -> None:
    try:
        code = run(argv)
    except ConfigError as exc:
        print(f"configuration error: {exc}", file=sys.stderr)
        code = 2
    except VannusError as exc:
        print(f"{type(exc).__name__}: {exc}", file=sys.stderr)
        code = exc.exit_code
    sys.exit(code)


if __name__ == "__main__":  # pragma: no cover
    main()
