select customer_id from {{ ref('customer_360') }}
where overdue_balance < 0 or outstanding_balance < overdue_balance

