"""Secrets from the environment's Key Vault-backed secret scope.

The scope has the same name in every environment (Terraform layer 30 `secret_scope`), and each
environment's scope points at that environment's Key Vault, so code passes only the scope and key.
Databricks redacts secret values in notebook and job output. Prefer Unity Catalog connections and
service credentials, which need no secret in code at all; use this for what they do not cover
(for example an API token of a SaaS source).
"""

from __future__ import annotations


def get_secret(scope: str, key: str) -> str:
    """Secret value from a secret scope (works in jobs and pipelines on Databricks only)."""
    # Imported lazily: databricks-sdk is present on Databricks compute, not necessarily on laptops.
    from databricks.sdk.runtime import dbutils

    return dbutils.secrets.get(scope=scope, key=key)
