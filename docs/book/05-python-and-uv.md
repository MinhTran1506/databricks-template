# Chapter 5: The Python project and uv

## What you'll learn

- What uv is and the five ideas you need to use it here: project, workspace, lockfile, virtual
  environment and dependency groups.
- How the repository's root `pyproject.toml` gives every developer and CI job the same environment.
- How the shared library is built as a wheel and why PySpark is deliberately not one of its
  dependencies.
- How data products carry their own small Python project, and how their tests run.
- The commands you will use every day, why uv was chosen, and the pitfalls to avoid.

## uv in five ideas

**uv** is a Python package and project manager from Astral. One tool installs Python versions,
creates virtual environments, resolves and locks dependencies, runs commands and builds packages:
the jobs that `pyenv`, `venv`, `pip`, `pip-tools` and `build` used to share.

| Idea | What it is | In this repository |
|---|---|---|
| Project | a folder with a `pyproject.toml` that declares a name, a Python version and dependencies | the root, `src/dataplatform`, and each data product |
| Workspace | several projects developed together with one lockfile and one environment | the root workspace with one member, `src/dataplatform` |
| Lockfile | `uv.lock`: the exact version and hash of every package, for every platform | committed at the root; CI installs from it, never from a fresh resolve |
| Virtual environment | an isolated Python installation with the locked packages | `.venv/` at the root, created by `uv sync` (not committed) |
| Dependency groups | named sets of development dependencies, not part of a package (PEP 735) | `dev`, `ci` and `docs` at the root |

The lockfile is **universal**: one `uv.lock` resolves for Windows, macOS and Linux at once, so a
laptop and a Linux CI runner install the same versions.

How the pieces connect, from the files you edit to the wheel a job installs on Databricks:

```mermaid
flowchart LR
  pp["pyproject.toml<br/>(root + src/dataplatform)"] -->|"uv lock"| lock[("uv.lock<br/>committed")]
  lock -->|"uv sync"| venv[".venv<br/>laptop, CI runner"]
  venv -->|"uv run --frozen"| tools["pytest, ruff, sqlfluff,<br/>mkdocs, just"]
  lib["src/dataplatform/src"] -->|"uv build --wheel"| whl["dist/dataplatform-*.whl"]
  whl -->|"bundle artifact,<br/>uploaded on deploy"| env["serverless environment<br/>dependencies"]
  env --> run["pipelines and jobs<br/>import dataplatform"]
```

## The root project

The root `pyproject.toml` declares no package of its own. It is a workspace that gives everyone one
environment for the whole repository: the shared library, the test tools and the linters.

```toml
[tool.uv.workspace]
members = ["src/dataplatform"]

[tool.uv.sources]
dataplatform = { workspace = true }

[dependency-groups]
dev = [
    { include-group = "ci" },
    { include-group = "docs" },
    "dataplatform",
    "pytest>=8",
    # Local Spark for tests (Java 17 or 21). The connect extra runs tests through Spark Connect, like
    # serverless compute, and avoids starting Python workers for local data (slow on Windows).
    "pyspark[connect]>=4.0,<5",
    "pandas<3", # PySpark 4.x does not yet support pandas 3 (it warns)
    ...
]
ci = [
    "pyyaml>=6",
]
```

- `members = ["src/dataplatform"]` makes the shared library part of the workspace: it is installed
  into the root `.venv` in *editable* mode, so a change to its source is visible to the tests at once,
  without rebuilding.
- `dataplatform = { workspace = true }` tells uv to take `dataplatform` from the workspace, not
  from PyPI.
- The **`dev`** group is everything a developer needs: the library, pytest, a local PySpark for the
  unit tests (the `connect` extra makes the tests talk to Spark through Spark Connect, as serverless
  compute does), the linters (ruff, sqlfluff, yamllint, and actionlint and shellcheck as PyPI wheels
  that bundle their binaries), the Databricks SDK for the integration checks, pre-commit and `just`
  (the `rust-just` package). It includes the two smaller groups.
- The **`ci`** group holds only PyYAML: the change-detection jobs run
  `uv run --frozen --only-group ci bash ci/scripts/changes.sh ...` and do not download Spark to
  read one YAML file (`ci/bundle-paths.yml`).
- The **`docs`** group holds MkDocs and Material for MkDocs, pinned below their next major versions
  (the comment in the file explains why MkDocs 2 is not an option). `ci/scripts/docs.sh` builds the
  site with `--only-group docs`.

The same file configures the tools: pytest's test paths and markers, ruff's rules and line length
(120), and which modules count as first-party.

### What `uv sync` does

```bash
uv sync                 # creates .venv from uv.lock: the default group (dev) and the library
uv run just setup       # the same with --frozen, plus the git hooks
```

