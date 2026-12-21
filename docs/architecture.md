# Architecture and engineering decisions

## Business requirement

Account operations needs a daily list of active accounts that have overdue invoices and unresolved support cases. Customer, billing, and support identifiers differ. The output must explain why an account needs attention and expose data-quality gaps.

```mermaid
flowchart LR
    API[Paginated synthetic CRM API] --> SNAP[Immutable JSON snapshot]
    CSV[Billing CSV batch] --> B[Bronze receipt ledger]
    JSON[Support JSON batch] --> B
    SNAP --> B
    B --> V[Explicit contracts]
    V --> Q[Restricted quarantine]
    V --> C[Silver customers + crosswalk]
    V --> I[Silver invoices]
    V --> T[Silver tickets]
    C --> I
    C --> T
    I --> IM[Invoice aggregation]
    T --> SM[Support aggregation]
    C --> G[Gold customer_360]
    IM --> G
    SM --> G
    G --> CHECK[Grain + monetary reconciliation]
    CHECK --> COMMIT[Atomic database commit]
    COMMIT --> EXPORT[Allowlisted HTML / CSV / JSON]
```

## Storage and grains

| Relation | Grain / key | Purpose |
|---|---|---|
| `audit.batches` | batch ID | File digests enforce immutable batch inputs. |
| `audit.runs` | UUID per execution | Success/failure, explicit business date, counters and timestamps. |
| `audit.schema_changes` | batch + source | Extra declared fields observed. |
| `bronze.records` | batch + source + row ordinal | Original receipt and latest processing disposition. |
| `bronze.quarantine` | view of rejected receipts | Reason codes and restricted raw payload for remediation. |
| `silver.customers` | canonical customer ID | Current valid customer state and source ID crosswalk. |
| `silver.invoices` | invoice ID | Current valid invoice state; exact `DECIMAL(18,2)` amounts. |
| `silver.tickets` | ticket ID | Current valid ticket state; no free-text body. |
| `gold.invoice_metrics` | customer ID | Billing aggregation before any ticket join. |
| `gold.support_metrics` | customer ID | Support aggregation before any invoice join. |
| `gold.customer_360` | customer ID | One-to-one joins and transparent attention rules. |

Every Silver record retains `source_batch` and `source_row`, which locate its receipt in Bronze. Source timestamps are timezone-aware and normalized to UTC. Source receipts are not globally deduplicated: two batches may legitimately contain the same event. Current-state Silver and Gold are deduplicated by entity ID plus version comparison.

## Why Python + DuckDB + SQL

Python handles API pagination, parsing, contracts and orchestration. DuckDB provides a local analytical database and a single transaction for all three layers. SQL makes aggregations and joins inspectable. The volume is deliberately small so failure scenarios are easy to explain.

The three SQL files in `dbt/models/` are the single source of truth. The CLI renders their `source`, `ref`, and `var` expressions and executes them in order inside its database transaction. dbt can independently rebuild and test those same models and generate model-level lineage. This is a deliberate small-project bridge, not a general dbt execution engine: arbitrary dbt macros/configs are not supported by the Python renderer.

The Python path is the transactional publication path. `dbt build` is a separate developer validation path; it is **not** one all-model database transaction. Do not run it concurrently with ingestion. Use the same `as_of` value as the most recent pipeline run; dbt does not update the pipeline audit record. Run `c360 publish` after a successful dbt build if you want refreshed exports.

## Incrementality and idempotency

Source batches contain changed rows. The demo generates a full initial snapshot followed by a small delta. This is **batch incremental ingestion**, not transaction-log CDC.

For each entity key:

1. No current row: insert a validated record.
2. Newer `updated_at`: update the current row.
3. Older `updated_at`: accept the receipt as stale; do not change current state.
4. Same timestamp and same normalized values: accept as duplicate.
5. Same timestamp and different normalized values: quarantine the conflict.

Accepted includes duplicates and stale receipts; accepted does not mean inserted. Repeated execution adds a run audit entry but not another Bronze receipt or duplicate Silver/Gold entity. Existing successful batches cannot change their file bytes. Corrections must arrive under a new batch ID.

The row ordinal is stable only within an immutable source file. Batch content digests are an integrity check; they are not used to anonymize personal information.

## Identity resolution

