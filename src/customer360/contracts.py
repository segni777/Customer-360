"""Explicit contracts: structural drift blocks a batch; bad records are isolated."""
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
import re

FIELDS = {
    'crm': ['crm_id', 'account_key', 'billing_customer_id', 'support_customer_id',
            'segment', 'status', 'updated_at'],
    'billing': ['invoice_id', 'billing_customer_id', 'amount', 'currency', 'due_date', 'status', 'updated_at'],
    'support': ['ticket_id', 'support_customer_id', 'category', 'priority', 'status', 'opened_at', 'updated_at'],
}
FILES = {'crm': 'crm.json', 'billing': 'billing.csv', 'support': 'support.json'}

class ContractError(ValueError):
    """A source envelope/schema cannot be safely interpreted."""

class RecordError(ValueError):
    """A row is invalid. Codes deliberately contain no source values or PII."""

def required(row, field):
    value = row.get(field)
    if not isinstance(value, str) or not value.strip():
        raise RecordError('missing_or_invalid_' + field)
    return value.strip()

def identifier(row, field):
    value = required(row, field)
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', value):
        raise RecordError('invalid_' + field)
    return value

def timestamp(row, field):
    try:
        value = datetime.fromisoformat(required(row, field).replace('Z', '+00:00'))
        if value.tzinfo is None:
            raise ValueError()
        return value.astimezone(timezone.utc)
    except ValueError:
        raise RecordError('invalid_' + field) from None

def choice(row, field, allowed):
    value = required(row, field).lower()
    if value not in allowed:
        raise RecordError('invalid_' + field)
    return value

def normalize(source, row):
    if not isinstance(row, dict):
        raise RecordError('record_not_object')
    # Ignore additive columns; downstream schemas remain explicit allowlists.
    for field in FIELDS[source]:
        required(row, field)
    updated = timestamp(row, 'updated_at')
    if source == 'crm':
        return {
            'customer_id': identifier(row, 'account_key'),
            'crm_id': identifier(row, 'crm_id'),
            'billing_customer_id': identifier(row, 'billing_customer_id'),
            'support_customer_id': identifier(row, 'support_customer_id'),
            'segment': choice(row, 'segment', {'enterprise', 'growth', 'small_business'}),
            'status': choice(row, 'status', {'active', 'inactive'}), 'updated_at': updated,
        }
    if source == 'billing':
        try:
            amount = Decimal(required(row, 'amount'))
            if not amount.is_finite() or amount < 0 or amount > Decimal('9999999999.99'):
                raise ValueError()
            if amount != amount.quantize(Decimal('.01')):
                raise ValueError()
        except (InvalidOperation, ValueError):
            raise RecordError('invalid_amount') from None
        try:
            due = date.fromisoformat(required(row, 'due_date'))
        except ValueError:
            raise RecordError('invalid_due_date') from None
        return {
            'invoice_id': identifier(row, 'invoice_id'),
            'source_customer_id': identifier(row, 'billing_customer_id'),
            'amount': amount, 'currency': choice(row, 'currency', {'usd'}).upper(),
            'due_date': due, 'status': choice(row, 'status', {'open', 'paid', 'void'}),
            'updated_at': updated,
        }
    opened = timestamp(row, 'opened_at')
    if opened > updated:
        raise RecordError('opened_after_updated')
    return {
        'ticket_id': identifier(row, 'ticket_id'),
        'source_customer_id': identifier(row, 'support_customer_id'),
        'category': choice(row, 'category', {'billing', 'technical', 'account'}),
        'priority': choice(row, 'priority', {'low', 'medium', 'high'}),
        'status': choice(row, 'status', {'open', 'pending', 'closed'}),
        'opened_at': opened, 'updated_at': updated,
    }
