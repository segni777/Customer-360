# Customer 360 data dictionary

Generated from the live Gold schema plus reviewed source-to-target definitions.

Grain: one row per canonical customer. Amounts are USD. All identities are synthetic.

| Column | SQL type | Source | Transformation / meaning |
|---|---|---|---|
| customer_id | VARCHAR | CRM.account_key | Canonical synthetic account identifier; exact crosswalk joins. |
| segment | VARCHAR | CRM.segment | Trim and lowercase; enterprise/growth/small_business only. |
| account_status | VARCHAR | CRM.status | Trim and lowercase; active/inactive only. |
| invoice_count | BIGINT | Billing.invoice_id + Billing.billing_customer_id | Count latest valid invoice records per customer, including paid/void. |
| outstanding_balance | DECIMAL(18,2) | Billing.amount + Billing.status | Sum amount for open invoices. USD; decimal arithmetic. |
| overdue_balance | DECIMAL(18,2) | Billing.amount + Billing.status + Billing.due_date + as_of | Sum open invoice amounts with due_date < as_of. USD. |
| overdue_invoices | BIGINT | Billing.status + Billing.due_date + as_of | Count open invoices due strictly before as_of. |
| unresolved_tickets | BIGINT | Support.status | Count open/pending tickets per customer. |
| high_priority_tickets | BIGINT | Support.status + Support.priority | Count unresolved tickets whose priority is high. |
| attention_level | VARCHAR | CRM.status + overdue_balance + unresolved_tickets + high_priority_tickets | Inactive overrides; overdue plus unresolved = urgent; overdue or high priority = review; otherwise routine. |
| oldest_unresolved_at | TIMESTAMP WITH TIME ZONE | Support.opened_at + Support.status | Earliest opened_at among open/pending tickets; null if none. |
| crm_updated_at | TIMESTAMP WITH TIME ZONE | CRM.updated_at | Latest accepted CRM source version in UTC. |
| billing_updated_at | TIMESTAMP WITH TIME ZONE | Billing.updated_at | Maximum accepted source update time for customer invoices. |
| support_updated_at | TIMESTAMP WITH TIME ZONE | Support.updated_at | Maximum accepted source update time for customer tickets. |
| as_of_date | DATE | Pipeline --as-of | Explicit business date; independent of wall-clock run time. |

## Lineage

```mermaid
flowchart LR
  CRM[CRM JSON API] --> B[Restricted Bronze]
  CSV[Billing CSV] --> B
  LOG[Support JSON] --> B
  B --> C[Silver customers / identity mapping]
  B --> I[Silver invoices]
  B --> T[Silver tickets]
  C --> I
  C --> T
  I --> IM[Invoice metrics: customer grain]
  T --> SM[Support metrics: customer grain]
  C --> G[Gold customer_360]
  IM --> G
  SM --> G
  G --> D[Allowlisted public exports]
```

Silver rows retain source_batch and source_row; these locate the exact Bronze receipt.
The mappings above are reviewed definitions, not automatically inferred SQL column lineage.
