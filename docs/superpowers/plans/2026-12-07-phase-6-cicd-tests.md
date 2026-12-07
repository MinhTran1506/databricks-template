# Phase 6 — CI/CD and Tests Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The CI/CD of design §8.4 and the test levels of §8.5: CI-tool-agnostic scripts in `ci/` called by both a GitHub Actions option (`.github/`) and an Azure DevOps option (`.azuredevops/`), change detection so only changed bundles and Terraform layers run, an integration suite that deploys `bundles/reference` to test and checks its tables, the Phase 5 workspace checks (Synapse examples as SQL file tasks), Delta tests on CI, and the developer tooling (`justfile`, pre-commit, devcontainer) — with the pipelines linted (actionlint, the Azure Pipelines schema) and every script tested locally.

**Architecture:** All logic lives in `ci/scripts/` (bash with `set -euo pipefail`, Python stdlib); workflow and pipeline YAML only install pinned tools (`ci/versions.env`), authenticate and call the scripts, so deleting one CI folder loses nothing. `ci/bundle-paths.yml` registers every bundle with the paths that trigger it and the environments CI deploys it to; `changed_bundles.py` and `changed_layers.py` turn a Git diff into the matrix of bundles and (layer, environment) pairs. Pull requests run offline checks on hosted runners (lint, unit/contract/DQ tests, Delta tests, `bundle validate --strict` for every target against the in-process fake workspace, Terraform fmt/validate/tflint/checkov) and a dev Terraform plan on a self-hosted runner; `main` deploys changed bundles to test, runs the integration suite, and after an approval deploys to prod; Terraform applies dev → test → prod with environment approvals. Everything that reaches Azure state or a workspace runs on self-hosted runners/agents in the VNet (private endpoints, infra/README.md "Network reachability"). Integration tests are pytest over the Databricks SDK (Statement Execution API on the `<env>-etl` warehouse) after `databricks bundle run`; Databricks Connect (design §8.5) is the documented alternative for DataFrame-level checks, in its own environment: it cannot be installed next to the dev group's pyspark.

**Tech Stack:** GitHub Actions (OIDC, environments), Azure Pipelines (workload identity federation service connections, `AzureCLI@2`), bash, Python 3.12 stdlib, pytest, databricks-sdk, Databricks CLI 1.30.0, Terraform ≥ 1.11 < 2.0, tflint, checkov, actionlint, shellcheck, yamllint, pre-commit, just.

## Global Constraints

- No secrets: OIDC only. GitHub: `id-token: write` + `azure/login` with the environment's Entra app (federated credential on `environment:<env>` for bundles, `environment:infra-<env>` for Terraform, infra/layers/00-bootstrap); Databricks CLI with `DATABRICKS_AUTH_TYPE=azure-cli`; Terraform `ARM_USE_OIDC=true`. Azure DevOps: service connections `sc-<prefix>-deploy-<env>` / `sc-<prefix>-tf-<env>` (workload identity federation), Databricks CLI inside `AzureCLI@2` with `useGlobalConfig: true`. No PATs, no client secrets, no `DATABRICKS_TOKEN`.
- CI logic in `ci/scripts/` only; YAML wires tools, identities and scripts. Scripts are shellcheck-clean, print what they do, and exit non-zero on the first failed step (lint.sh: after running every check).
- Tool versions pinned once in `ci/versions.env` (Databricks CLI, Terraform, tflint, checkov, uv, Python, Java); workflows, pipelines, the devcontainer and `justfile` read it. GitHub Actions pinned to major tags (Dependabot keeps them current).
- Least privilege: `permissions:` per workflow and job; cloud credentials only in jobs bound to an environment; pull requests from forks never reach a self-hosted runner or a cloud identity; prod and test environments need reviewers (configured in GitHub/Azure DevOps, documented in `ci/README.md`).
- Hosted runners for offline jobs; self-hosted runners/agents (labels and pool names from repository variables, `<<FILL_ME>>`) for Terraform plan/apply, bundle deploy and integration tests.
- Never auto-select a Databricks profile: local `just` recipes take a `profile` argument; CI uses environment identities only.
- Reuse, never duplicate: `ci/scripts/check_bundle_conformance.py`, `tests/bundles` (fake workspace, `bundle validate --strict`), `tests/sql_script.py`, the reference bundle and its seed job, `bundles/_shared/targets.yml` (test = integration target, prod `git.branch: main`), Terraform layer order and init/plan commands of infra/README.md.
- No company names, IDs or IPs; `<<FILL_ME>>` for organisation, team, pool and connection names.
- Every file complete; comments explain why; preview features flagged inline ([PREVIEW], [BETA], [STATUS UNCONFIRMED]); the recommended option implemented, the alternative documented.
- Line endings LF; files written with `newline="\n"`.

