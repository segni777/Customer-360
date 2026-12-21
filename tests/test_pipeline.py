import csv
from datetime import date
from decimal import Decimal
import json
from pathlib import Path
import shutil

import duckdb
import pytest

from customer360 import pipeline
from customer360.contracts import ContractError
from customer360.pipeline import database_path, run_batch
from customer360.report import PUBLIC_COLUMNS, publish
from customer360.seed import seed

@pytest.fixture
def data(tmp_path):
    seed(tmp_path)
    return tmp_path

def query(data, sql):
    with duckdb.connect(str(database_path(data)), read_only=True) as con:
        return con.execute(sql).fetchall()

def run_first(data):
    return run_batch(data, '2026-12-01', '2026-12-02')

def clone(data, source='2026-12-01', target='correction'):
    path = data / 'private' / 'incoming'
    shutil.copytree(path / source, path / target)
    return path / target

def edit_json(path, source, edit):
    file = path / f'{source}.json'
    envelope = json.loads(file.read_text())
    edit(envelope)
    file.write_text(json.dumps(envelope))

def edit_csv(path, edit):
    file = path / 'billing.csv'
    with file.open(newline='') as handle:
        reader = csv.DictReader(handle)
        fields, records = reader.fieldnames, list(reader)
    edit(records)
    with file.open('w', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(records)

def test_join_grain_and_reconciliation(data):
    result = run_first(data)
    assert query(data, "select overdue_balance, unresolved_tickets from gold.customer_360 where customer_id='C001'") == [(Decimal('150.00'), 2)]
    assert query(data, 'select count(*) from gold.customer_360') == [(24,)]
    for stats in result['sources'].values():
        assert stats['received'] == stats['accepted'] + stats['rejected']
    assert query(data, 'select count(*) from bronze.quarantine') == [(4,)]

def test_rerun_is_idempotent_but_run_audit_grows(data):
    run_first(data)
    before = query(data, 'select * from gold.customer_360 order by customer_id')
    bronze = query(data, 'select count(*) from bronze.records')
    result = run_first(data)
    assert query(data, 'select * from gold.customer_360 order by customer_id') == before
    assert query(data, 'select count(*) from bronze.records') == bronze
    assert query(data, 'select count(*) from audit.runs') == [(2,)]
    assert all(s['inserted'] == s['updated'] == 0 for s in result['sources'].values())

def test_incremental_stale_conflict_and_additive_schema(data):
    run_first(data)
    result = run_batch(data, '2026-12-02', '2026-12-02')
    assert query(data, "select overdue_balance, unresolved_tickets, segment from gold.customer_360 where customer_id='C001'") == [(Decimal('50.00'), 1, 'growth')]
    assert result['sources']['billing']['stale'] == 1
    assert result['sources']['billing']['rejected'] == 1
    assert query(data, "select count(*) from bronze.quarantine where reason='conflicting_same_version'") == [(1,)]
    assert 'loyalty_tier' in query(data, "select extra_fields from audit.schema_changes where batch_id='2026-12-02' and source='crm'")[0][0]

def test_immutable_batch(data):
    run_first(data)
    path = data / 'private' / 'incoming' / '2026-12-01' / 'billing.csv'
    path.write_text(path.read_text() + '\n')
    with pytest.raises(ContractError, match='immutable_batch_changed'):
        run_first(data)

def test_missing_column_preserves_published_gold(data):
    run_first(data)
    before = query(data, 'select * from gold.customer_360 order by customer_id')
    path = clone(data)
    edit_json(path, 'crm', lambda e: e['fields'].remove('account_key'))
    with pytest.raises(ContractError, match='missing_required_columns'):
        run_batch(data, 'correction', '2026-12-02')
    assert query(data, 'select * from gold.customer_360 order by customer_id') == before
    assert query(data, "select count(*) from bronze.records where batch_id='correction'") == [(0,)]
    assert query(data, "select count(*) from audit.runs where status='failed'") == [(1,)]

def test_downstream_failure_rolls_back_all_layers(data, monkeypatch):
    run_first(data)
    before = query(data, 'select * from silver.invoices order by invoice_id')
    def fail(*_args):
        raise RuntimeError('simulated crash after ingestion')
    monkeypatch.setattr(pipeline, 'build_gold', fail)
    with pytest.raises(RuntimeError):
        run_batch(data, '2026-12-02', '2026-12-02')
    assert query(data, 'select * from silver.invoices order by invoice_id') == before
    assert query(data, "select count(*) from audit.batches where batch_id='2026-12-02'") == [(0,)]
    assert query(data, "select count(*) from bronze.records where batch_id='2026-12-02'") == [(0,)]

def test_replay_resolves_previously_unmatched_customer(data):
    run_first(data)
    path = clone(data)
    def fix(e):
        e['records'] = [dict(e['records'][-1], segment='growth', updated_at='2026-12-02T09:00:00Z')]
    edit_json(path, 'crm', fix)
    run_batch(data, 'correction', '2026-12-02')
    assert query(data, "select count(*) from silver.invoices where invoice_id='BAD-CUSTOMER'") == [(1,)]
    run_first(data)
    assert query(data, "select count(*) from bronze.quarantine where reason='unmatched_customer'") == [(0,)]

@pytest.mark.parametrize('amount', ['NaN', 'Infinity', '-2', '1.001', '99999999999999999'])
def test_invalid_money_is_quarantined(data, amount):
    path = clone(data)
    edit_csv(path, lambda records: records.__setitem__(0, dict(records[0], invoice_id='MONEY-TEST', amount=amount)))
    run_batch(data, 'correction', '2026-12-02')
    assert query(data, "select count(*) from silver.invoices where invoice_id='MONEY-TEST'") == [(0,)]
    assert query(data, "select reason from bronze.records where batch_id='correction' and source='billing' and row_number=1") == [('invalid_amount',)]

def test_ambiguous_mapping_is_quarantined(data):
    path = clone(data)
    edit_json(path, 'crm', lambda e: e['records'].append(dict(e['records'][0], account_key='OTHER', crm_id='OTHER')))
    run_batch(data, 'correction', '2026-12-02')
    assert query(data, "select count(*) from silver.customers where customer_id='OTHER'") == [(0,)]
    assert query(data, "select count(*) from bronze.quarantine where reason='ambiguous_identity_mapping'") == [(1,)]

def test_privacy_allowlist_and_dictionary(data):
    run_first(data)
    public = publish(data)
    payload = json.loads((public / 'customer_360.json').read_text())
    assert set(payload['customers'][0]) == set(PUBLIC_COLUMNS)
    for file in public.iterdir():
        text = file.read_text()
        assert '@example.invalid' not in text
        assert 'Synthetic Contact' not in text
        assert '+1-202-555' not in text
        assert 'Never export this field' not in text
    for column in PUBLIC_COLUMNS:
        assert f'| {column} |' in (public / 'data_dictionary.md').read_text()

def test_due_today_not_overdue_and_closed_ticket_excluded(data):
    path = clone(data)
    edit_csv(path, lambda r: r.__setitem__(0, dict(r[0], due_date='2026-12-02')))
    edit_json(path, 'support', lambda e: e['records'].__setitem__(0, dict(e['records'][0], status='closed')))
    run_batch(data, 'correction', '2026-12-02')
    assert query(data, "select overdue_balance, unresolved_tickets from gold.customer_360 where customer_id='C001'") == [(Decimal('50.00'), 1)]

def test_no_time_travel_claim(data):
    run_first(data)
    with pytest.raises(ContractError, match='as_of_cannot_move_backwards'):
        run_batch(data, '2026-12-01', '2026-12-01')

def test_future_event_and_missing_row_value(data):
    path = clone(data)
    edit_json(path, 'crm', lambda e: e['records'].__setitem__(0, dict(e['records'][0], updated_at='2030-01-01T00:00:00Z')))
    run_batch(data, 'correction', '2026-12-02')
    reasons = {r[0] for r in query(data, 'select reason from bronze.quarantine')}
    assert 'event_after_as_of' in reasons
    assert 'missing_or_invalid_segment' in reasons

def test_empty_valid_sources(data):
    path = clone(data)
    for source in ['crm','support']:
        edit_json(path, source, lambda e: e.update(records=[]))
    edit_csv(path, lambda r: r.clear())
    result = run_batch(data, 'correction', '2026-12-02')
    assert query(data, 'select count(*) from gold.customer_360') == [(0,)]
    assert all(s['received'] == 0 for s in result['sources'].values())
    publish(data)
