# s10 — Shared library: the `dataplatform` wheel

Code that every pipeline and job would otherwise write again lives in one Python package,
[`src/dataplatform`](../../src/dataplatform/README.md): settings and names, audit columns,
data-quality rule sets, ingestion readers, idempotent MERGE, backfill windows and reconciliation.
Each bundle that uses it builds it as a wheel with uv on every deploy and installs it where its code
runs, so no product copies library code. The library's README lists the modules and who uses them.

| File | What it holds |
|---|---|
| [src/dataplatform/README.md](../../src/dataplatform/README.md) | rules of the library, modules, how bundles use it, development |
| [src/dataplatform/pyproject.toml](../../src/dataplatform/pyproject.toml) | name, version, Python 3.12 (serverless environment 6), one runtime dependency (`pyyaml`), `uv_build` backend |
| [pyproject.toml](../../pyproject.toml) | the repository's uv workspace: the library is a member, installed editable with the test tools and linters (`uv.lock`) |
| `artifacts.dataplatform` in [bundles/reference/databricks.yml](../../bundles/reference/databricks.yml) | the build on deploy; the same block in `bundles/reference-sources`, `bundles/platform-observability`, `migration/reconciliation` and products generated with a library pattern |

**Use when** code is shared by more than one pipeline, job or product: platform conventions
(configuration, qualified names, audit columns, logging, secrets) and frameworks that would
otherwise be copied (Auto Loader defaults, JDBC watermark extracts, the REST data source, the
metadata-driven generator, rule sets and quarantine, MERGE, backfill, reconciliation). One
implementation is unit-tested once and fixed once.

**Avoid when** the code is one product's business logic: keep it in the product's own
`src/<product>_lib` package, imported through the pipeline's `root_path` (the data product
template does this; see [bundles/sales/orders](../../bundles/sales/orders/README.md)), where its
team changes it with the product. Avoid it also for what a pipeline does declaratively (AUTO CDC,
expectations, Auto Loader): use the feature; the library only adds platform defaults around it.

**Runs on** whatever runs its callers: serverless pipelines, serverless job tasks and classic job
clusters.

## How it is built and deployed

```mermaid
flowchart LR
  A["bundle deploy"] --> B["uv build --wheel --clear --out-dir dist"]
  B --> C["wheel uploaded with the bundle"]
  C --> D["serverless pipeline: environment.dependencies"]
  C --> E["serverless job task: environments[].spec.dependencies"]
  C --> F["classic job cluster: task libraries"]
```

1. `databricks bundle deploy` runs the artifact's `build` command in `src/dataplatform`. The
   library is a member of the repository's uv workspace, where a plain `uv build` writes to the
   workspace root's `dist/`; `--out-dir dist` keeps the wheel next to the package, where the
   installs look, and `--clear` removes an earlier version's wheel that `dist/*.whl` would also
   match.
2. The CLI uploads the wheel with the bundle and points the resources' local path
   (`<path>/src/dataplatform/dist/*.whl`, relative to the resource file) at the uploaded file.
3. Each pipeline or job installs it when it starts:

| Runs on | Declared as | Example |
|---|---|---|
| serverless pipeline | `environment.dependencies` ([PREVIEW] pipeline environments) | [s01_files.pipeline.yml](../../bundles/reference/resources/s01_files.pipeline.yml) |
| serverless job task | `environments[].spec.dependencies` | [s09_backfill.job.yml](../../bundles/reference/resources/s09_backfill.job.yml) |
| classic job cluster | task `libraries: [{whl: ...}]` | [s02_jdbc_extract.job.yml](../../bundles/reference-sources/resources/s02_jdbc_extract.job.yml) |

The exact artifact block and paths are in the library's README,
[How bundles use it](../../src/dataplatform/README.md#how-bundles-use-it).
[test_artifacts.py](../../tests/contract/test_artifacts.py) runs every bundle's build command in a
copy of the workspace, so a build that writes elsewhere fails in CI, not on deploy.

## Versions

- **One version per commit.** `version` in `pyproject.toml` is fixed (`0.1.0`); every bundle builds
  the library from the commit it deploys, so a product runs the library of that commit. There is
  no package feed to publish to or pin against.
- **Dev deploys reinstall.** The dev target sets `presets.artifacts_dynamic_version: true`
  ([targets.yml](../../bundles/_shared/targets.yml)): each deploy stamps a unique version, so a
  rebuilt wheel is installed again instead of a cached one.
- **A change reaches every caller on its next deploy.** `src/dataplatform/**` is in the trigger
  paths of every bundle that builds it ([ci/bundle-paths.yml](../../ci/bundle-paths.yml); generated
  products add it from their `ci-paths.snippet`), so CI validates and deploys them all. Keep
  functions backwards compatible, or change every caller in the same pull request.
- **Owners.** The data platform team reviews every change to `/src/dataplatform/`
  ([CODEOWNERS](../../.github/CODEOWNERS), with "Require review from Code Owners" on `main`).

## What goes where

| Code | Where | Why |
|---|---|---|
| Platform conventions and frameworks used by several products | `src/dataplatform` | one tested implementation, deployed with every caller |
| Shared job entry points (JDBC extract, DQ collector, backfill driver) | `src/jobs`, synced by the bundles that run them | scripts with arguments, built on the library |
| One product's business logic (field lists, derivations, joins) | `src/<product>_lib` in the product's bundle | changes with the product, owned and tested by its team |
| Pipeline declarations (`@dp.table`, flows, expectations) | the pipeline's `transformations/` | wiring only; the logic is pure functions, tested on local Spark |

The library's own rules, in its README: pure functions over DataFrames and small frameworks,
nothing at import time, PySpark not a dependency, as few runtime dependencies as possible (each is
installed on every pipeline and job that uses the wheel), no hard-coded catalogs, schemas, paths or
secrets ([Rules of the library](../../src/dataplatform/README.md#rules-of-the-library)).

## Tests

- Unit tests per module in `tests/unit` (`test_<module>.py`), rule sets pinned in
  `tests/data_quality`, on local Spark: `uv run just test` runs them as CI does.
- Pipeline code is tested through the fake `pyspark.pipelines` module
  ([tests/fake_dp.py](../../tests/fake_dp.py)); SQL a function sends to Spark through
  [tests/recording_session.py](../../tests/recording_session.py).
- The build itself: [test_artifacts.py](../../tests/contract/test_artifacts.py).

## Alternative: Poetry

Design §6.2 documents Poetry as the alternative build tool; it is not built here.

- **Why not here.** The repository is one uv workspace: one lock file (`uv.lock`) for the library,
  the tests and the linters, and CI already installs uv. Poetry would add a second resolver and a
  second lock file for one package.
- **When it is right.** A team that packages with Poetry already, or a library kept in its own
  repository outside this workspace.
- **What changes.** The package's `pyproject.toml` uses the `poetry-core` build backend, and the
  artifact's `build` becomes `poetry build --format wheel --clean`. Poetry writes to the package's
  own `dist/` by default and `--clean` empties it first, so the install paths
  (`<path>/dist/*.whl`) stay the same.