## Verified facts

Documentation and source check of 2026-12-07.

**GitHub Actions:** latest majors `actions/checkout@v7`, `actions/setup-java@v6`, `astral-sh/setup-uv@v10`, `azure/login@v3`, `hashicorp/setup-terraform@v4`, `actions/upload-artifact@v7`, `actions/download-artifact@v8`, `terraform-linters/setup-tflint@v6`, `actions/github-script@v9`; `databricks/setup-cli` has tags only (`v1.30.0` = CLI 1.30.0, input `version`). The Databricks page on its GitHub Actions says "This feature is in Public Preview" → [PREVIEW] on `databricks/setup-cli`; the alternative is the same `install.sh` at a version tag (used by Azure DevOps). Databricks' examples use `DATABRICKS_AUTH_TYPE: github-oidc` (Databricks token federation, the design's documented alternative).

**Databricks SDK auth (Go SDK source, used by the CLI):** `github-oidc-azure` requests one GitHub ID token at configuration and reuses it as the Entra client assertion on every refresh, so it does not outlive that token; `azure-cli` depends on the `az` session `azure/login` created from a short-lived federated token. Either way a single CLI call must not run for more than about an hour: the integration stage logs in again before each long job run and starts runs as separate steps. `github-oidc` / `azure-devops-oidc` (Databricks token federation) take an ID-token source and fetch a new token per refresh (documented alternative).

**Azure DevOps:** Databricks documents the CLI inside `AzureCLI@2` with `useGlobalConfig: true` ("Required. Ensures subprocesses spawned by `databricks bundle` commands can access the authenticated session"); each task authenticates independently. `addSpnToEnvironment: true` exposes `servicePrincipalId`, `idToken` (workload identity federation) and `tenantId` to the script (for Terraform `ARM_OIDC_TOKEN`). CLI install: `curl -fsSL https://raw.githubusercontent.com/databricks/setup-cli/<tag>/install.sh | sh`. Pipeline schema: `https://raw.githubusercontent.com/microsoft/azure-pipelines-vscode/<commit>/service-schema.json` (1.6 MB, draft-07) — downloaded at a pinned commit with a SHA-256 check, never committed.

**Versions on 2026-12-07:** Databricks CLI 1.30.0 (bundles require ≥ 1.30.0 < 2.0.0); Terraform current 1.17.3 (layers require ≥ 1.11.0 < 2.0.0); tflint 0.66.0; gitleaks 8.30.1; uv 0.11.5 locally (0.13.13 latest); PyPI: actionlint-py 1.7.12.25, shellcheck-py 0.11.0.1, yamllint 1.38.0, pre-commit 4.7.0, rust-just 1.59.0, checkov 3.4.14, databricks-sdk 0.172.0. delta-spark 4.4.1 requires `pyspark>=4.0.1,<=4.2.0` while the dev group locks pyspark 4.3.0: the Delta job overlays `--with pyspark==4.2.0 --with delta-spark==4.4.1`.

**Repository facts:** workspaces have `public_network_access_enabled = false` and state storage is firewalled: Terraform, bundle deploys and integration tests need self-hosted runners in a VNet peered to the environments (infra/README.md). Layer order per environment 10 → 20 → 30; layer 15 (`_global`) once after the first environment's layer 20; layer 00 is interactive, never CI. `backend.hcl` per environment + `-backend-config="key=<env>/<layer>.tfstate"`. Bundles: `bundles/reference` and `bundles/reference-sources` deploy to dev and test only; every other bundle to test and prod; prod refuses non-`main` branches (`git.branch`). `bundles/sales/orders` must equal a fresh template generation (keep its snippets).

## File structure

