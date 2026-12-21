"""Export only explicitly allowed analytics, never raw rows or ticket text."""
from datetime import date, datetime
from decimal import Decimal
import csv
import json
import os
from pathlib import Path

import duckdb
from jinja2 import Environment, FileSystemLoader, select_autoescape
from .pipeline import PROJECT, database_path

PUBLIC_COLUMNS = ['customer_id', 'segment', 'account_status', 'invoice_count', 'outstanding_balance',
                  'overdue_balance', 'overdue_invoices', 'unresolved_tickets', 'high_priority_tickets',
                  'attention_level', 'oldest_unresolved_at', 'crm_updated_at', 'billing_updated_at',
                  'support_updated_at', 'as_of_date']

LINEAGE = {
 'customer_id': ('CRM.account_key', 'Canonical synthetic account identifier; exact crosswalk joins.'),
 'segment': ('CRM.segment', 'Trim and lowercase; enterprise/growth/small_business only.'),
 'account_status': ('CRM.status', 'Trim and lowercase; active/inactive only.'),
 'invoice_count': ('Billing.invoice_id + Billing.billing_customer_id', 'Count latest valid invoice records per customer, including paid/void.'),
 'outstanding_balance': ('Billing.amount + Billing.status', 'Sum amount for open invoices. USD; decimal arithmetic.'),
 'overdue_balance': ('Billing.amount + Billing.status + Billing.due_date + as_of', 'Sum open invoice amounts with due_date < as_of. USD.'),
 'overdue_invoices': ('Billing.status + Billing.due_date + as_of', 'Count open invoices due strictly before as_of.'),
 'unresolved_tickets': ('Support.status', 'Count open/pending tickets per customer.'),
 'high_priority_tickets': ('Support.status + Support.priority', 'Count unresolved tickets whose priority is high.'),
 'attention_level': ('CRM.status + overdue_balance + unresolved_tickets + high_priority_tickets', 'Inactive overrides; overdue plus unresolved = urgent; overdue or high priority = review; otherwise routine.'),
 'oldest_unresolved_at': ('Support.opened_at + Support.status', 'Earliest opened_at among open/pending tickets; null if none.'),
 'crm_updated_at': ('CRM.updated_at', 'Latest accepted CRM source version in UTC.'),
 'billing_updated_at': ('Billing.updated_at', 'Maximum accepted source update time for customer invoices.'),
 'support_updated_at': ('Support.updated_at', 'Maximum accepted source update time for customer tickets.'),
 'as_of_date': ('Pipeline --as-of', 'Explicit business date; independent of wall-clock run time.'),
}

def json_value(value):
    if isinstance(value, Decimal):
        return str(value)  # Exact cents on disk; dashboard converts only for display.
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    raise TypeError(type(value).__name__)

def rows(con, query):
    cur = con.execute(query)
    cols = [c[0] for c in cur.description]
    return [dict(zip(cols, row)) for row in cur.fetchall()]

def atomic_write(path, text):
    temp = path.with_name(path.name + '.tmp')
    temp.write_text(text)
    temp.replace(path)

def publish(data_dir):
    public = Path(data_dir).resolve() / 'public'
    public.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(database_path(data_dir)), read_only=True) as con:
        customers = rows(con, 'select ' + ','.join(PUBLIC_COLUMNS) + ' from gold.customer_360 order by overdue_balance desc, customer_id')
        latest = rows(con, "select batch_id, as_of_date, finished_at, summary from audit.runs where status='success' order by finished_at desc limit 1")
        if not latest:
            raise ValueError('No successful run to publish')
        quality = rows(con, "select source, reason, count(*) as records from bronze.quarantine group by source, reason order by source, reason")
        ledger = rows(con, "select source, disposition, count(*) as records from bronze.records group by source, disposition order by source, disposition")
        dictionary = rows(con, "select column_name, data_type from information_schema.columns where table_schema='gold' and table_name='customer_360' order by ordinal_position")
        counts = {table: con.execute(f'select count(*) from silver.{table}').fetchone()[0] for table in ['customers','invoices','tickets']}
    meta = latest[0]
    meta['summary'] = json.loads(meta['summary'])
    payload = {'meta': meta, 'customers': customers, 'quarantine': quality, 'ledger': ledger, 'silver_counts': counts}
    serialized = json.dumps(payload, default=json_value, indent=2)
    atomic_write(public / 'customer_360.json', serialized + '\n')
    # JSON normalizes dates and Decimal for Jinja's safe tojson filter.
    env = Environment(loader=FileSystemLoader(str(PROJECT / 'templates')), autoescape=select_autoescape(['html']))
    html = env.get_template('dashboard.html').render(data=json.loads(serialized))
    atomic_write(public / 'dashboard.html', html)
    import io
    buffer = io.StringIO(newline='')
    writer = csv.DictWriter(buffer, fieldnames=PUBLIC_COLUMNS, lineterminator='\n')
    writer.writeheader()
    writer.writerows(customers)
    atomic_write(public / 'customer_360.csv', buffer.getvalue())
    lines = ['# Customer 360 data dictionary', '', 'Generated from the live Gold schema plus reviewed source-to-target definitions.',
             '', 'Grain: one row per canonical customer. Amounts are USD. All identities are synthetic.', '',
             '| Column | SQL type | Source | Transformation / meaning |', '|---|---|---|---|']
    for column in dictionary:
        name = column['column_name']
        origin, meaning = LINEAGE[name]
        lines.append(f"| {name} | {column['data_type']} | {origin} | {meaning} |")
    lines += ['', '## Lineage', '', '```mermaid', 'flowchart LR',
              '  CRM[CRM JSON API] --> B[Restricted Bronze]', '  CSV[Billing CSV] --> B', '  LOG[Support JSON] --> B',
              '  B --> C[Silver customers / identity mapping]', '  B --> I[Silver invoices]', '  B --> T[Silver tickets]',
              '  C --> I', '  C --> T', '  I --> IM[Invoice metrics: customer grain]', '  T --> SM[Support metrics: customer grain]',
              '  C --> G[Gold customer_360]', '  IM --> G', '  SM --> G', '  G --> D[Allowlisted public exports]', '```', '',
              'Silver rows retain source_batch and source_row; these locate the exact Bronze receipt.',
              'The mappings above are reviewed definitions, not automatically inferred SQL column lineage.', '']
    atomic_write(public / 'data_dictionary.md', '\n'.join(lines))
    return public
