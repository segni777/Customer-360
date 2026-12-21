"""Transactional Bronze -> Silver -> Gold pipeline, using shared dbt SQL models."""
from collections import Counter
import csv
from datetime import date, datetime, timezone
import hashlib
import io
import json
import os
from pathlib import Path
import re
from uuid import uuid4

import duckdb
from jinja2 import Environment, StrictUndefined
from .contracts import ContractError, RecordError, FIELDS, FILES, normalize

PROJECT = Path(__file__).resolve().parents[2]
MODELS = ['invoice_metrics', 'support_metrics', 'customer_360']
TABLES = {'crm': ('customers', 'customer_id'), 'billing': ('invoices', 'invoice_id'), 'support': ('tickets', 'ticket_id')}

DDL = """
create schema if not exists bronze;
create schema if not exists silver;
create schema if not exists gold;
create schema if not exists audit;
create table if not exists audit.batches (batch_id varchar primary key, manifest varchar not null);
create table if not exists audit.runs (
 run_id varchar primary key, batch_id varchar, as_of_date date, status varchar,
 started_at timestamptz, finished_at timestamptz, summary varchar, error_code varchar
);
create table if not exists bronze.records (
 batch_id varchar, source varchar, row_number integer, payload varchar,
 disposition varchar, reason varchar,
 primary key (batch_id, source, row_number)
);
create or replace view bronze.quarantine as
 select * from bronze.records where disposition = 'rejected';
create table if not exists audit.schema_changes (
 batch_id varchar, source varchar, extra_fields varchar, primary key (batch_id, source)
);
create table if not exists silver.customers (
 customer_id varchar primary key, crm_id varchar unique, billing_customer_id varchar unique,
 support_customer_id varchar unique, segment varchar, status varchar, updated_at timestamptz,
 source_batch varchar, source_row integer
);
create table if not exists silver.invoices (
 invoice_id varchar primary key, customer_id varchar, amount decimal(18,2), currency varchar,
 due_date date, status varchar, updated_at timestamptz, source_batch varchar, source_row integer
);
create table if not exists silver.tickets (
 ticket_id varchar primary key, customer_id varchar, category varchar, priority varchar, status varchar,
 opened_at timestamptz, updated_at timestamptz, source_batch varchar, source_row integer
);
"""

def private_dir(data_dir):
    path = Path(data_dir).resolve() / 'private'
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(path, 0o700)
    return path

def database_path(data_dir):
    return private_dir(data_dir) / 'warehouse.duckdb'

def connect(data_dir):
    path = database_path(data_dir)
    con = duckdb.connect(str(path))
    os.chmod(path, 0o600)
    con.execute("set timezone='UTC'")
    con.execute(DDL)
    return con

def validate_batch_id(batch_id):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,80}', batch_id):
        raise ContractError('invalid_batch_id')

def read_batch(data_dir, batch_id):
    validate_batch_id(batch_id)
    directory = private_dir(data_dir) / 'incoming' / batch_id
    sources, manifest, extras = {}, {}, {}
    for source, filename in FILES.items():
        path = directory / filename
        if not path.is_file():
            raise ContractError('missing_source_' + source)
        raw = path.read_bytes()
        manifest[source] = hashlib.sha256(raw).hexdigest()
        try:
            if source == 'billing':
                reader = csv.DictReader(io.StringIO(raw.decode('utf-8-sig')))
                fields = reader.fieldnames
                records = list(reader)
                if any(None in row for row in records):
                    raise ValueError('ragged_csv')
            else:
                envelope = json.loads(raw)
                fields, records = envelope['fields'], envelope['records']
            if not isinstance(fields, list) or not all(isinstance(f, str) for f in fields):
                raise ValueError('invalid_fields')
            if len(set(fields)) != len(fields) or not isinstance(records, list):
                raise ValueError('invalid_envelope')
            missing = set(FIELDS[source]) - set(fields)
            if missing:
                # Names come from our contract, never an arbitrary source value.
                raise ContractError('missing_required_columns_' + source + ':' + ','.join(sorted(missing)))
            extras[source] = sorted(set(fields) - set(FIELDS[source]))
            sources[source] = records
        except (UnicodeError, ValueError, KeyError, TypeError, AttributeError, csv.Error) as exc:
            if isinstance(exc, ContractError):
                raise
            raise ContractError('invalid_envelope_' + source) from None
    return sources, json.dumps(manifest, sort_keys=True), extras

def upsert(con, source, row, batch_id, row_number):
    table, pk = TABLES[source]
    if source != 'crm':
        source_id = row.pop('source_customer_id')
        column = 'billing_customer_id' if source == 'billing' else 'support_customer_id'
        match = con.execute(f'select customer_id from silver.customers where {column} = ?', [source_id]).fetchone()
        if not match:
            raise RecordError('unmatched_customer')
        row['customer_id'] = match[0]
    columns = list(row)
    old = con.execute(f"select {', '.join(columns)} from silver.{table} where {pk} = ?", [row[pk]]).fetchone()
    if old:
        old_row = dict(zip(columns, old))
        if row['updated_at'] < old_row['updated_at']:
            return 'stale'
        if row['updated_at'] == old_row['updated_at']:
            if row == old_row:
                return 'duplicate'
            raise RecordError('conflicting_same_version')
        if source == 'crm' and any(row[k] != old_row[k] for k in ['crm_id', 'billing_customer_id', 'support_customer_id']):
            raise RecordError('identity_mapping_change_requires_review')
    if source == 'crm':
        for column in ['crm_id', 'billing_customer_id', 'support_customer_id']:
            if con.execute(f'select 1 from silver.customers where {column} = ? and customer_id <> ?',
                           [row[column], row[pk]]).fetchone():
                raise RecordError('ambiguous_identity_mapping')
    values = list(row.values()) + [batch_id, row_number]
    all_columns = columns + ['source_batch', 'source_row']
    if old:
        assignments = ', '.join(f'{c} = ?' for c in all_columns)
        con.execute(f'update silver.{table} set {assignments} where {pk} = ?', values + [row[pk]])
        return 'updated'
    placeholders = ', '.join('?' for _ in all_columns)
    con.execute(f"insert into silver.{table} ({', '.join(all_columns)}) values ({placeholders})", values)
    return 'inserted'

