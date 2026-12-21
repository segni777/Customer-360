-- Grain: one row per customer. Free-text ticket bodies never enter this model.
select
    customer_id,
    count(*) filter (where status in ('open', 'pending')) as unresolved_tickets,
    count(*) filter (where status in ('open', 'pending') and priority = 'high') as high_priority_tickets,
    min(opened_at) filter (where status in ('open', 'pending')) as oldest_unresolved_at,
    max(updated_at) as support_updated_at
from {{ source('silver', 'tickets') }}
group by customer_id

