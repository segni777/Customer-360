# Customer 360 · Billing & Support Operations

A complete local data engineering project that combines a paginated CRM API, billing CSV batches, and support JSON into a reliable customer attention queue.

**Business question:** Which active customers have overdue invoices and unresolved support cases, and can account operations trust the numbers?

Built for learning and demonstrating Python, SQL, data modeling, incremental processing, data quality, privacy boundaries, and technical communication. All records are synthetic. No cloud account or paid service is needed.

![Customer 360 dashboard](docs/dashboard-preview.jpg)

**Preview without installing:** open [`demo/dashboard.html`](demo/dashboard.html). This is a saved synthetic demo snapshot; `c360 demo` regenerates live outputs under `data/public/`.

## What it does

- Reads CRM data through a real local HTTP API with pagination, timeouts and bounded retries.
- Preserves immutable source batches and raw receipts in a restricted Bronze layer.
- Validates records, resolves customers through explicit source-ID mappings, and quarantines bad rows with reason codes.
- Applies inserts and newer updates without duplicating current-state entities on reruns.
- Handles stale updates, duplicate deliveries, conflicting versions and additive schema changes explicitly.
- Builds Silver and Gold in one database transaction and reconciles financial totals before committing.
- Excludes contact fields and ticket bodies from Silver/Gold; exports only approved analytics fields.
- Generates an interactive standalone dashboard, CSV/JSON exports, and a data dictionary with reviewed column mappings.
- Includes pytest integration tests, executable dbt models/data tests, CI configuration, a Dockerfile and an optional Airflow 3 DAG.

## Quick start

Use Python **3.11 or newer**; the project was validated locally on Python 3.13.7. Start in this repository directory.

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.lock
python -m pip install --no-deps -e .
c360 demo
c360 serve
```

Open **http://127.0.0.1:8080/dashboard.html**. Stop the server with Ctrl+C. You can also open `data/public/dashboard.html` directly: its data and JavaScript are embedded, with no external CDN or API dependency.

On Windows, activate using `.venv\Scripts\Activate.ps1` in PowerShell. The `make` examples below are optional; their underlying commands work without Make. Windows privacy boundaries require appropriate filesystem ACLs.

For a minimal runtime install, use `python -m pip install -r requirements.txt` followed by `python -m pip install --no-deps -e .`. Add the development lock when you want pytest and dbt. Keep the source checkout: SQL models and templates are loaded from the repository. Editable installation is the supported installation mode.

`demo` generates two deterministic batches, starts an ephemeral loopback CRM API, fetches four pages for the initial CRM snapshot, processes both batches, and exports the result. If local networking is unavailable, run `c360 demo --offline` to use the same pre-generated CRM snapshot.

### Expected final results

| Measure | Expected value |
|---|---:|
| Customers | 24 |
| Current invoices | 48 |
| Current support tickets | 36 |
| Raw source receipts across two batches | 118 |
| Accepted receipts, including duplicates/stale events | 113 |
| Quarantined receipts | 5 |
| Overdue balance, USD | $11,870.00 |
| Unresolved tickets | 23 |
| Urgent customer accounts | 13 |

These are measured fixture results, not production benchmarks or actual business savings. The dashboard distinguishes quarantined input from accepted data so completeness limitations remain visible.

## Architecture

```mermaid
flowchart LR
  A[CRM JSON API] --> B[Bronze: immutable receipts]
  C[Billing CSV] --> B
  D[Support JSON] --> B
  B --> V[Contracts + identity mapping]
  V --> Q[Restricted quarantine]
  V --> S[Silver: current valid entities]
  S --> I[Invoices aggregated per customer]
  S --> T[Tickets aggregated per customer]
  I --> G[Gold: Customer 360]
  T --> G
  S --> G
  G --> R[Reconciliation + commit]
  R --> E[Allowlisted dashboard / CSV / JSON]
