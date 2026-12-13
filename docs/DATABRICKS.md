# Vannus on Databricks (phase 2)

**Status: built and tested offline; deployed once to a trial workspace and partly run there** ([Trial run, 2026-12-13](#trial-run-2026-12-13)). The Databricks backend, the bundle and the App exist and pass offline tests. Everything below that depends on a workspace and is not covered by the trial run is marked **unverified**. This file holds no host, workspace id, warehouse id or token; commands use placeholders in angle brackets.

## What runs where

| Piece | Local (phase 1) | Databricks (phase 2) |
|---|---|---|
| Knowledge layer (`loop`, `harvest`, `harvest_restricted`, `ontology` schemas) | DuckDB file `data_dir/vannus.duckdb`, attached as `{catalog}` | Delta tables in the Unity Catalog catalog `catalog` (default `ai_hub`) |
| Synthetic estate | DuckDB file `data_dir/estate.duckdb`, attached as `{estate}` | Delta tables in a **separate** catalog `estate_catalog` (bundle default `estate`; see open point 1) |
| How SQL runs | one DuckDB connection | the SQL Statement Execution API on one SQL warehouse, through `databricks-sdk` |
| Knowledge and estate Git repositories | `data_dir/knowledge`, `data_dir/estate_repo` | the jobs' `data_dir`, on a Unity Catalog volume (**unverified**: see the open points) |
| Context server | `vannus serve` on 127.0.0.1 | a Databricks App, `app/` |
| Jobs | the CLI | serverless jobs in `bundle/` |

DuckDB stays the default. One code path serves both backends: `vannus.store.open_store` returns a `DatabricksStore` when `backend = "databricks"`, with the same methods (`query`, `execute`, `executemany`, `scalar`, `transaction`, `executor`, `prepare`, `close`).

`store.executor()` is the `Callable[[str], list[dict]]` the phase-2 publisher, extractors and usage harvester are written against. It runs one statement, rendering `{catalog}` and `{estate}` first, and returns its rows. The DuckDB store has the same method.

## Configuration

| Key | Default | Notes |
|---|---|---|
| `backend` | `"duckdb"` | `"databricks"` needs `warehouse_id` |
| `warehouse_id` | `""` | The SQL warehouse every statement runs on. Env `VANNUS_WAREHOUSE_ID` fills it when the file leaves it empty. CLI `--warehouse-id`. Never commit it. |
| `databricks_profile` | `""` | Databricks CLI profile. Env `DATABRICKS_CONFIG_PROFILE` fills it; CLI `--profile`. Empty means the SDK's default authentication; inside a Databricks App that is the App's service principal. |
| `catalog` | `"ai_hub"` | The knowledge catalog. Env `VANNUS_CATALOG`; CLI `--catalog`. |
| `estate_catalog` | `"estate"` | The estate catalog. CLI `--estate-catalog`. The bundle keeps `estate` because of open point 1. |

Use lowercase catalog names. Unity Catalog stores names in lowercase, and Vannus compares `table_catalog = ?` with the configured value; that this matters is from general knowledge, **unverified**.

A local run against a workspace, once a profile is signed in, with every value in a git-ignored `vannus.toml` or on the command line:

```powershell
uv run vannus --backend databricks --profile <profile> --warehouse-id <warehouse-id> estate build
uv run vannus --backend databricks --profile <profile> --warehouse-id <warehouse-id> init
uv run vannus --backend databricks --profile <profile> --warehouse-id <warehouse-id> extract
```

`init` and `estate build` run `CREATE CATALOG IF NOT EXISTS` for their catalog (`DatabricksStore.prepare`), which needs the `CREATE CATALOG` privilege.

`vannus demo` reads its configuration from the file `VANNUS_CONFIG` points at (as in phase 1); it refuses the backend flags rather than ignore them.

`vannus harvest gateway-usage --hours 24` (databricks backend only) runs the P2-ext harvester over `system.ai_gateway.usage` for the last N hours.

## How a statement travels

1. `render_sql` replaces `{catalog}` and `{estate}`.
2. `vannus.backend.dialect.to_databricks` refuses DuckDB-only constructs and makes the rewrites in the table below.
3. `bind_parameters` turns `?` into `:p1`, `:p2`, …; `:name` parameters stay. A `None` value becomes the literal `NULL`.
4. Each value goes as `{"name", "value", "type"}` with a string value (`to_parameter`).
5. `SdkStatementRunner` calls `POST /api/2.0/sql/statements` with `disposition = INLINE`, `format = JSON_ARRAY`, `wait_timeout = 50s` and `on_wait_timeout = CONTINUE`. It then polls `get_statement` until the statement ends (at most 600 s, then it cancels), and reads every result chunk.
6. `from_wire` turns each string back into the Python value DuckDB would have returned, by the column type in the result manifest.

API facts used, from https://docs.databricks.com/api/workspace/statementexecution/executestatement and https://docs.databricks.com/aws/en/dev-tools/sql-execution-tutorial, read 2026-12-13:
- named markers only;
- a parameter without `type` is a STRING, and one without `value` is NULL;
- non-null results are strings;
- INLINE results above 25 MiB abort the statement;
- `wait_timeout` is 5–50 s or 0;
- `CONTINUE` keeps the statement running for polling;
- chunk n comes from `…/result/chunks/{n}`.

## Dialect differences

Every difference between DuckDB and Databricks SQL that Vannus's own statements meet. "Handled" names the place in the code.

| # | Area | DuckDB (phase 1) | Databricks SQL | Handled |
|---|---|---|---|---|
| 1 | Parameter markers | `?` and `$name` | named `:name` only; `?` not supported | `bind_parameters`: `?` → `:pN`; the code's `:name` kept (the DuckDB store turns those into `$name`) |
| 2 | Parameter values | Python objects bound natively | strings plus a SQL `type`, cast by the warehouse | `to_parameter`: `bool` → BOOLEAN, `int` → BIGINT, `float` → DOUBLE, `Decimal` → DECIMAL(38,9), `datetime` → TIMESTAMP (naive UTC, microseconds), `date` → DATE, `str` → STRING |
| 3 | NULL parameters | untyped | a NULL parameter is typed (STRING by default); ANSI store assignment refuses STRING into a numeric or TIMESTAMP column | `inline_nulls`: the literal `NULL`. The refusal is reasoned from Spark's ANSI store-assignment rule, **unverified** on a warehouse |
| 4 | Result values | Python types | every non-null value a string (`JSON_ARRAY`) | `from_wire` by manifest type: INT/LONG/SHORT/BYTE → `int`, DOUBLE/FLOAT → `float`, DECIMAL → `Decimal`, BOOLEAN → `bool`, TIMESTAMP → naive UTC `datetime`, DATE → `date` |
| 5 | Timestamp text | — | wire format not shown on the pages read | parser accepts ISO 8601 with `T` or a space, with `Z`, an offset or neither; converts to naive UTC. Assumes the warehouse session time zone is UTC for TIMESTAMP parameters, **unverified** |
| 6 | Information schema | one `information_schema` across all attached databases, filtered by `table_catalog` / `catalog_name` | one per catalog; the `system` catalog's spans all catalogs | `to_databricks`: `information_schema.x` → `system.information_schema.x`; filters unchanged. That `system.information_schema` covers both catalogs at once is **unverified** |
| 7 | `information_schema.columns.ordinal_position` | 1-based | 0-based ("The position (0-based) of the column", https://docs.databricks.com/aws/en/sql/language-manual/information-schema/columns, read 2026-12-13) | **not rewritten.** Column nodes' `ordinal` property is 0-based on Databricks. `extract/catalog.py` is outside this task |
| 8 | `information_schema.columns.data_type` | `INTEGER`, `VARCHAR`, `DOUBLE`, `DECIMAL(p,s)`, `TIMESTAMP`, `DATE` | simple type names such as `INT`, `STRING`, `DECIMAL` | **not rewritten.** Column nodes' `data_type` property differs by backend; nothing in the loop compares it |
| 9 | Catalogs | `ATTACH '<file>' AS <alias>` | `CREATE CATALOG IF NOT EXISTS <name>` (MANAGED LOCATION optional) | `DatabricksStore.prepare` (from `init_store`) and the estate executor. On Free Edition, whether a catalog can be created without a managed location is **unverified** |
| 10 | Transactions | `BEGIN TRANSACTION` … `COMMIT` / `ROLLBACK` | the Statement Execution API keeps no session; each statement commits by itself | `DatabricksStore.transaction()` sends nothing and is **not atomic**. Vannus validates before it writes, so a refused operation still writes nothing. A failure part-way through a block (network, warehouse) can leave it half written |
| 11 | `ALTER TABLE … RENAME COLUMN` (the demo's schema change) | works | Delta needs column mapping (`delta.columnMapping.mode = 'name'`, reader 2 / writer 5; https://docs.databricks.com/aws/en/delta/column-mapping, read 2026-12-13) | `to_databricks` adds `TBLPROPERTIES ('delta.columnMapping.mode' = 'name')` to every `CREATE TABLE … AS SELECT` (the estate tables) |
| 12 | `executemany` | native | one statement per call | `DatabricksStore.executemany`: `INSERT … VALUES (?, …)` becomes multi-row inserts of 50 rows; anything else runs per row |
| 13 | Result size | unbounded | INLINE stops at 25 MiB | `SdkStatementRunner` raises on a truncated result. Vannus's results are far smaller |
| 14 | DuckDB-only syntax: `INSERT OR REPLACE`, `ON CONFLICT`, `::` casts, `$name`, `SELECT * EXCLUDE`, `ATTACH`, `PRAGMA`, `HUGEINT`/`UBIGINT`/`JSON`/`LIST` types, bare `VARCHAR`, `json_*`, `list_*`, `strftime`/`epoch_ms`, `to_months`, `read_csv` | accepted | not accepted, or different | none is used by the store's statements today. `check_portable` refuses them before anything is sent |
| 15 | Column types in `sql/*.sql` (`STRING`, `INT`, `BIGINT`, `DOUBLE`, `BOOLEAN`, `TIMESTAMP`, `NOT NULL`) | accepted | accepted | no change |
| 16 | `CREATE SCHEMA IF NOT EXISTS c.s`, `DROP SCHEMA … CASCADE`, `UPDATE`, `DELETE`, `ALTER TABLE … ADD COLUMN`, `(VALUES …) AS t(a, b)` | accepted | accepted (sqlglot parse; warehouse **unverified**) | no change |

Outside the store, three phase-1 pieces still use DuckDB directly and stay local: the bench server (`vannus bench-serve`, the analysts' emulated SQL tools), the pilot and the agent measurement (`pilot.py`, `agent_measure.py`). The client planner (`client/planner.py`) writes DuckDB SQL (`to_months`, `EXCLUDE`) for that bench server. It never reaches the Databricks store.

## Tests (offline)

`uv run pytest tests/backend -q`:
- `test_dialect.py`: the rewrites, parameter binding and the refused constructs.
- `test_databricks_store.py`: what the store sends (statement, named typed parameters, batches) on a recording fake runner. Also how it reads the wire format back, the configuration keys, and the SDK runner on a fake workspace client: polling, chunks, failure, truncation.
- `test_databricks_path.py`: the whole `vannus demo` (DESIGN §7.9 behaviours 2–18) with `backend = "databricks"` on `DuckWarehouse`. That fake warehouse takes the Databricks SQL and named parameters and answers in the API's wire shape. Before it runs each statement, it checks the statement with `validate_databricks_sql`:
  - no DuckDB-only construct;
  - no `?` left;
  - sqlglot 30.40 parses it in the `databricks` dialect as one statement, not an opaque command.

  `CREATE CATALOG`, which sqlglot does not model, is checked by a strict regex. The demo holds on this path. The file also covers both estates loaded into a separate `vannus_estate` catalog, the column-mapped rename, and every statement in the package SQL files.
- `test_app.py`: the App over real HTTP on 127.0.0.1, reading the Databricks backend through the fake warehouse. It checks the identity header rules.
- `test_bundle.py`: the bundle's structure, and every bundle file against the JSON schema of the installed Databricks CLI (`databricks bundle schema`, a local command), strictly.

What these tests cannot show: that a warehouse accepts the SQL, how it formats timestamps, and anything about the Apps proxy.

## The bundle (`bundle/`)

```text
bundle/databricks.yml        targets free (profile DEFAULT) and trial (profile trial); variables; the wheel artifact
bundle/resources/jobs.yml    serverless jobs: vannus-estate-load, vannus-harvest, vannus-loop
bundle/resources/catalog.yml schema vannus_runtime and volume files in {catalog}: the jobs' data_dir
bundle/resources/app.yml     the App mcp-vannus, with the SQL warehouse as a resource (CAN_USE)
```

**Variables:**
- `catalog`, default `ai_hub`.
- `estate_catalog`, default `estate` (open point 1).
- `estate_set`, default `estate1`.
- `warehouse_name`, default `Serverless Starter Warehouse`.
- `warehouse_id`, **looked up by name**, so no id is in a file.
- `data_dir`, default `/Volumes/${var.catalog}/vannus_runtime/files/data`.

**Jobs.** Every task is a `python_wheel_task` running the `vannus` console script with `--backend databricks`. Each runs on serverless compute (`environments`, `environment_version: "2"`, the wheel as a dependency).
- **Concurrency.** Each job has `max_concurrent_runs: 1` and one chain of tasks, so the three jobs together never have more than three tasks active. Free Edition allows five (https://docs.databricks.com/aws/en/getting-started/free-edition-limitations, read 2026-12-13 by the orchestrator).
- **No schedules.** Each run starts by hand.
- **The loop job** only collects signals and drafts proposals. Gating, review and publishing stay manual, as in phase 1.

**The wheel.** `bundle deploy` builds it with `uv build --wheel --out-dir app/wheels`, so the App can install it from its own folder (`app/requirements.txt`). `app/wheels/` is git-ignored.

### What was run against the workspaces

`databricks bundle validate` was run on 2026-12-13 with Databricks CLI v1.30.0, and both targets passed (`Validation OK!`). This included the warehouse lookup by name, a read-only call:

```powershell
cd bundle
databricks bundle validate -t free -p DEFAULT
databricks bundle validate -t trial -p trial
```

**Pass `-p` as well as `-t`.** With only `-t`, the CLI fails to find the sign-in. It reports `stored credentials from older CLI versions are no longer used`, even when `databricks auth profiles` shows the profile as valid and plain CLI calls work. The tokens are in the OS keyring (`auth_storage` in `.databrickscfg`). With `-p` the same sign-in is found. The cause is in the CLI, not in the bundle.

The bundle is also checked offline against the CLI's own schema (`test_bundle.py`).

### Trial run (2026-12-13)

The bundle was deployed once, with the owner's yes, to a 14-day trial workspace on Google Cloud (target `trial`). This is what happened, in order:

| Step | Result |
|---|---|
| `bundle deploy -t trial` | Deployed after three fixes, all in commit `53b8bd5`: the wheel built into `app/wheels` is named as the bundle's artifact; `git` runs with `safe.directory=*`, because Unity Catalog volumes are owned by another user id; the CLI returns normally on success, because a wheel task counts `SystemExit(0)` as a failure |
| `vannus-estate-load` (estate build) and `init` | **Ran** on serverless job compute, `git` on a volume path included |
| `extract` | **Cancelled after 30 minutes.** It found 384 nodes on Databricks against about 46 locally, and the backend sends one statement per row. Batching the writes is the obvious fix; it was not made |
| `vannus-harvest` | Ran; it accepted 0 rows. Not investigated |
| The App `mcp-vannus` | Deployed, never started |

Every job run was then cancelled. On the owner's request the trial was cleaned: `bundle destroy -t trial` removed the six bundle resources, and the two synthetic catalogs `ai_hub` and `estate` were dropped.

**The Unity Gateway route was the part that worked.** With the owner's own Claude subscription set up as an Anthropic provider service in Unity Gateway, Claude Code started through the workspace and answered a test message. About 20 minutes later `system.ai_gateway.usage` held two rows for that call (one 429, then one 200 with 43,489 input and 174 output tokens), both with `invocation_metadata.relayed = true` and `coding_agent = claude-code`. The harvester's query was run read-only against them, and `harvest/gateway_usage.py` mapped both rows once the backend had typed their values (raw Statement Execution JSON returns every value as a string). Source for the table: https://docs.databricks.com/gcp/en/ai-gateway/usage-tracking, read 2026-12-13.

This file still holds no host, workspace id or token from the trial.

### Deploy order (for P2-6; each step needs the owner's yes per target)

1. Create the knowledge catalog: run `CREATE CATALOG IF NOT EXISTS ai_hub` once, in the SQL editor. The bundle's schema and volume live in it. A bundle `catalogs` resource exists in the docs (https://docs.databricks.com/aws/en/dev-tools/bundles/resources, read 2026-12-13), but it is not used here: `bundle destroy` would then drop the catalog with everything in it.
2. `databricks bundle deploy -t <target>`. This builds the wheel, uploads it, and creates the schema, the volume, the three jobs and the App.
3. Grant the App's service principal access to both catalogs (placeholders):

   ```sql
   GRANT USE CATALOG, USE SCHEMA, SELECT, MODIFY ON CATALOG ai_hub TO `<app-service-principal>`;
   GRANT USE CATALOG, USE SCHEMA, SELECT ON CATALOG estate TO `<app-service-principal>`;
   ```

4. Run `vannus-estate-load` once, then start the App.
5. For `vannus demo` against a workspace, use catalogs that hold nothing yet. The demo assumes an empty knowledge layer, and `init` creates tables only `IF NOT EXISTS`.

## The App (`app/`)

`app/app.py` serves the four MCP tools of `vannus serve` (`vannus.server.mcp_app.build_app`) over Streamable HTTP at `/mcp`. It listens on `0.0.0.0:$DATABRICKS_APP_PORT` and reads the Databricks backend. `app/app.yaml` sets the command and the environment. The warehouse id comes from the App's SQL warehouse resource (`valueFrom: sql-warehouse`); the catalogs come from plain values, which the bundle's app resource overrides from its variables. Apps facts from https://docs.databricks.com/aws/en/dev-tools/databricks-apps/app-runtime and https://docs.databricks.com/aws/en/generative-ai/mcp/custom-mcp, read 2026-12-13.

### How a client authenticates (**unverified**)

There are two layers.

1. **Databricks: who may reach the App.** The Apps proxy accepts a workspace **OAuth** token from a user with `CAN USE` on the App. Personal access tokens are not accepted ("Personal access tokens aren't supported", custom-mcp page above). From a laptop, `databricks auth token -p <profile>` prints a short-lived OAuth access token.
2. **Vannus: who the caller is.** Vannus identity is still the synthetic phase-1 principal (`principals.yml`), named by the header `X-Vannus-Token`. The App removes any incoming `Authorization` header before the tools see it. Only `X-Vannus-Token` becomes the tools' bearer token. A workspace token is never taken as a Vannus identity (tested offline in `test_app.py`).

Mapping a Databricks user (for example the proxy's forwarded identity headers) to a Vannus principal is later work.

Not yet known:
- whether the proxy passes the `Authorization` header and a custom `X-Vannus-Token` header through to the App;
- how long the OAuth token lasts for a long Claude Code session.

### How Claude Code would connect (**unverified**)

Option A, a plain HTTP MCP server with both headers (the token expires and must be refreshed by hand):

```powershell
claude mcp add --transport http vannus https://<app-url>/mcp --header "Authorization: Bearer <oauth-token-from-databricks-auth-token>" --header "X-Vannus-Token: <synthetic-vannus-token>"
```

Option B, the route Databricks documents for coding agents and custom MCP servers on Apps: the Unity Gateway CLI, `ug mcp add --names "app:mcp-vannus"` (custom-mcp page above). It handles the OAuth token. Whether it can also send the `X-Vannus-Token` header is unknown.

The App is named `mcp-vannus` because the docs recommend the `mcp-` prefix so AI Playground recognises the server; the prefix is not required.

## Open points and unverified items

1. **Estate catalog name in the task files.** `src/vannus/bench/tasks.yml` and `src/vannus/estate2/tasks.yml` write task sources as `table:estate.…`. With any `estate_catalog` other than `estate`, the demo's behaviours 2, 6, 7, 8, 11, 14, 16, 17 and 18 fail. This happens **on DuckDB too** (checked 2026-12-13), so it is a phase-1 limitation, not a Databricks one. The bundle and the App therefore use `estate` for now. The fix is outside this task: render the sources with the configured estate catalog when tasks load.
2. `databricks bundle validate` passed for both targets (above). The `free` target was never deployed; the `trial` target was deployed once (Trial run, above).
3. That a SQL warehouse accepts every statement. sqlglot parsing is the offline stand-in.
4. Timestamp wire format, and the session time zone for TIMESTAMP parameters (rows 2 and 5).
5. NULL parameter handling (row 3), `system.information_schema` covering both catalogs (row 6), `CREATE CATALOG` without a managed location on Free Edition (row 9), and column mapping set at `CREATE TABLE … AS` on a serverless warehouse (row 11).
6. Whether executing a statement starts a stopped warehouse. Not stated on the API pages read; serverless warehouses are expected to start on demand.
7. **Git on Databricks.** `estate build`, `init` and `release publish` run `git` in `data_dir`. Whether serverless job compute has a `git` binary, and whether Git works on a Unity Catalog volume path (FUSE), was unknown. **Partly answered by the trial run:** `estate build` and `init` ran on serverless job compute with `safe.directory=*`. `release publish` was never reached there.
8. The serverless job environment (`environment_version: "2"`, the wheel as a dependency) and `python_wheel_task` with entry point `vannus`. The schema accepts them. **Partly answered by the trial run:** the estate load and harvest jobs ran with this environment; the loop job was not run.
9. The App: installing the wheel by relative path from `app/requirements.txt`, the headers the proxy forwards, the OAuth token from Claude Code, and the 24-hour stop on Free Edition.
10. **Transactions are not atomic** on Databricks (row 10). This is acceptable for a single-writer demo; it is not acceptable for concurrent writers.
11. `vannus harvest gateway-usage`: wired to the P2-ext harvester. Its notes ask for a change to `harvest/usage.py` (column names in the positional INSERT) before a table migrated by `ensure_relayed_column` is written by the JSONL path. That file is outside this task.
