"""Fixtures of the workspace integration suite (marker `integration`).

The suite checks what the reference jobs wrote in a deployed workspace: the tables of
`reference_e2e` after seed batch 1 and after batch 2 (test_reference_e2e.py), and the tables of the
converted Synapse examples (test_sql_examples.py). CI runs it through `ci/scripts/test.sh
integration <stage>`, right after the job of that stage; it never deploys or starts jobs itself.

Environment:
- INTEGRATION_TARGET: the bundle target the jobs ran in (CI: test). Unset, every test skips;
  REQUIRE_INTEGRATION=1 (set by test.sh) fails instead, so CI cannot pass by skipping.
- INTEGRATION_CATALOG: the reference catalog, default `<target>_reference`.
- INTEGRATION_SCHEMA_PREFIX: prefix of every schema name, '' in test. A development-mode deploy to
  dev writes personal schemas (dev_<user>_reference_silver ...): set it to dev_<user>_reference_.
- INTEGRATION_STAGE: 1 or 2, the seed batches the last `reference_e2e` run loaded.
- Authentication: DATABRICKS_HOST with the CI identity (azure-cli auth after the pipeline's Azure
  login), or DATABRICKS_CONFIG_PROFILE naming a profile you chose. With neither the suite skips:
  it never falls back to a default profile, which could point at another workspace.

Statements run on the SQL warehouse `<target>-etl`, the one the bundles' SQL tasks use.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import pytest

from skips import skip_or_fail
from warehouse import Warehouse

# The schemas the reference bundle writes, by their default names (bundles/reference/databricks.yml
# and bundles/_shared/variables.yml); test uses them as they are.
SCHEMAS = ("bronze_files", "bronze_erp", "silver", "gold", "ops", "sql_examples")
STAGES = ("1", "2")


@dataclass(frozen=True)
class Settings:
    target: str
    catalog: str
    schema_prefix: str


@pytest.fixture(scope="session")
def settings() -> Settings:
    target = os.environ.get("INTEGRATION_TARGET", "").strip()
    if not target:
        skip_or_fail(
            "INTEGRATION_TARGET is not set: the integration suite checks a deployed workspace "
            "(ci/scripts/test.sh integration <stage>)",
            "REQUIRE_INTEGRATION",
        )
    if not (os.environ.get("DATABRICKS_HOST") or os.environ.get("DATABRICKS_CONFIG_PROFILE")):
        skip_or_fail(
            "set DATABRICKS_HOST (CI identity) or DATABRICKS_CONFIG_PROFILE (a profile you choose): "
            "the integration suite never falls back to a default profile",
            "REQUIRE_INTEGRATION",
        )
    return Settings(
        target=target,
        catalog=os.environ.get("INTEGRATION_CATALOG", "").strip() or f"{target}_reference",
        schema_prefix=os.environ.get("INTEGRATION_SCHEMA_PREFIX", "").strip(),
    )


@pytest.fixture(scope="session")
def target(settings: Settings) -> str:
    return settings.target


@pytest.fixture(scope="session")
def catalog(settings: Settings) -> str:
    return settings.catalog


@pytest.fixture(scope="session")
def schemas(settings: Settings) -> dict[str, str]:
    """Schema names by their default name: `schemas["silver"]`."""
    return {name: f"{settings.schema_prefix}{name}" for name in SCHEMAS}


@pytest.fixture(scope="session")
def stage(settings: Settings) -> int:
    """The seed batches loaded by the last reference_e2e run: the checks expect that state."""
    text = os.environ.get("INTEGRATION_STAGE", "").strip()
    if text not in STAGES:
        pytest.fail(
            f"INTEGRATION_STAGE must be 1 or 2 (the seed_batches of the last reference_e2e run), got {text!r}",
            pytrace=False,
        )
    return int(text)


@pytest.fixture(scope="session")
def warehouse(settings: Settings) -> Warehouse:
    from databricks.sdk import WorkspaceClient

    return Warehouse.named(WorkspaceClient(), f"{settings.target}-etl", settings.catalog)
