-- Gold: calendar dimension, one row per day between calendar_start and calendar_end (pipeline
-- configuration). date_key (yyyymmdd) is what fact tables store: readable, sortable, and the same in
-- every environment.
CREATE OR REFRESH MATERIALIZED VIEW dim_date
CLUSTER BY AUTO
COMMENT 'Calendar: one row per day with ISO week and year, month and quarter; key date_key (yyyymmdd).'
AS SELECT
    cast(date_format(calendar_date, 'yyyyMMdd') AS INT) AS date_key,
    calendar_date,
    year(calendar_date) AS calendar_year,
    quarter(calendar_date) AS calendar_quarter,
    month(calendar_date) AS calendar_month,
    date_format(calendar_date, 'MMMM') AS month_name,
    -- ISO 8601 weeks start on Monday; a week belongs to the year of its Thursday.
    year(date_add(calendar_date, 3 - weekday(calendar_date))) AS iso_year,
    weekofyear(calendar_date) AS iso_week,
    weekday(calendar_date) + 1 AS iso_day_of_week,
    weekday(calendar_date) >= 5 AS is_weekend
FROM (
    SELECT explode(sequence(DATE '${calendar_start}', DATE '${calendar_end}', INTERVAL 1 DAY)) AS calendar_date
) AS days;
