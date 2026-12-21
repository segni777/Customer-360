.PHONY: install demo test dbt-check docs serve verify
install:
	python -m pip install -r requirements-dev.lock
	python -m pip install --no-deps -e .
demo:
	c360 demo
test:
	python -m pytest -q
dbt-check:
	C360_DB="$(CURDIR)/data/private/warehouse.duckdb" DBT_SEND_ANONYMOUS_USAGE_STATS=false dbt build --project-dir dbt --profiles-dir dbt --vars '{as_of: "2026-12-02"}'
docs:
	C360_DB="$(CURDIR)/data/private/warehouse.duckdb" DBT_SEND_ANONYMOUS_USAGE_STATS=false dbt docs generate --project-dir dbt --profiles-dir dbt --vars '{as_of: "2026-12-02"}'
serve:
	c360 serve
verify: test demo dbt-check
	c360 publish
