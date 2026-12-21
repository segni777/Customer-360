with expected as (
  select coalesce(sum(amount), 0) as total
  from {{ source('silver', 'invoices') }}
  where status = 'open' and due_date < cast('{{ var("as_of") }}' as date)
), actual as (
  select coalesce(sum(overdue_balance), 0) as total from {{ ref('customer_360') }}
)
select expected.total, actual.total from expected, actual where expected.total <> actual.total

