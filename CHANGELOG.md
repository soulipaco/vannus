# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Changed

- **The README's look**, to the portfolio's visual standard: a first-screen picture of one real fact's path in run 1C (the agent's gap, the person's answer, the gate's replay, held-out H1 before and after, all 90 held-out sessions), a lockup, four real screens, a drawn loop diagram and a chart of every held-out session, each in light and dark. Drawn by `docs/brand/screens.py` from `docs/img/run-1c-records.json`, copied from the run records by `docs/brand/extract_records.py`. The social preview is the light picture. The first, code-drawn banner and bar chart are gone.

### Added

- `docs/ARCHITECTURE.md`: the planes, the path of a fact step by step with its modules, the closed vocabulary, the two clients and the backends.
- `docs/VALIDATION.md`: every check with its command, outcome and where it ran, and what was not validated.

## [0.1.0] - 2026-12-14

The first public version: a prototype, closed as it stands.

### Added

- **Phase 1a, the model-free loop** on a synthetic estate: extraction into a typed graph, a context server with four MCP tools, harvest of receipts, notes and level-1 usage, and the gated loop (signals, proposals with a content digest, gates with a replay and negative controls, approval bound to the digest, releases in a knowledge repository, rollback). `vannus demo` checks 17 behaviours and writes `docs/EVIDENCE.md`.
- **The contract test** (`tests/contract/`, 26 behaviours), written by a separate agent from the design's specification.
- **Phase 1b, measurement with a real agent:** Streamable HTTP server, an emulated SQL bench server, a Claude Code plugin, usage from client output, a pilot and a measured run. Run 1B (36 held-out sessions): no gain from learning only what agents claimed (`docs/RUN-1B.md`).
- **Phase 1c, gap answering:** a gap queue and `vannus gap answer`, estate 2 with six traps the data cannot settle, three-arm measurement. Run 1C (90 held-out sessions): baseline 1 of 30, claims 0 of 30, answers 24 of 30, with an emulated answerer (`docs/RUN-1C.md`, summary in `docs/SUMMARY.md`).
- **Phase 2, Databricks:** a backend on the Statement Execution API, an Asset Bundle with two targets, the context server as a Databricks App, a Unity Catalog publisher, Genie and dashboard readers, and a Unity Gateway usage harvester. Tested offline; deployed once to a trial workspace and partly run (`docs/DATABRICKS.md`).
- Licence (MIT), `NOTICE`, `SECURITY.md`, `CONTRIBUTING.md`, this changelog and a CI workflow.

### Fixed

- Three deployment fixes found on the trial workspace: the wheel artifact name, `git` on Unity Catalog volumes, and the CLI's exit on success.
- The knowledge repository's genesis README is written with LF, so release commit ids, and with them `docs/EVIDENCE.md`, are the same on every platform. Found by the first Linux CI run.
- Unused imports and variables in `demo.py`, `loop/signals.py` and two unit tests.

[0.1.0]: https://github.com/soulipaco/vannus/releases/tag/v0.1.0
