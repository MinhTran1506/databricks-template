-- 04 Upsert of a dimension from a full extract: UPDATE ... FROM, INSERT ... WHERE NOT EXISTS, DELETE.
--
-- stg.outlets holds today's full extract of the outlet master; dw.dim_outlet is its current state.
-- The UPDATE uses the implicit join on the target's name, the form every dedicated SQL pool accepts
-- (ANSI joins in UPDATE came later). Changes are detected with ISNULL(..., '') because <> is unknown
-- when a side is NULL.
-- Converted: databricks.sql in this folder.

CREATE PROCEDURE dw.usp_merge_dim_outlet
AS
BEGIN
    SET NOCOUNT ON;

    -- An empty extract means the upstream load failed: deleting every outlet would be wrong.
    IF NOT EXISTS (SELECT 1 FROM stg.outlets)
        THROW 50003, 'stg.outlets is empty: dim_outlet left unchanged', 1;

    DECLARE @now DATETIME2 = GETDATE();

    BEGIN TRANSACTION;

    UPDATE dw.dim_outlet
    SET
        outlet_name = s.outlet_name,
        region = s.region,
        city = s.city,
        updated_at = @now
    FROM stg.outlets AS s
    WHERE
        dw.dim_outlet.outlet_id = s.outlet_id
        AND (
            ISNULL(dw.dim_outlet.outlet_name, '') <> ISNULL(s.outlet_name, '')
            OR ISNULL(dw.dim_outlet.region, '') <> ISNULL(s.region, '')
            OR ISNULL(dw.dim_outlet.city, '') <> ISNULL(s.city, '')
        );

    INSERT INTO dw.dim_outlet (outlet_id, outlet_name, region, city, updated_at)
    SELECT
        s.outlet_id,
        s.outlet_name,
        s.region,
        s.city,
        @now
    FROM stg.outlets AS s
    WHERE NOT EXISTS (SELECT 1 FROM dw.dim_outlet AS d WHERE d.outlet_id = s.outlet_id);

    DELETE FROM dw.dim_outlet
    WHERE NOT EXISTS (SELECT 1 FROM stg.outlets AS s WHERE s.outlet_id = dw.dim_outlet.outlet_id);

    COMMIT TRANSACTION;
END;
