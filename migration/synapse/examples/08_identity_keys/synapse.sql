-- 08 Surrogate keys with IDENTITY (Synapse).
--
-- A replicated product dimension whose surrogate key is an IDENTITY column; new products are
-- appended, and fact loads look the key up by product_id. In a dedicated SQL pool IDENTITY values
-- are unique but not consecutive (each distribution draws its own range), and the same product gets
-- a different key in every environment and after every rebuild.
-- Converted: databricks.sql in this folder.

IF OBJECT_ID('dw.dim_product') IS NULL
    CREATE TABLE dw.dim_product
    (
        product_key INT IDENTITY (1, 1) NOT NULL,
        product_id INT NOT NULL,
        product_name NVARCHAR(200) NULL,
        brand NVARCHAR(100) NULL,
        category NVARCHAR(100) NULL
    )
    WITH (DISTRIBUTION = REPLICATE, CLUSTERED INDEX (product_id));

INSERT INTO dw.dim_product (product_id, product_name, brand, category)
SELECT
    s.product_id,
    s.product_name,
    s.brand,
    s.category
FROM stg.products AS s
WHERE NOT EXISTS (SELECT 1 FROM dw.dim_product AS d WHERE d.product_id = s.product_id);