```

| Component | Technology | Reason |
|---|---|---|
| Ingestion and contracts | Python standard library | Transparent parsing, API behavior, and error handling |
| Analytical storage | DuckDB | Local transactions, decimal arithmetic and SQL analytics |
| Transformations | SQL shared with dbt | Inspectable logic and one source of truth for metrics |
| Model validation | dbt Core + dbt-duckdb | Uniqueness, relationships, allowed values, financial reconciliation |
| Pipeline tests | pytest | Verify failure recovery, idempotency and privacy behavior |
| Presentation | Static HTML/CSS/JavaScript | Interactive filters and CSV downloads without a running application backend |
| Orchestration extension | Airflow 3 DAG | Retryable ingestion and publishing after input batches land |

Read [architecture and tradeoffs](docs/architecture.md) for grains, version handling, atomicity, privacy boundaries, and scaling limitations.

### Why invoice totals do not get inflated

A customer can have multiple invoices and multiple tickets. Joining those raw tables directly multiplies rows. For customer `C001`, two invoices totaling $150 and two tickets could incorrectly become $300.

The pipeline aggregates invoices to one row per customer, aggregates support to one row per customer, and then joins those two results. The test suite verifies $150 before the second batch and $50 after a $100 invoice is marked paid.

## Run individual steps

```bash
# Generate source files. Existing edited fixtures are never silently overwritten.
c360 seed

# Process the initial batch in a fresh directory.
c360 --data-dir ./data/walkthrough seed
c360 --data-dir ./data/walkthrough run --batch 2026-12-01 --as-of 2026-12-01

# Apply the next batch: invoice paid, ticket closed, customer segment updated.
c360 --data-dir ./data/walkthrough run --batch 2026-12-02 --as-of 2026-12-02

# Retry the same batch. Current-state rows and totals stay unchanged.
c360 --data-dir ./data/walkthrough run --batch 2026-12-02 --as-of 2026-12-02

# Rebuild public files from the last committed warehouse, without reingesting.
c360 publish
```

Place the global `--data-dir` option **before** the subcommand. All dates are explicit business dates. `demo` uses December 2 for both batches so it can be rerun against its existing final state. An older `as_of` date is rejected after a newer successful run because this warehouse stores current state, not historical snapshots.

### Explore the CRM API

```bash
# Terminal 1
c360 seed
c360 mock-api --port 8765

# Terminal 2
curl 'http://127.0.0.1:8765/customers?batch=2026-12-01&page=1'
c360 fetch-crm --url http://127.0.0.1:8765 --batch 2026-12-01
```

The client follows `next_page`, checks schema consistency, retries transient HTTP failures, and writes the completed snapshot atomically. A cyclic page sequence is rejected. The API is a read-only synthetic demo with no authentication and only binds to loopback. In a real CRM, stable pagination requires a snapshot token or equivalent source guarantee.

## Verify the project

```bash
python -m pytest -q