```text
ci/
  README.md                        # stages, identities, environments, runners, how to adopt one CI option
  versions.env                     # pinned tool versions (sourced by scripts, workflows, pipelines, devcontainer)
  bundle-paths.yml                 # registry: bundle folder -> trigger paths, deploy environments, integration flag
  scripts/
    lib.sh                         # shared bash helpers (log, die, require, repo_root)
    lint.sh                        # ruff, sqlfluff (+ dbt), yamllint, actionlint, shellcheck, pipeline schema
    test.sh                        # unit | bundles | delta | integration <stage>
    changed_bundles.py             # git diff -> bundle folders (json or lines), filter by deploy environment
    changed_layers.py              # git diff -> (layer, env) pairs in apply order
    bundle-validate.sh             # validate --strict -o json + conformance, per target
    bundle-deploy.sh               # validate + deploy one bundle to one target
    bundle-run.sh                  # run one bundle resource with parameters
    tf-check.sh                    # fmt -check, init -backend=false + validate, tflint, checkov
    tf-plan.sh                     # init with the environment backend, plan -out, plan text + summary
    tf-apply.sh                    # apply a saved plan
    check_ado_pipelines.py         # Azure Pipelines YAML against the pinned schema
    check_bundle_conformance.py    # (exists)
.github/
  workflows/ci.yml                 # PR + main: lint, tests, delta, bundles offline, terraform checks
  workflows/cd-bundles.yml         # main: deploy changed bundles to test -> integration -> approval -> prod
  workflows/terraform.yml          # PR: dev plan + comment; main: plan/apply dev -> test -> prod
  CODEOWNERS
  pull_request_template.md
  dependabot.yml
.azuredevops/
  pipelines/{ci,cd-bundles,terraform}.yml
  templates/{steps-tools,job-bundle-deploy,job-integration,job-tf-plan,job-tf-apply}.yml
  pull_request_template.md
tests/
  integration/
    conftest.py                    # skips unless INTEGRATION_TARGET is set (REQUIRE_INTEGRATION=1 fails instead)
    warehouse.py                   # SQL through the Statement Execution API on <env>-etl
    test_reference_e2e.py          # stage 1 (seed batch 1) and stage 2 (batch 2) table checks
    test_sql_examples.py           # Synapse examples 01, 04, 05, 07, 08 as SQL file tasks
  unit/test_changed_bundles.py, test_changed_layers.py, test_ci_scripts.py, test_reset_reference.py
  contract/test_ci.py              # registry coverage, workflows/pipelines rules, dev tooling
bundles/reference/resources/{reference_reset,sql_examples}.job.yml
src/jobs/reset_reference.py        # empties the landing folder and drops job-written tables (reference catalogs only)
migration/synapse/examples/sample_data.sql   # one sample data set for the local tests and the workspace job
justfile, .pre-commit-config.yaml, .yamllint.yml, .devcontainer/{devcontainer.json,post-create.sh}
```

## Tasks

### Task 1: Change detection — bundle registry, changed bundles and layers
**Files:** Create `ci/bundle-paths.yml`, `ci/scripts/changed_bundles.py`, `ci/scripts/changed_layers.py`, `tests/unit/test_changed_bundles.py`, `tests/unit/test_changed_layers.py`, `tests/contract/test_ci.py` (registry part); modify `templates/data-product/template/{{.product_name}}/ci-paths.snippet.tmpl` (names `ci/bundle-paths.yml`) and regenerate `bundles/sales/orders`.
**Interfaces (produced):**
- Registry: `bundles: {<folder>: {paths: [glob, ...], deploy: [test|prod, ...], integration: bool}}`; `**` matches any depth, `*` one segment.
- `changed_bundles.load_registry(path) -> dict[str, BundleEntry]`; `changed(files, registry, target=None) -> list[str]` (sorted; `target` keeps bundles that deploy there); `main(argv)`: `--base REF [--head REF]` (`git diff --name-only BASE...HEAD`) or `--files FILE` or `--all`; `--target`; `--format json|lines` (`[]` / empty when nothing changed).
- `changed_layers.changed(files) -> list[tuple[str, str]]` in apply order (`10`, `20`, `15` with env `_global`, `30`; envs dev, test, prod): `infra/modules/**` → every layer; `infra/layers/<L>/**` → L in every env that applies it; `infra/envs/<env>/<L>.tfvars` → (L, env); `infra/envs/<env>/{common.tfvars,backend.hcl}` → every layer of env; `infra/envs/_global/15-*` → (15, `_global`); layer 00 never. `main(argv)` with the same options plus `--env`.
- [ ] Tests first: globs (`**`, `*`, exact), `_shared` change triggers every bundle, `src/dataplatform/**` triggers the bundles that build the wheel, target filter excludes reference bundles from prod, empty diff → `[]`; layer rules above and ordering; contract: every folder with a `databricks.yml` under `bundles/` and `migration/` is registered, every registered folder exists, each entry's `paths` cover the bundle's own folder, `bundles/_shared/**`, and every path its `sync.paths`, `artifacts.*.path`, `include` and resource file paths reach outside the folder; deploy environments ⊆ {test, prod} → FAIL → implement → PASS.

