-- Reconciliation (singular test: every row returned is a failure): per currency, sales_monthly
-- counts the same order lines and net amount as the facts it summarises. A difference means a
-- dimension join dropped or duplicated fact rows.
WITH facts AS (
    SELECT
        currency,
        count(*) AS order_lines,
        sum(net_amount) AS net_amount
    FROM {{ source('gold', 'fact_order_lines') }}
    GROUP BY currency
),

monthly AS (
    SELECT
        currency,
        sum(order_lines) AS order_lines,
        sum(net_amount) AS net_amount
    FROM {{ ref('sales_monthly') }}
    GROUP BY currency
)

SELECT
    coalesce(f.currency, m.currency) AS currency,
    f.order_lines AS fact_order_lines,
    m.order_lines AS monthly_order_lines,
    f.net_amount AS fact_net_amount,
    m.net_amount AS monthly_net_amount
FROM facts AS f
FULL OUTER JOIN monthly AS m ON f.currency <=> m.currency
WHERE
    f.order_lines IS DISTINCT FROM m.order_lines
    OR f.net_amount IS DISTINCT FROM m.net_amount
