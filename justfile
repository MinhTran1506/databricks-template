# Developer commands (https://just.systems). just comes with the dev environment (rust-just):
#
#   uv run just            # the recipes and their arguments
#   uv run just lint
#
# Each recipe runs what CI runs (ci/scripts) or the Databricks CLI with the profile you name:
# nothing picks a workspace profile for you. Bundle folders take forward slashes
# (bundles/sales/orders), also on Windows. The ci/scripts need bash 4.4 on PATH (Git Bash on Windows)
# and the Databricks CLI at ci/versions.env's version for the bundle recipes. The comment line right
# above a recipe is its description in `just --list`.

set windows-shell := ["powershell.exe", "-NoLogo", "-NoProfile", "-Command"]

# List the recipes.
default:
    {{ just_executable() }} --list

# Create the dev environment (.venv from uv.lock) and the git hooks (.pre-commit-config.yaml).
setup:
    uv sync --frozen
    uv run --frozen pre-commit install

# Run every linter CI runs (ci/scripts/lint.sh).
lint:
    bash ci/scripts/lint.sh

# Build the documentation site as CI does: broken links or anchors and pages missing from the nav fail.
docs:
    bash ci/scripts/docs.sh

# Preview the documentation site with live reload on http://127.0.0.1:8000.
docs-serve:
    bash ci/scripts/docs.sh --serve

# Run the unit, contract and data-quality tests (local Spark, Java 17 or 21); extra args go to pytest.
test *args:
    bash ci/scripts/test.sh unit {{ args }}

# Validate one bundle for one target offline, as CI does (fake workspace; DATABRICKS_CLI or PATH).
validate bundle target="dev":
    uv run --frozen pytest "tests/bundles/test_bundles.py::test_bundle_validates_and_conforms[{{ bundle }}-{{ target }}]"

# There is no target argument: CD deploys test and prod. Validation and the conformance check first.
# Deploy one bundle to your dev target as the profile you name.
deploy bundle $DATABRICKS_CONFIG_PROFILE:
    bash ci/scripts/bundle-deploy.sh {{ bundle }} dev

# Answer the domain prompt with the same domain: the bundle lands in bundles/<domain>/<product>.
# Create a data product from templates/data-product, as the profile you name.
new-product domain $DATABRICKS_CONFIG_PROFILE:
    databricks bundle init templates/data-product --output-dir bundles/{{ domain }}

# Uses your Azure CLI login (az login); the state storage is private, so run it from the VNet.
# Plan one Terraform layer of one environment.
tf-plan layer env:
    bash ci/scripts/tf-plan.sh {{ env }} {{ layer }}

# Stages: reset, e2e-1, e2e-2, sql-examples, on your dev deployment of bundles/reference. Dev writes
# personal schemas: pass their prefix (dev_<user>_reference_). reset empties the shared dev landing
# volume for every developer.
# Run one stage of the integration suite as the profile you name.
integration stage $DATABRICKS_CONFIG_PROFILE $INTEGRATION_SCHEMA_PREFIX $INTEGRATION_TARGET="dev":
    bash ci/scripts/test.sh integration {{ stage }}