### Task 2: CI scripts, lint configuration, script tests
**Files:** Create `ci/versions.env`, `ci/scripts/{lib.sh,lint.sh,test.sh,bundle-validate.sh,bundle-deploy.sh,bundle-run.sh,tf-check.sh,tf-plan.sh,tf-apply.sh}`, `.yamllint.yml`, `tests/unit/test_ci_scripts.py`; modify `pyproject.toml` (dev group: `yamllint`, `actionlint-py`, `shellcheck-py`, `databricks-sdk`, `pre-commit`, `rust-just`; `testpaths` unchanged), `tests/bundles/conftest.py` (`REQUIRE_DATABRICKS_CLI=1` fails instead of skipping), `tests/conftest.py` (`REQUIRE_DELTA=1` fails instead of skipping).
**Interfaces (produced):**
- `bundle-validate.sh <bundle-dir> <target>...` → per target `databricks bundle validate --strict -t T -o json` into a temp file and `python3 ci/scripts/check_bundle_conformance.py <file> --target T`.
- `bundle-deploy.sh <bundle-dir> <target>` → validate (as above) then `databricks bundle deploy -t T --auto-approve` (non-interactive; recreations are reviewed in the PR).
- `bundle-run.sh <bundle-dir> <target> <resource-key> [k=v ...]` → `databricks bundle run -t T <key> [--params k=v,...]`.
- `tf-check.sh` → `terraform fmt -check -recursive infra`; per layer `init -backend=false -input=false` + `validate`; `tflint --init && tflint --recursive`; `checkov --config-file .checkov.yaml` (versions from `ci/versions.env`).
- `tf-plan.sh <layer> <env>` → init `-reconfigure -backend-config=../../envs/<env>/backend.hcl -backend-config=key=<env>/<layer>.tfstate`, `plan -input=false -detailed-exitcode -out=tfplan -var-file=…/common.tfvars -var-file=…/<layer>.tfvars` (`_global`: its own backend and one var file), `terraform show -no-color tfplan > plan.txt`; prints `changes=true|false` (and appends it to `$GITHUB_OUTPUT` when set), the plan to `$GITHUB_STEP_SUMMARY` when set; exit 0 when the plan succeeded.
- `tf-apply.sh <layer> <env>` → same init, `apply -input=false tfplan`.
- `test.sh unit|bundles|delta|integration <stage>`; `lint.sh` runs every check and lists the failed ones.
- [ ] Tests first (`test_ci_scripts.py`, run with `bash` and stub `databricks` / `terraform` / `tflint` / `checkov` / `uv` executables first on `PATH` that record their arguments): usage errors exit 2; validate runs once per target and then the conformance check; a non-conforming bundle stops the deploy; deploy passes `--auto-approve`; run joins parameters; tf-plan builds the documented init/plan commands for a normal env and for `_global`, reports `changes=true` on exit code 2 and fails on 1; tf-apply applies the saved plan; lint.sh reports every failing check → FAIL → implement → PASS. `shellcheck` and `yamllint` pass on the new files.

### Task 3: Delta tests on CI and the s04 streaming test
**Files:** Modify `tests/unit/test_reconcile_wave.py` (Delta test of `write_results`), `tests/unit/test_scenario_s04.py` (late and clock-ahead readings through a local stream), `tests/conftest.py` (from Task 2).
- [ ] Tests first: `write_results` on Delta: a first run writes its rows, a retried run of the same `run_id`/wave replaces them, another run's rows stay (`delta` marker); s04: readings arriving after the watermark are dropped, a reading whose device clock runs ahead is removed by `CLOCK_RULE`, window counts per device as documented (local Spark streaming, `availableNow` over two file batches) → FAIL where behaviour is missing → implement → PASS. Run `ci/scripts/test.sh delta` once locally (Java + network for the Delta jars); if Windows cannot run classic local Spark with Delta, record it and rely on the Linux CI job.