def build_gold(con, as_of):
    env = Environment(undefined=StrictUndefined)
    for model in MODELS:
        sql = (PROJECT / 'dbt' / 'models' / f'{model}.sql').read_text()
        rendered = env.from_string(sql).render(
            source=lambda schema, table: f'{schema}.{table}',
            ref=lambda name: f'gold.{name}',
            var=lambda name: as_of.isoformat() if name == 'as_of' else None,
        )
        con.execute(f'create or replace table gold.{model} as {rendered}')
    assert_quality(con, as_of)

def assert_quality(con, as_of):
    for table in ['invoices', 'tickets']:
        unmatched = con.execute(f'''select count(*) from silver.{table} t
          left join silver.customers c using(customer_id) where c.customer_id is null''').fetchone()[0]
        if unmatched:
            raise ContractError('referential_integrity_failure')
    actual, expected = con.execute('''select
      (select coalesce(sum(overdue_balance),0) from gold.customer_360),
      (select coalesce(sum(amount),0) from silver.invoices where status='open' and due_date < ?)''', [as_of]).fetchone()
    if actual != expected:
        raise ContractError('overdue_reconciliation_failure')
    counts = con.execute('''select (select count(*) from silver.customers),
      (select count(*) from gold.customer_360), (select count(distinct customer_id) from gold.customer_360)''').fetchone()
    if len(set(counts)) != 1:
        raise ContractError('customer_grain_failure')

def run_batch(data_dir, batch_id, as_of):
    """Commit input ledger, current state, and all Gold models together, or roll back."""
    as_of = date.fromisoformat(str(as_of))
    validate_batch_id(batch_id)
    run_id = str(uuid4())
    started = datetime.now(timezone.utc)
    con = connect(data_dir)
    in_transaction = False
    try:
        sources, manifest, extras = read_batch(data_dir, batch_id)
        existing = con.execute('select manifest from audit.batches where batch_id = ?', [batch_id]).fetchone()
        if existing and existing[0] != manifest:
            raise ContractError('immutable_batch_changed_use_new_batch_id')
        latest = con.execute("select max(as_of_date) from audit.runs where status='success'").fetchone()[0]
        if latest and as_of < latest:
            raise ContractError('as_of_cannot_move_backwards_current_state_only')
        con.execute('begin transaction')
        in_transaction = True
        con.execute('insert into audit.batches values (?, ?) on conflict do nothing', [batch_id, manifest])
        summary = {}
        for source, records in sources.items():
            counters = Counter(received=len(records), accepted=0, rejected=0,
                               inserted=0, updated=0, duplicate=0, stale=0)
            con.execute('insert into audit.schema_changes values (?, ?, ?) on conflict do nothing',
                        [batch_id, source, json.dumps(extras[source])])
            for number, raw in enumerate(records, 1):
                con.execute('insert into bronze.records values (?, ?, ?, ?, ?, ?) on conflict do nothing',
                            [batch_id, source, number, json.dumps(raw, sort_keys=True), 'pending', None])
                try:
                    normalized = normalize(source, raw)
                    if normalized['updated_at'].date() > as_of:
                        raise RecordError('event_after_as_of')
                    outcome = upsert(con, source, normalized, batch_id, number)
                    disposition, reason = 'accepted', outcome
                    counters['accepted'] += 1
                    counters[outcome] += 1
                except RecordError as exc:
                    disposition, reason = 'rejected', str(exc)
                    counters['rejected'] += 1
                con.execute('update bronze.records set disposition=?, reason=? where batch_id=? and source=? and row_number=?',
                            [disposition, reason, batch_id, source, number])
            if counters['received'] != counters['accepted'] + counters['rejected']:
                raise ContractError('input_reconciliation_failure')
            summary[source] = dict(counters)
        build_gold(con, as_of)
        con.execute('insert into audit.runs values (?, ?, ?, ?, ?, ?, ?, ?)',
                    [run_id, batch_id, as_of, 'success', started, datetime.now(timezone.utc), json.dumps(summary), None])
        con.execute('commit')
        in_transaction = False
        return {'run_id': run_id, 'batch_id': batch_id, 'as_of': str(as_of), 'status': 'success', 'sources': summary}
    except Exception as exc:
        if in_transaction:
            con.execute('rollback')
        code = str(exc) if isinstance(exc, ContractError) else 'unexpected_pipeline_error'
        con.execute('insert into audit.runs values (?, ?, ?, ?, ?, ?, ?, ?)',
                    [run_id, batch_id, as_of, 'failed', started, datetime.now(timezone.utc), '{}', code])
        raise
    finally:
        con.close()
