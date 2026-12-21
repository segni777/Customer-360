-- Grain: exactly one row per customer; joins are one-to-one.
select
    c.customer_id,
    c.segment,
    c.status as account_status,
    coalesce(i.invoice_count, 0) as invoice_count,
    coalesce(i.outstanding_balance, 0)::decimal(18,2) as outstanding_balance,
    coalesce(i.overdue_balance, 0)::decimal(18,2) as overdue_balance,
    coalesce(i.overdue_invoices, 0) as overdue_invoices,
    coalesce(s.unresolved_tickets, 0) as unresolved_tickets,
    coalesce(s.high_priority_tickets, 0) as high_priority_tickets,
    case
      when c.status <> 'active' then 'inactive'
      when coalesce(i.overdue_balance, 0) > 0 and coalesce(s.unresolved_tickets, 0) > 0 then 'urgent'
      when coalesce(i.overdue_balance, 0) > 0 or coalesce(s.high_priority_tickets, 0) > 0 then 'review'
      else 'routine'
    end as attention_level,
    s.oldest_unresolved_at,
    c.updated_at as crm_updated_at,
    i.billing_updated_at,
    s.support_updated_at,
    cast('{{ var("as_of") }}' as date) as as_of_date
from {{ source('silver', 'customers') }} c
left join {{ ref('invoice_metrics') }} i using (customer_id)
left join {{ ref('support_metrics') }} s using (customer_id)

