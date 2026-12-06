-- Inventory of a Synapse dedicated SQL pool, in the columns of migration/inventory/synapse_objects.csv:
-- one row per table, external table, view, materialized view, procedure and function.
--
-- Run it in the dedicated SQL pool (<<FILL_ME>>.sql.azuresynapse.net) as a user with VIEW DEFINITION
-- and VIEW DATABASE STATE, from SQL Server Management Studio or the VS Code mssql extension, and save
-- the result grid as CSV (it has the header of synapse_objects.csv). sqlcmd output is not CSV: it
-- adds a dashes line, a row-count footer and unquoted values. It reads catalog views and DMVs only.
--
-- Sizes follow the documented table-size query (vTableSizes): row counts of the heap or clustered
-- index (index_id 0 or 1) and reserved pages of all indexes, summed over the compute nodes'
-- distributions. They are for planning: replicated tables also count the copy cached on each compute
-- node once it is built (divide by SELECT COUNT(*) FROM sys.dm_pdw_nodes WHERE type = 'COMPUTE').
-- Materialized views are the views with a clustered index row in sys.indexes (Microsoft's query) and
-- have their own distribution catalog views; when their row_count and size_mb come out empty, read
-- them with DBCC PDW_SHOWSPACEUSED('<schema>.<view>').
-- distribution_column lists every hash column (multi-column distribution) in distribution order.
-- definition_lines counts the lines of views, procedures and functions: a first measure of effort.
-- The last six columns are left empty for the migration team.

WITH
table_sizes AS (
    SELECT
        tm.object_id,
        SUM(CASE WHEN ps.index_id <= 1 THEN ps.row_count ELSE 0 END) AS row_count,
        SUM(ps.reserved_page_count) * 8 / 1024.0 AS size_mb
    FROM sys.pdw_table_mappings AS tm
    INNER JOIN sys.pdw_nodes_tables AS nt
        ON tm.physical_name = nt.name
    INNER JOIN sys.dm_pdw_nodes AS pn
        ON nt.pdw_node_id = pn.pdw_node_id
    INNER JOIN sys.dm_pdw_nodes_db_partition_stats AS ps
        ON
            nt.object_id = ps.object_id
            AND nt.pdw_node_id = ps.pdw_node_id
            AND nt.distribution_id = ps.distribution_id
    WHERE pn.type = 'COMPUTE'
    GROUP BY tm.object_id
),

hash_columns AS (
    SELECT
        object_id,
        column_id,
        distribution_ordinal
    FROM sys.pdw_column_distribution_properties
    UNION ALL
    SELECT
        object_id,
        column_id,
        distribution_ordinal
    FROM sys.pdw_materialized_view_column_distribution_properties
),

distribution_columns AS (
    SELECT
        hc.object_id,
        STRING_AGG(c.name, ';') WITHIN GROUP (ORDER BY hc.distribution_ordinal) AS distribution_column
    FROM hash_columns AS hc
    INNER JOIN sys.columns AS c
        ON hc.object_id = c.object_id AND hc.column_id = c.column_id
    WHERE hc.distribution_ordinal >= 1
    GROUP BY hc.object_id
),

inventoried AS (
    SELECT
        o.object_id,
        s.name AS schema_name,
        o.name AS object_name,
        m.definition,
        CASE
            WHEN o.type = 'U' AND t.is_external = 1 THEN 'external table'
            WHEN o.type = 'U' THEN 'table'
            WHEN o.type = 'V' AND vi.object_id IS NOT NULL THEN 'materialized view'
            WHEN o.type = 'V' THEN 'view'
            WHEN o.type = 'P' THEN 'procedure'
            ELSE 'function'
        END AS object_type
    FROM sys.objects AS o
    INNER JOIN sys.schemas AS s
        ON o.schema_id = s.schema_id
    LEFT JOIN sys.tables AS t
        ON o.object_id = t.object_id
    LEFT JOIN sys.sql_modules AS m
        ON o.object_id = m.object_id
    LEFT JOIN sys.indexes AS vi
        ON o.type = 'V' AND o.object_id = vi.object_id AND vi.index_id < 2
    WHERE
        o.type IN ('U', 'V', 'P', 'FN', 'IF', 'TF')
        AND o.is_ms_shipped = 0
)

SELECT
    i.object_type,
    i.schema_name,
    i.object_name,
    ISNULL(COALESCE(tdp.distribution_policy_desc, mdp.distribution_policy_desc), '') AS distribution,
    ISNULL(dc.distribution_column, '') AS distribution_column,
    ISNULL(ix.type_desc, '') AS index_type,
    ts.row_count,
    CAST(ts.size_mb AS DECIMAL(18, 1)) AS size_mb,
    (DATALENGTH(i.definition) - DATALENGTH(REPLACE(i.definition, NCHAR(10), N''))) / 2 + 1 AS definition_lines,
    '' AS wave,
    '' AS target_object,
    '' AS conversion,
    '' AS owner,
    '' AS status,
    '' AS notes
FROM inventoried AS i
LEFT JOIN sys.pdw_table_distribution_properties AS tdp
    ON i.object_id = tdp.object_id
LEFT JOIN sys.pdw_materialized_view_distribution_properties AS mdp
    ON i.object_id = mdp.object_id
LEFT JOIN distribution_columns AS dc
    ON i.object_id = dc.object_id
LEFT JOIN sys.indexes AS ix
    ON i.object_id = ix.object_id AND ix.index_id <= 1
LEFT JOIN table_sizes AS ts
    ON i.object_id = ts.object_id
ORDER BY i.schema_name, i.object_type, i.object_name;