### Task 4: Integration suite, reset and SQL example jobs
**Files:** Create `tests/integration/{conftest.py,warehouse.py,test_reference_e2e.py,test_sql_examples.py}`, `src/jobs/reset_reference.py`, `tests/unit/test_reset_reference.py`, `bundles/reference/resources/{reference_reset,sql_examples}.job.yml`, `migration/synapse/examples/sample_data.sql`; modify `bundles/reference/databricks.yml` (sync `../../migration/synapse/examples`; dev personal schema `sql_examples`), `infra/envs/{dev,test}/30-databricks-workspace.tfvars` (`reference.extra_schemas.sql_examples`), `tests/unit/test_synapse_examples.py` and `tests/sql_script.py` (local runs use `sample_data.sql`: `CREATE OR REPLACE TABLE … AS` → temporary view), `pyproject.toml` (marker `integration`), `tests/bundles/test_bundles.py` (new jobs).
**Interfaces (produced):**
- `reset_reference.py --catalog <env>_reference --landing-root <volume path> --tables <schema.table,...>`: refuses catalogs not ending in `_reference`; deletes the landing folder's files; drops the listed job-written tables. `reference_reset` job: `reset` task, then each reference pipeline with `full_refresh: true`.
- `sql_examples` job (SQL file tasks on `${var.warehouse_id}`, schema `sql_examples`): `setup` (`sample_data.sql`) → examples 01, 04, 05 (parameters `load_date`), 07, 08 as whole files. Settles [STATUS UNCONFIRMED] compound statements in a SQL file task and `EXECUTE IMMEDIATE … INTO`.
- `tests/integration`: `INTEGRATION_TARGET` (test), `INTEGRATION_CATALOG` (`test_reference`), `INTEGRATION_STAGE` (1 or 2); `warehouse.query(sql, params) -> list[dict]` via `WorkspaceClient().statement_execution` on the warehouse named `<target>-etl`; stage checks derived from the seed data (row counts per layer, corrected and deleted rows, SCD2 versions, the late-arriving outlet replacing its inferred member, gold totals, metric view query, backfill windows, MERGE idempotence of `s05_merge`); SQL example checks (01 table clustered `AUTO`, 04 MERGE result, 05 log row and the rejected date logged as failed, 07 counts and the empty-table signal, 08 keys and Unknown member).
- `test.sh integration reset|e2e-1|e2e-2|sql-examples` = `bundle-run.sh bundles/reference test <job> …` then `pytest tests/integration -m integration` for that stage.
- [ ] Tests first: `reset_reference` unit tests (catalog guard, paths, statements via `RecordingSession`-style fake); bundle tests for the two jobs (validate, conformance, SQL task parameters = file markers); local Synapse example tests still pass on `sample_data.sql`; integration tests skip cleanly without `INTEGRATION_TARGET` → FAIL → implement → PASS. The integration suite itself is not executed here (no workspace profile is chosen for it); Phase 8 and the first CD run execute it.

### Task 5: GitHub Actions option
**Files:** Create `.github/workflows/{ci,cd-bundles,terraform}.yml`, `.github/{CODEOWNERS,pull_request_template.md,dependabot.yml}`; extend `tests/contract/test_ci.py`.
- [ ] `ci.yml` (pull_request, push main): jobs `lint`, `tests` (unit/contract/DQ, Java 21), `delta`, `bundles` (CLI from `ci/versions.env`, `REQUIRE_DATABRICKS_CLI=1`), `terraform-checks` (when `infra/**` changed), `changes` (outputs bundles/layers for information); hosted runners; `permissions: contents: read`.
- [ ] `cd-bundles.yml` (push main; `workflow_dispatch` with `all` and `environment` — `dev` deploys the selected bundles to the shared dev workspace with the dev deploy SP, design §8.4 "Dev"): `changes` → `deploy-test` (matrix of `changed_bundles --target test`, environment `test`, self-hosted) → `integration` (when the reference bundle or its paths changed: reset, e2e-1, e2e-2, sql-examples, each after a fresh `azure/login`) → `deploy-prod` (matrix `--target prod`, environment `prod`, needs integration success or skip); `concurrency` per environment, no cancel-in-progress.
- [ ] `terraform.yml`: PR (same-repository only) → `changed_layers --env dev` plans on self-hosted, environment `infra-dev`, plan text as PR comment (`pull-requests: write` only there); main → per environment in order plan → upload plan → apply job bound to `infra-<env>` (approval for test/prod) → next environment.
- [ ] Contract tests: actionlint passes; every `run:` calls `ci/scripts/` or a one-line setup; every referenced script exists; environments used ⊆ {dev, test, prod, infra-dev, infra-test, infra-prod} and match the Terraform subjects; `id-token: write` only in jobs with an environment; self-hosted jobs never run for fork PRs; tool versions come from `ci/versions.env`; `uses:` actions are in the allowed list at the verified majors → FAIL → implement → PASS.