`uv sync` installs the locked versions of the `dev` group (uv's default group) and the workspace
members into `.venv`, and removes anything that is not in the lock. Afterwards, `uv run <command>`
runs a command inside that environment, with no activation step: `uv run pytest`,
`uv run ruff check .`, `uv run just lint`.

### `--frozen` and why CI uses it

By default, `uv run` first checks that `uv.lock` still matches `pyproject.toml` and updates both
the lock and the environment if they do not. That is convenient on a laptop and wrong in CI, where
the build must use exactly what was reviewed. So every script in `ci/scripts/` and every hook calls
`uv run --frozen ...`: use `uv.lock` as it is, without re-resolving.

!!! warning "Pitfall"
    `--frozen` trusts the lockfile completely: a dependency added to `pyproject.toml` but not locked
    is silently missing. After changing any dependency, run `uv lock` and commit `pyproject.toml` and
    `uv.lock` together. Nothing in CI checks this today (`uv lock --check` would; see the list of
    repository issues in the appendices), so the reviewer should look for both files in the diff.

Dependabot (`.github/dependabot.yml`) opens a weekly pull request that updates `uv.lock`; it runs the
`ci` workflow like any other change. uv itself is pinned too: every workflow installs
`UV_VERSION` from `ci/versions.env` with the `setup-uv` action, which refuses a uv binary whose
checksum it does not know.

### `--with`: a temporary overlay

One more flag appears in `ci/scripts/test.sh`. The tests that execute a real `MERGE` need
`delta-spark`, which is released some time after each PySpark version, so it is not in the lock.
The `delta` mode layers a matching pair over the locked environment for that one run:

```bash
uv run --frozen --with "pyspark==$DELTA_PYSPARK_VERSION" \
  --with "delta-spark==$DELTA_SPARK_VERSION" pytest -m delta tests/unit tests/contract tests/data_quality
```

`--with` installs the extra packages into a temporary environment on top of `.venv`; neither
`uv.lock` nor `.venv` changes. The versions come from `ci/versions.env`.

## The shared library as a wheel

`src/dataplatform` is a normal Python package with its own `pyproject.toml`:

```toml
[project]
name = "dataplatform"
version = "0.1.0"
description = "Shared helpers for Lakeflow pipelines and jobs: config, audit columns, data quality, ingestion, CDC, backfill, reconciliation."
readme = "README.md"
requires-python = ">=3.12" # serverless environment 6 runs Python 3.12
# PySpark is provided by the Databricks runtime and is NOT a dependency (installing it on
# serverless would shadow Databricks Connect). Keep this list short: every entry is installed on
# every pipeline and job that uses the wheel.
dependencies = ["pyyaml>=6"]

[build-system]
requires = ["uv_build>=0.8,<0.12"]
build-backend = "uv_build"
```

- `requires-python = ">=3.12"` matches serverless environment version 6, which runs Python 3.12.
- **PySpark is not a dependency.** Databricks provides Spark on the cluster or serverless
  environment. Installing a PyPI PySpark there would put a second Spark client on the path and
  shadow the one Databricks ships. For local tests, PySpark comes from the root `dev` group instead.
- The only runtime dependency is PyYAML, because every package listed here is installed on every
  job and pipeline that uses the library.
- `uv_build` is uv's own build backend. It needs no configuration for a package laid out as
  `src/<name>/`.

A bundle builds the wheel on every deploy. In `bundles/reference/databricks.yml`:

```yaml
artifacts:
  dataplatform:
    type: whl
    build: uv build --wheel --clear --out-dir dist
    path: ../../src/dataplatform
```

`uv build --wheel` builds only the wheel (no source distribution). `--out-dir dist` writes it to
`src/dataplatform/dist/`: inside a workspace, a plain `uv build` would write to the workspace root.
`--clear` deletes older wheels first, because the jobs install `dist/*.whl` and two versions of one
package would fail to install. [Chapter 7](07-shared-library.md) shows what is inside the wheel and how pipelines and jobs
install it.

Why a wheel rather than importing the source files through `sys.path`? A wheel is a versioned,
tested unit that installs the same way on serverless, on classic clusters and on a laptop, and its
imports work without path tricks. Product-local helpers, used by one product only, are fine as
plain files in the product's folder (next section).

## Data products have their own small project

A data product generated from the template carries its own `pyproject.toml`, here
`bundles/sales/orders/pyproject.toml`:

```toml
[project]
name = "sales-orders"
version = "0.1.0"
requires-python = ">=3.12" # serverless environment 6 runs Python 3.12
dependencies = []

[dependency-groups]
dev = [
    "pytest>=8",
    # Local Spark for tests (needs Java 17 or 21). Databricks serverless runs a newer, compatible Spark.
    "pyspark>=4.0,<5",
]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
```

This project is **not built** and not a member of the root workspace. It exists for the product's
unit tests and its tool settings: `pythonpath = ["src"]` lets the tests import `orders_lib`, the
product's pure transformation functions, exactly as the pipeline does at run time (its
`root_path: ../src` in `resources/orders.pipeline.yml` puts the same folder on `sys.path`).

`ci/scripts/test.sh unit` (and therefore `uv run just test`) runs every product's tests after the
main suites (unless you name test files yourself), from the repository root and inside the root
environment:

