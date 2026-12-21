-- Grain: one row per customer, BEFORE joining to support metrics.
select
    customer_id,
    count(*) as invoice_count,
    sum(case when status = 'open' then amount else 0 end)::decimal(18,2) as outstanding_balance,
    sum(case when status = 'open' and due_date < cast('{{ var("as_of") }}' as date)
        then amount else 0 end)::decimal(18,2) as overdue_balance,
    count(*) filter (where status = 'open' and due_date < cast('{{ var("as_of") }}' as date)) as overdue_invoices,
    max(updated_at) as billing_updated_at
from {{ source('silver', 'invoices') }}
group by customer_id

