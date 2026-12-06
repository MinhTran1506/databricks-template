"""Incremental extraction from relational sources over JDBC (watermark pattern).

Prefer, in order: Lakeflow Connect (managed CDC connectors), Lakehouse Federation (query in place),
then this module for databases neither covers. See src/pipelines/s02_relational/README.md.
"""