```bash
uv run --frozen pytest -c "$project" --rootdir "$(dirname "$project")" "$(dirname "$project")/tests"
```

`-c` points pytest at the product's own settings, `--rootdir` makes its paths resolve from the
product folder, and the root `.venv` supplies pytest and PySpark at the locked versions.

!!! note "The code differs from the product README"
    `bundles/sales/orders/README.md` and the template README suggest `uv run --group dev pytest`
    inside the product folder. Because the product is not a workspace member, uv then creates a
    second, unlocked `.venv` and a new `uv.lock` in that folder (and `uv.lock` is not in the
    product's `.gitignore`). Run the product tests from the repository root instead, as CI does:
    `uv run just test`, or the `pytest -c` command above for one product.

## Python versions

Serverless environment version 6 runs Python 3.12, and CI installs Python 3.12
(`PYTHON_VERSION=3.12` in `ci/versions.env`, passed to `setup-uv`). uv can install that version for
you (`uv python install 3.12`).

!!! warning "Pitfall"
    The projects say `requires-python = ">=3.12"` and the repository has no `.python-version` file,
    so on a laptop with a newer Python, `uv sync` may build `.venv` on 3.13 or later. Most code
    behaves the same, but a feature or a library wheel that exists only for the newer version would
    pass locally and fail on serverless. Pin your environment with `uv sync --python 3.12` (or add a
    `.python-version` file containing `3.12`, which uv reads).

## Everyday commands

| You want to | Run (from the repository root) |
|---|---|
| create or refresh your environment | `uv sync`, or `uv run just setup` (also installs the git hooks) |
| list the recipes | `uv run just --list` |
| run the linters CI runs | `uv run just lint` |
| run unit, contract, data quality and product tests | `uv run just test` (extra arguments go to pytest: `uv run just test -k jdbc`) |
| run one test file quickly | `uv run pytest tests/unit/test_jdbc.py -q` |
| add a development dependency | `uv add --group dev <package>`, then commit `pyproject.toml` and `uv.lock` |
| add a runtime dependency of the library | `uv add --package dataplatform <package>` (think twice: it lands on every job) |
| update one locked package | `uv lock --upgrade-package <package>` |
| build the library wheel by hand | `uv build --wheel --clear --out-dir dist` in `src/dataplatform` |
| run a tool without adding it | `uvx <tool>` (`ci/scripts/tf-check.sh` runs Checkov this way, at a pinned version) |

!!! warning "Pitfall"
    The unit tests start a local Spark session, which needs **Java 17 or 21** on the machine. On
    Windows without `HADOOP_HOME` (and its `winutils.exe`), tests that make Spark write files, such as
    streaming checkpoints and file sinks, are skipped, not failed; CI runs them on Linux. The `delta`
    tests are not part of `uv run just test` at all (`bash ci/scripts/test.sh delta` runs them), and
    run through pytest directly they skip without `delta-spark`. `ci/scripts/test.sh` sets
    `REQUIRE_DELTA=1` for the delta suite and `REQUIRE_DATABRICKS_CLI=1` for the bundle suite,
    which turn those skips into failures (`tests/skips.py`), in CI and wherever you run the script
    (`uv run just validate` runs pytest directly, so it still skips without a CLI). Read the
    summary line of a local run: `skipped` is not `passed`.

## Why uv

The design spec chose uv over Poetry (documented as the alternative) for reasons that matter in a
monorepo with CI on two systems:

- **One tool for everything**: Python versions, environments, locking, running and building. A new
  engineer installs uv and nothing else from the Python world; even `just` comes from the lockfile.
- **A universal, hashed lockfile**: the same versions on every platform, verified by hash.
- **Workspaces and dependency groups** fit the layout: the library is a member, the test and docs
  tools are groups, and CI installs only the group a job needs.
- **Speed**: environments are created in seconds, which keeps CI jobs and the devcontainer start
  fast.
- **A standard build backend** (`uv_build`) for the wheel, with no extra configuration.

Poetry is a reasonable choice for a team that already uses it, with its own lock format and plugin
ecosystem; switching would change the commands in `ci/scripts/`, the `artifacts` build command of
the bundles and the devcontainer, not the code.

## Key takeaways

- The root `pyproject.toml` is a uv workspace with one member (`src/dataplatform`) and three
  dependency groups (`dev`, `ci`, `docs`); `uv.lock` pins everything for every platform.
- `uv sync` builds `.venv`; `uv run` runs inside it; CI and hooks always use `--frozen`, so commit
  `uv.lock` with every dependency change.
- The library is built as a wheel by each bundle that uses it
  (`uv build --wheel --clear --out-dir dist`) and never depends on PySpark; only PyYAML is installed
  with it.
- Products carry a small, unbuilt `pyproject.toml` for their tests; run those tests from the
  repository root (`uv run just test`).
- Use Python 3.12 locally to match serverless, and Java 17 or 21 for local Spark.
- Next, [Chapter 6](06-bundles.md) explains the bundles that build and deploy all of this.
