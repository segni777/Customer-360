# Validation record

Validated on December 21, 2026, using the local project checkout and synthetic fixtures.

## Environment

| Component | Version |
|---|---|
| Python | 3.13.7 |
| DuckDB | 1.5.6 |
| Jinja2 | 3.1.6 |
| pytest | 9.2.0 |
| dbt Core | 1.12.8 |
| dbt-duckdb | 1.12.0 |

Exact Python package versions are recorded in `requirements-dev.lock`. That lock records the tested environment; it does not claim every operating system/Python combination was validated.

## Executed checks

| Check | Result |
|---|---|
| Editable package installation and `c360` entry point | Passed |
| `python -m pytest -q` | 21 passed |
| `c360 demo` using a real local paginated HTTP API | Passed |
| Full two-batch demo replay after dbt build | Customer metrics, entity counts, receipt counts and quarantine unchanged; fresh audit entry recorded |
| `dbt build` | 3 models built; 20 data tests passed; zero warnings/errors |
| `dbt docs generate` | Catalog and documentation generated |
| `c360 publish` | HTML, CSV, JSON and dictionary generated |
| `python -m pip check` | No broken requirements |
| Python source and optional Airflow DAG syntax compilation | Passed |
| Dashboard desktop and 390px mobile inspection | Passed; screenshots saved |
| Attention filter | 13 urgent accounts |
| Search | C001 shows $50 overdue and one unresolved ticket |
| Segment filter | 9 growth accounts |
| Ascending sort | First row C003 with $0 overdue |
| CSV download | One filtered C001 row, exact $50.00 monetary strings |
| Empty search state | Visible message; zero matching accounts |
| Mobile page overflow | Document width equals viewport width, 390px; table scrolls within its container |
| Browser error log during inspection | No errors observed |

The optional standalone Playwright smoke script could not launch Chromium inside the execution sandbox because macOS blocked its process registration. The interactive checks above were instead performed successfully in the built-in browser. The script remains available for a normal local development environment:

```bash
python -m pip install playwright
python -m playwright install chromium
python scripts/check_dashboard.py
```

## Demonstrated data outcomes

- 24 customers, 48 current invoices and 36 current support tickets.
- 118 unique batch/source/row receipts: 113 accepted and five quarantined.
- $11,870.00 overdue across all customers, reconciled to accepted invoices.
- 13 urgent accounts and 23 unresolved tickets.
- C001 starts at $150 overdue/two unresolved tickets; a later payment and ticket closure change it to $50/one ticket.
- Raw synthetic personal fields are absent from approved public outputs.

The pytest cases assert data behavior, not simply whether a process exits. They include a deliberate post-ingestion exception to verify transaction rollback, immutable-batch rejection, late/stale events, version conflicts, unknown and ambiguous identities, quarantine replay, precision validation, privacy exports, pagination failures and empty inputs.

## Not exercised

- The optional Airflow DAG was syntax-checked, but an Airflow scheduler/worker environment was not installed or run.
- The Dockerfile and GitHub Actions workflow were provided but not executed in Docker or GitHub.
- No cloud resources, production data, machine learning model or transaction-log CDC connector were deployed.
- No high-volume throughput/load benchmark or multi-user authorization assessment was performed.

These are explicit scope limits, not claims of completed validation.
