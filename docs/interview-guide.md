# Explain the project, not just the tools

## A 60-second introduction

“I built a Customer 360 pipeline for a simulated subscription business. Account managers needed to identify customers with overdue invoices and unresolved support cases, but CRM, billing and support used different identifiers. I ingested a paginated API, CSV batches and JSON records, validated and mapped them into a common customer model, then produced a governed analytics view. I focused on reliability: safe reruns, version-aware updates, quarantine, and transaction rollback. The dashboard explains both account priority and input quality. It uses synthetic data and runs locally; I can show the tests and discuss the production changes it would need.”

Do not memorize code you cannot explain. Trace one invoice through the system before presenting it.

## Learn the code in this order

1. `seed.py`: understand each source and the deliberately broken records.
2. `contracts.py`: explain one type check, one required field and one enum.
3. `pipeline.py` → `upsert`: explain insert, newer update, older event, duplicate and conflict.
4. `dbt/models/invoice_metrics.sql`: explain customer grain and overdue calculation.
5. `dbt/models/customer_360.sql`: explain why both joins are one-to-one.
6. `pipeline.py` → `run_batch`: identify the transaction start, commit and rollback.
7. `tests/test_pipeline.py`: run one failure scenario and explain what the assertions prove.
8. `report.py`: find exactly which fields may be exported.

## Questions to practice

**Why this project?**

It connects an operational decision to data integration and correctness. The business can use the result to prioritize account follow-up. The project does not claim that follow-up improves collections without a real evaluation.

**ETL or ELT?**

It has both: Python validates and transforms source records into curated entities; SQL then transforms warehouse tables into analytical marts. Explain the actual data flow rather than force a single label.

**What does idempotency mean here?**

Reprocessing the same immutable inputs at the same business date does not create duplicate current-state entities or change the business totals. Execution audit entries still increase. Gold is rebuilt deterministically; older events do not overwrite newer versions.

**Is this exactly-once delivery?**

No. Delivery may repeat. Stable receipt keys, version comparison and atomic commits make the processing repeatable. Acknowledgment, database commit and external systems do not share a distributed transaction.

**Why not join invoices directly to tickets?**

That creates a many-to-many multiplication for customers with multiple rows on each side. For two invoices and two tickets, each invoice appears twice. Aggregate each input to customer grain first.

**Why Decimal instead of float?**

Invoice amounts need exact cents. Python `Decimal` validates values and DuckDB `DECIMAL(18,2)` stores/aggregates them. JSON stores monetary values as strings to preserve precision; the browser converts for display only.

**How are identities matched?**

The CRM supplies an explicit crosswalk between canonical, billing and support IDs. Unmatched and ambiguous mappings are quarantined. This solves a controlled exact-matching scenario; fuzzy entity resolution would need additional evidence and review.

**What happens when data arrives late?**

A newer version updates the entity even if delivered later; an older source version is counted as stale and ignored for current state. A business-effective correction with an old timestamp is not modeled: the source must issue a newer version or the contract must evolve.

**What if two changes have the same timestamp?**

Identical normalized values are duplicates. Different values are quarantined as conflicting versions. A real source with timestamp collisions may need a monotonically increasing change sequence or log offset.

**How do you handle schema evolution?**

An added optional column is observed but not automatically exposed. A missing required column blocks the batch. A bad individual value is quarantined. Renames and changed meanings need an explicit mapping; blindly accepting them would hide a data-quality problem.

**What if the process fails halfway through?**

Bronze receipts, Silver changes and Gold refresh are in one DuckDB transaction. The transaction rolls back and the last committed state remains intact. Export is separate and retryable. A test deliberately raises an exception after ingestion and verifies rollback.

**What does the privacy implementation actually guarantee?**

It separates restricted raw artifacts from approved exports and excludes selected contact/free-text fields. It uses synthetic data, filesystem permissions, field allowlists and loopback serving. It is not a multi-user access-control system or regulatory certification. A production warehouse needs enforceable identities and permissions.

**How is lineage captured?**

Each Silver row points to its source batch and row. dbt tracks model dependencies, and the generated dictionary combines actual Gold types with reviewed column-source definitions. Automatic SQL column-level lineage is not implemented.

**Is the dashboard an AI system?**

No. It applies transparent priority rules. A future classifier could categorize support requests, but it would need labeled data, a baseline, an evaluation split, suitable metrics and error review. Reliable data engineering would support that model.

**How would this change in the cloud?**

Put immutable raw batches in restricted object storage; use service identities and a secret manager; load a managed analytical store; orchestrate jobs; add alerts, retention policies and budgets. Separate raw access from analyst access. Evaluate batch latency before introducing streaming or log CDC.

**What would you improve at ten million records?**

Measure first. Replace per-row operations and in-memory source parsing with bulk staging and set-based merges. Partition raw storage, design incremental aggregates, tune query plans and deploy a warehouse suitable for concurrent workloads. Local fixture results are not performance evidence at that scale.

## A concrete client discussion

“The current dashboard publishes accepted records even when some input is quarantined. If this is an operational follow-up queue, that may be useful with a visible warning. If it drives financial reporting, we should agree on completeness thresholds and possibly block publication. Which decision will the output support, and what is the cost of a missing or incorrect balance?”

This shows that quality rules come from business requirements, not just tool defaults.

## Practice tasks

- Add a customer with no invoices or tickets. Explain why the left joins retain it with zero counts.
- Add a void invoice and show why it contributes to invoice count but not outstanding balance.
- Change a required field name and show that the old published output survives the failed batch.
- Add a valid mapping for an unmatched customer and replay the original receipt.
- Write a SQL query ranking urgent accounts by overdue balance using `row_number()`.
- Explain how you would support partial payments and why the current invoice model is insufficient.
- Explain how SCD Type 2 history would differ from the current SCD Type 1 tables.

## Claims you can support

You can demonstrate the actual pipeline, tests, schema contracts, lineage mapping and dashboard. You can describe this as a personal engineering project. You cannot infer business savings, client adoption, production reliability, regulatory compliance or cloud deployment from synthetic fixtures.