The synthetic CRM supplies explicit `billing_customer_id` and `support_customer_id` mappings to `account_key`. There is no fuzzy matching and no email-based matching. Crosswalk IDs are unique; a conflicting mapping is quarantined. Changing an established mapping requires review and a future migration/rekey workflow, rather than silently moving historical invoices.

The first accepted mapping is retained. A later conflicting candidate is quarantined; the system does not claim to have determined which external identity is correct. Unknown downstream customer references are quarantined, not dropped or guessed. After a new valid mapping is ingested, replay the original batch at the current business date to resolve its previously unmatched receipts.

## Schema drift and quality policy

Sources declare their columns: a CSV header, or a JSON envelope `fields` array. Missing required declared columns or malformed envelopes block the entire batch. An extra declared column is recorded and ignored by the curated allowlist. Missing/invalid values in an individual row are quarantined while valid rows proceed.

Renames are not inferred. If `account_key` disappears in favor of `account_id`, the batch fails until an explicit mapping is implemented and reviewed. A missing required field is not automatically assumed to be optional.

The demo permits partial publication when individual records fail validation and prominently displays quarantine counts. A real billing workflow may need stricter thresholds or a completeness gate. Published totals reconcile to accepted Silver records, not to unknown values in rejected records. A structurally invalid source fails before any receipt is inserted; its original landing file remains available, and a failed run audit entry is recorded.

## Atomicity and recovery

Input ledger, accepted current state, Gold models, batch manifest, and successful run audit commit together. Any unexpected error rolls all of them back. A failed run audit entry is recorded afterward. A process killed before this logging step can roll back without a failure audit; production monitoring would detect missing/completed run heartbeats.

Public export is a separate retryable step. Each file is replaced atomically, but the multi-file bundle is not an atomic release. The standalone dashboard embeds its own complete data snapshot. If export fails after the database commits, rerun `c360 publish`; no data reingestion is needed. Production multi-file publishing should use versioned release directories plus a pointer swap.

## Dates and deletions

`--as-of` is an explicit business date. Due today is not overdue. Future-dated source versions are quarantined. The warehouse stores current state (SCD Type 1); it does not reconstruct historical snapshots. Moving `as_of` backward after a successful run is rejected. A fresh isolated data directory can be used to demonstrate an earlier scenario.

Updates include soft state transitions: active → inactive customer, open → paid/void invoice, open → closed ticket. Physical deletions and transaction-log tombstones are not implemented. A future CDC extension must specify these semantics explicitly.

## Privacy boundary

Use only synthetic data in this lab. Bronze and the database live under `data/private/` with owner-only directory permissions on POSIX; the database file is owner-readable/writable. Silver omits CRM name/email/phone and support body. Gold and public exports use explicit field allowlists. Public outputs expose synthetic account IDs and business metrics, so they are pseudonymous business data, not a claim of anonymity.

The local DuckDB file has no per-user/table authorization layer. Anyone with filesystem access to it can inspect Bronze. The serving command exposes only `data/public/`, on loopback. It is not an authenticated production service. Do not serve the repository root, add symlinks to private files, or publish the database. On Windows, configure filesystem ACLs explicitly; POSIX modes are not a portable security mechanism.

For a real deployment, use separate restricted raw storage and curated analyst storage, service identities, secret management, encryption provided by established cloud services, access logging, retention/deletion policies, and reviewed PII detection for unstructured fields. This project makes no healthcare or financial regulatory compliance claim.

## Scale and extensions

- Single writer, single host, local filesystem; do not run parallel CLI/dbt writers against the same file.
- Landing files and source records are read into memory. Bulk Arrow loads/staging SQL would replace per-row Python operations at larger scale.
- Gold aggregates are fully rebuilt; only Silver state updates are incremental.
- The mock API is deterministic and read-only; real source pagination needs snapshot-consistency guarantees and authentication.
- Optional Airflow orchestration assumes prelanded batches and shared local storage. It is manually triggered and intentionally not scheduled against nonexistent daily fixtures.
- Future cloud deployment: object storage for raw batches, a managed warehouse, workload identities, an orchestrator, budgets, and alerts. No cloud resources are created by this repository.
- Future AI extension: ticket classification with a labeled evaluation set and held-out metrics. The current attention queue is deterministic, not machine learning.
