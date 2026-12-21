"""Small deterministic fixtures, intentionally dirty, using entirely invented identities."""
import csv
import json
from .contracts import FIELDS
from .pipeline import private_dir

DAY1 = '2026-12-01T09:00:00Z'
DAY2 = '2026-12-02T09:00:00Z'

def write_batch(directory, crm, billing, support, extra_crm=None):
    directory.mkdir(parents=True, exist_ok=True)
    contents = {}
    for source, records in [('crm', crm), ('support', support)]:
        fields = FIELDS[source] + (['name', 'email', 'phone'] + (extra_crm or []) if source == 'crm' else ['body'])
        contents[source + '.json'] = json.dumps({'fields': fields, 'records': records}, indent=2) + '\n'
    import io
    buf = io.StringIO(newline='')
    writer = csv.DictWriter(buf, fieldnames=FIELDS['billing'], lineterminator='\n')
    writer.writeheader()
    writer.writerows(billing)
    contents['billing.csv'] = buf.getvalue()
    # Never silently replace edited fixtures or a previously processed batch.
    for name, content in contents.items():
        path = directory / name
        if path.exists() and path.read_text() != content:
            raise ValueError(f'Fixture already differs: {path}. Use a separate data directory.')
    for name, content in contents.items():
        (directory / name).write_text(content)

def seed(data_dir):
    incoming = private_dir(data_dir) / 'incoming'
    crm, billing, support = [], [], []
    for i in range(1, 25):
        crm.append(dict(crm_id=f'CRM{i:03}', account_key=f'C{i:03}', billing_customer_id=f'B{i:03}',
                        support_customer_id=f'S{i:03}', segment=['enterprise', 'growth', 'small_business'][(i-1)%3],
                        status='inactive' if i == 24 else 'active', updated_at=DAY1,
                        name=f'Synthetic Contact {i}', email=f'person{i}@example.invalid', phone=f'+1-202-555-{100+i:04}'))
        for j in range(1, 3):
            billing.append(dict(invoice_id=f'I{i:03}-{j}', billing_customer_id=f'B{i:03}',
                                amount=str(100 if i == 1 and j == 1 else 50 if i == 1 else i*35+j*25), currency='USD',
                                due_date='2026-11-20' if i % 3 else '2026-12-15',
                                status='paid' if i % 5 == 0 else 'open', updated_at=DAY1))
        for j in range(1, 3 if i % 2 else 2):
            support.append(dict(ticket_id=f'T{i:03}-{j}', support_customer_id=f'S{i:03}', category=['billing','technical','account'][i%3],
                                priority='high' if i % 4 == 1 else 'medium', status='closed' if i % 3 == 0 else 'open',
                                opened_at='2026-11-28T09:00:00Z', updated_at=DAY1,
                                body=f'Synthetic ticket; contact person{i}@example.invalid. Never export this field.'))
    # Duplicate delivery + malformed amount + unresolved identity + missing row value.
    billing += [dict(billing[0]), dict(billing[1], invoice_id='BAD-AMOUNT', amount='oops'),
                dict(billing[1], invoice_id='BAD-CUSTOMER', billing_customer_id='B999')]
    support += [dict(support[0], ticket_id='BAD-PRIORITY', priority='critical')]
    crm += [dict(crm[0], crm_id='CRM999', account_key='C999', billing_customer_id='B999', support_customer_id='S999', segment='')]
    write_batch(incoming / '2026-12-01', crm, billing, support)
    # A paid invoice, a later customer status, one ticket closed, additive CRM schema,
    # a stale update, and two conflicting versions with the same source timestamp.
    next_crm = [dict(crm[0], segment='growth', updated_at=DAY2, loyalty_tier='gold')]
    next_billing = [dict(billing[0], status='paid', updated_at=DAY2),
                    dict(billing[0], updated_at='2026-11-30T09:00:00Z'),
                    dict(billing[1], status='paid')]  # same version, different content -> quarantine
    next_support = [dict(support[0], status='closed', updated_at=DAY2)]
    write_batch(incoming / '2026-12-02', next_crm, next_billing, next_support, ['loyalty_tier'])
    return incoming