### Task 6: Azure DevOps option
**Files:** Create `.azuredevops/pipelines/{ci,cd-bundles,terraform}.yml`, `.azuredevops/templates/{steps-tools,job-bundle-deploy,job-integration,job-tf-plan,job-tf-apply}.yml`, `.azuredevops/pull_request_template.md`, `ci/scripts/check_ado_pipelines.py`; extend `tests/contract/test_ci.py`.
- [ ] Same stages as Task 5: hosted pool for offline jobs, agent pool `<<FILL_ME>>` (variable) for cloud jobs; deployment jobs bound to environments `test`, `prod`, `infra-<env>` (approvals and checks configured on the environments); Databricks and Terraform steps inside `AzureCLI@2` (`useGlobalConfig: true`; Terraform with `addSpnToEnvironment: true` → `ARM_USE_OIDC`, `ARM_OIDC_TOKEN=$idToken`, `ARM_CLIENT_ID`, `ARM_TENANT_ID`); change detection against the PR target branch, `HEAD~1` on main (parameter `all` for a full run).
- [ ] `check_ado_pipelines.py`: downloads the pinned schema into `.cache/` (gitignored), checks its SHA-256, validates every `.azuredevops/**/*.yml` (jsonschema), checks template references resolve; contract tests run it (`REQUIRE_ADO_SCHEMA=1` in CI fails instead of skipping offline) and check service connection names follow `sc-<prefix>-{tf,deploy}-<env>` → FAIL → implement → PASS.

### Task 7: Developer tooling
**Files:** Create `justfile`, `.pre-commit-config.yaml`, `.devcontainer/{devcontainer.json,post-create.sh}`, `ci/README.md`; extend `tests/contract/test_ci.py`; modify `PROGRESS.md` ("How to verify").
- [ ] `justfile` recipes `setup`, `lint`, `test`, `validate <bundle> [target]`, `deploy <bundle> <profile>` (dev only), `new-product <profile>`, `tf-plan <layer> <env>`, `integration <stage>`; Windows (PowerShell) and Linux shells. Pre-commit: ruff, ruff-format, sqlfluff, yamllint, actionlint, shellcheck (local hooks through `uv run`), terraform fmt, tflint, checkov, gitleaks. Devcontainer: Python 3.12, Java 21, Terraform, Azure CLI, uv, Databricks CLI, tflint, just at `ci/versions.env` versions. `ci/README.md`: stages, identities and federated subjects, GitHub environments / ADO environments and approvals, runner requirements, how to choose one option and delete the other, what is not automated (Lakebridge commands, the Synapse end-to-end reconciliation).
- [ ] `ci/README.md` also states the branching model (trunk-based, protected `main`, releases are promotions of a `main` commit, hotfix branches use the same pipelines) and that `docs.yml` (MkDocs) arrives with Phase 7.
- [ ] Contract tests: `just --summary` lists the recipes; `pre-commit validate-config` passes; devcontainer JSON parses and uses `ci/versions.env` → FAIL → implement → PASS.

### Task 8: Gates, review, finish
- [ ] `ci/scripts/lint.sh`; `ci/scripts/test.sh unit`; `ci/scripts/test.sh bundles` (CLI 1.30); `ci/scripts/test.sh delta` where the platform allows; Terraform checks unchanged (`terraform fmt -check -recursive infra`).
- [ ] Independent reviews (requesting-code-review): code and scripts; CI security (identities, permissions, fork PRs, runners). Fix findings (receiving-code-review), PROGRESS.md (Phase 6 rows, decisions, follow-ups), ask the user before committing, Phase 6 summary.

## Verification commands

```bash
uv sync
bash ci/scripts/lint.sh
bash ci/scripts/test.sh unit
DATABRICKS_CLI=<cli 1.30.0> bash ci/scripts/test.sh bundles
bash ci/scripts/test.sh delta          # Linux/macOS with Java; downloads the Delta jars
python3 ci/scripts/changed_bundles.py --base origin/main --format lines
```