# Run the demo first so the Silver source tables exist.
c360 demo
export C360_DB="$PWD/data/private/warehouse.duckdb"
export DBT_SEND_ANONYMOUS_USAGE_STATS=false
dbt build --project-dir dbt --profiles-dir dbt --vars '{as_of: "2026-12-02"}'
dbt docs generate --project-dir dbt --profiles-dir dbt --vars '{as_of: "2026-12-02"}'
c360 publish
```

PowerShell equivalents for the environment variables:

```powershell
$env:C360_DB = "$PWD/data/private/warehouse.duckdb"
$env:DBT_SEND_ANONYMOUS_USAGE_STATS = "false"
```

The initial verified build passes **21 pytest cases** and **20 dbt data tests**, and materializes **three dbt models**. See [validation details](docs/validation.md) for the final recorded checks and limits.

`make verify` runs pytest, the demo, dbt build, and export. Avoid concurrent writers to DuckDB. The CLI transaction path renders the same SQL files used by dbt; it does not invoke dbt itself. Use the same business date when rebuilding with dbt. dbt model execution is independently tested but does not provide the CLI's all-layer transaction boundary.

### Test scenarios included

| Scenario | Expected behavior |
|---|---|
| Exact batch rerun | No duplicate entities or receipts; a new execution audit is added |
| Newer invoice/ticket version | Current-state row changes; customer metrics update |
| Older version arrives late | Counted as stale; newer state is retained |
| Same timestamp, different values | Conflicting receipt quarantined |
| Invalid/negative/non-finite/over-precision amount | Quarantined, never silently coerced |
| Unknown customer reference | Quarantined; can resolve after a valid mapping and replay |
| Ambiguous source ID mapping | New conflicting mapping quarantined |
| Additional optional CRM column | Recorded, ignored by the curated field allowlist |
| Missing required source column | Batch fails; last published Gold remains intact |
| Exception after ingestion | All transaction changes roll back |
| API transient error | Bounded retry |
| API pagination cycle | Failure without a partial snapshot |
| PII export check | Synthetic email, phone, names and raw ticket text absent |

## Data contract and business rules

The complete required-field lists are in [`contracts.py`](src/customer360/contracts.py). JSON sources have a `fields` array and a `records` array. Billing uses a CSV header. Required fields are present even in an empty source batch.

- **Identity:** CRM supplies a canonical `account_key` and explicit billing/support IDs. Matching is exact. No probabilistic matching is claimed.
- **Version:** `updated_at` must include a timezone; comparisons use UTC.
- **Money:** USD only; nonnegative amounts with at most two decimal places. No currency conversion, credit notes or partial payments in this scope.
- **Overdue:** Invoice is `open` and `due_date < as_of`. Due today is not overdue.
- **Unresolved:** Ticket status is `open` or `pending`.
- **Urgent:** Active account has both overdue balance and unresolved tickets.
- **Review:** Active account has overdue balance or a high-priority unresolved ticket, without meeting the urgent rule.
- **Inactive:** Inactive customers are labeled separately; their amounts still appear in all-account totals.
- **Deletions:** Soft state transitions are supported; physical delete/tombstone handling is a future CDC extension.

The dataset intentionally contains missing segment, invalid amount, unmatched customer, invalid ticket priority and conflicting invoice version examples. A quarantined row is excluded from analytics. Totals reconcile to accepted data and may be incomplete relative to the original business source.

## Privacy and lineage

Only synthetic data belongs in this project. There is no need for real customer information to demonstrate these techniques.

| Location | Contents | Sharing boundary |
|---|---|---|
| `data/private/incoming/` | Raw CRM/billing/support batches | Restricted local operator |
| `data/private/warehouse.duckdb` | Bronze payloads, quarantine, Silver, Gold, audit | Restricted local operator |
| `data/public/` | Approved aggregate fields, synthetic IDs, quality counts | Demo viewer |

On POSIX, the private directory uses mode `0700` and the database `0600`. The dashboard server serves only the public directory and binds to `127.0.0.1`. DuckDB schemas are organizational, not user authorization boundaries. A person who can read the database can read Bronze.

Personal contact fields and ticket text are excluded by allowlists. This is not a regulatory compliance certification or a claim that identifiers make data anonymous. A production deployment would need separate access-controlled raw and curated storage, approved identity handling, audit logs, retention policies, and authentication.

The pipeline generates:

- `data/public/data_dictionary.md`: actual Gold SQL types plus reviewed source-to-target column definitions.
- `data/public/customer_360.csv`: one row per customer.
- `data/public/customer_360.json`: the same analytics plus safe operational metadata.
- `data/public/dashboard.html`: self-contained interactive presentation.
- `dbt/target/`: model catalog and model-level lineage after `dbt docs generate`.

Column mappings are explicit reviewed metadata, not automatically inferred column-level SQL lineage. Silver's `source_batch` and `source_row` trace each accepted current record back to its Bronze receipt.

## Repository guide

```text
customer-360/
├── src/customer360/
│   ├── api.py              # Local paginated API + retrying snapshot client
│   ├── cli.py              # demo, seed, run, publish, serve, mock-api, fetch-crm
│   ├── contracts.py        # Required fields, types, enums, safe error codes
│   ├── pipeline.py         # Transactions, immutable batches, versioned upserts
│   ├── report.py           # Allowlisted exports + dictionary generation
│   └── seed.py             # Deterministic dirty source data, two batches
├── dbt/
│   ├── models/             # Shared Gold SQL and model/source tests
│   └── tests/              # Financial reconciliation assertions
├── templates/dashboard.html
├── tests/                  # Integration and failure-scenario tests
├── airflow/dags/           # Optional manually triggered Airflow 3 DAG
├── docs/                   # Architecture, interview guide, validation, screenshots
├── demo/                   # Saved synthetic outputs; open dashboard.html directly
├── .github/workflows/ci.yml
├── Dockerfile
├── requirements-dev.lock   # Exact locally validated Python package versions
└── data/                   # Generated and gitignored
```

## Optional Airflow orchestration

[`customer360_dag.py`](airflow/dags/customer360_dag.py) defines two retryable tasks: transactional ingestion/modeling, then export. It is manually triggered with `batch_id` and `as_of` parameters. `max_active_runs=1` prevents overlapping runs of this DAG.

In an existing **Airflow 3** environment:

1. Install this checkout in the worker's Python environment with `pip install -e /path/to/customer-360`.
2. Set `C360_DATA_DIR` to an absolute shared local data directory and land a complete batch there.
3. Copy the DAG file to the environment's configured DAGs folder.
4. Trigger `customer360_daily` with `{"batch_id":"2026-12-02","as_of":"2026-12-02"}`.

For the demo, generate fixtures in that directory first with `c360 --data-dir /absolute/path seed`. Both tasks must access the same filesystem, and no other job should write the database concurrently. This is not a distributed DuckDB deployment. The full Airflow scheduler/worker runtime was not started during local validation; the DAG is an optional integration example, not part of the required quick start.

## Optional Docker run

```bash
docker build -t customer360-lab .
docker run --name customer360-demo customer360-lab
docker cp customer360-demo:/app/data/public ./docker-demo-public
docker rm customer360-demo
```

Open `docker-demo-public/dashboard.html`. The image runs as a non-root user and executes the offline demo. No ports or external services are needed. Docker packaging is included; local validation used the Python environment rather than a built container.

## Five-minute interview demo

1. **Problem:** Explain why account operations needs a joined billing/support view.
2. **Architecture:** Identify source contracts, Bronze/Silver/Gold, and the customer grain.
3. **Correctness:** Show `C001` changing from $150 overdue/two tickets to $50/one ticket.
4. **Reliability:** Replay the batch, show stable totals, then explain one rollback test.
5. **Governance:** Show quarantine reason counts and the generated column mapping; explain the filesystem access boundary.
6. **Tradeoffs:** Explain why a local batch prototype fits this scale and what cloud deployment/CDC would require.

Use the [interview guide](docs/interview-guide.md) to practice explaining each decision in your own words. A suitable résumé bullet, after you can run and explain the project:

> Built a Python/SQL Customer 360 pipeline integrating a paginated CRM API, billing CSVs and support JSON; implemented idempotent incremental updates, transactional recovery, quarantine workflows and governed analytics, verified with automated integration and dbt data tests.

Do not claim live client experience, production scale, regulatory compliance, deployed cloud infrastructure, or measured financial savings from this synthetic project.

## Troubleshooting

- **`c360: command not found`:** Activate the virtual environment and rerun `python -m pip install --no-deps -e .`.
- **Database lock:** Stop another pipeline, dbt command, or database viewer writing the same file. Dashboard serving does not open the database.
- **Fixtures already differ:** Preserve your edits and use `c360 --data-dir ./data/fresh-demo demo` for a clean run.
- **Immutable batch changed:** Deliver corrections under a new batch directory/ID. Never silently replace an already accepted source batch.
- **Business date cannot move backward:** Replay with the latest successful `as_of`, or use a separate directory to reconstruct a scenario from the start.
- **Missing required columns:** Fix the source contract/mapping and supply a new batch. The last successful Gold output remains available.
- **dbt cannot find the database:** Set `C360_DB` to the absolute warehouse path and run `c360 demo` first.
- **Export failed after ingestion:** Run `c360 publish`; the committed warehouse does not need to be reprocessed.
- **Port already in use:** Use `c360 serve --port 8081` or `c360 mock-api --port 8766`.

## References

- [DuckDB Python client](https://duckdb.org/docs/stable/clients/python/overview)
- [dbt DuckDB configuration](https://docs.getdbt.com/docs/local/connect-data-platform/duckdb-setup)
- [dbt data tests](https://docs.getdbt.com/docs/build/data-tests)
- [Airflow repeatable-task best practices](https://airflow.apache.org/docs/apache-airflow/stable/best-practices.html)
- [Airflow 3 public SDK](https://airflow.apache.org/docs/apache-airflow/stable/public-airflow-interface.html)
