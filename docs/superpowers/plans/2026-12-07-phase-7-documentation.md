# Phase 7 — Documentation Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** The documentation of design §9 and the `docs/` tree of §2: an MkDocs Material site (`mkdocs.yml`) with the 15-minute quickstart (also the root `README.md`), architecture pages with Mermaid diagrams, every decision guide of §9, the how-tos, one pattern page per reference scenario, the migration guides in the nav, governance, operations and standards pages, the production-readiness checklist, troubleshooting, FAQ and the reference section (configuration reference covering every variable, glossary, feature-status register), built with `mkdocs build --strict` in CI (`docs.yml`, publish optional).

**Architecture:** One source of truth per topic. The READMEs next to the code stay where they are and are rendered into the site by an MkDocs hook (`docs/hooks/repository.py`), which also turns repository-relative links (`../../migration/adf/README.md`, as the Phase 5 pages already use) into site links when the target is a page, into repository URLs (`extra.repository.file_url`) or code spans otherwise, and fails the build when a target does not exist: links work both when browsing the repository and on the site, and `--strict` checks every one. The configuration reference is generated from the files that define the settings (`variables.tf`, `bundles/_shared/variables.yml`, the config JSON schemas, the template schema, `ci/versions.env`, the CI settings) by `ci/scripts/config_reference.py`, and `lint.sh` fails when the committed page is stale. Everything else is written by hand against the repository, with contract tests for the structure the design requires (required pages, decision trees, use when / avoid when, steps, the register covering every status flag).

**Tech Stack:** MkDocs 1.6.1, Material for MkDocs 9.8, pymdown-extensions (superfences + Mermaid, admonitions, tabs), python-hcl2, pytest, GitHub Actions (`docs.yml`, GitHub Pages optional), Azure Pipelines (docs job).

## Global Constraints

- `mkdocs build --strict` passes with every validation at `warn`: nav (`omitted_files`, `not_found`, `absolute_links`), links (`not_found`, `anchors`, `absolute_links`, `unrecognized_links`). Every page is in the nav; `docs/superpowers/` (specs, plans) is excluded from the site (`exclude_docs`).
- MkDocs `>=1.6.1,<2` and Material `>=9.8,<10`: MkDocs 2.0 drops plugins and YAML configuration and Material does not support it; Material is in maintenance mode (critical fixes until 2027-05-05). Zensical is the documented successor (reads `mkdocs.yml`), not used: 0.x.
- Current names and APIs only: Declarative Automation Bundles (`databricks bundle …`), Lakeflow Spark Declarative Pipelines (`from pyspark import pipelines as dp`), `AUTO CDC`, Unity Catalog, serverless, `CLUSTER BY AUTO`. No DBFS mounts, Hive metastore, `import dlt`, `APPLY CHANGES`, `/Workspace/Shared`; legacy names appear only in "replaced by" mappings.
- Docs describe what the repository does and link to it; claims that rest on Databricks or Microsoft documentation carry the repository's flags ([PREVIEW], [PUBLIC PREVIEW], [BETA], [STATUS UNCONFIRMED]) and a row in `docs/reference/feature-status.md` with a check date and a link.
- One source of truth: no README content copied into `docs/`; the hook renders them. A docs page links to repository files with repository-relative paths.
- Recommended option first, alternative documented: every decision guide has a decision tree, a comparison table (Option, Use when, Avoid when, Status) and "In this template".
- Commands in docs never pick a Databricks profile: `--profile <your-profile>` / `just … <profile>`; no secrets, no company names, IDs or IPs (`<<FILL_ME>>`).
- Markdown wraps at 100 characters like the existing pages; files LF; Mermaid in ```` ```mermaid ```` fences.
- Reuse, never duplicate: `ci/scripts/lib.sh` conventions for the new script, `tests/contract` for structure tests, the justfile for the local commands, the existing CI jobs' setup (pinned SHAs, `install-tools.sh`, `export-versions.sh`, hosted runners for offline work).

## Verified facts

Documentation and package check of 2026-12-07.

**Site tooling:** MkDocs 1.6.1 (2024-08-30) is the newest 1.x release; the MkDocs 2.0 pre-release is a rewrite without a plugin system, with TOML configuration and a new theming system (Material's blog, 2026-02-18). Material for MkDocs 9.8.2 (2026-11-19) is in maintenance mode: no new features, critical bugs and security issues fixed until 2027-05-05, existing sites keep working; its maintainers moved to Zensical (0.1.5, 2026-12-02), which reads `mkdocs.yml` and supports `exclude_docs` and `not_in_nav`. pymdown-extensions 13.1.2; python-hcl2 8.2.0.

**MkDocs 1.6 API (read in the 1.6.1 wheel):** `hooks:` (Python files with event functions); `File.generated(config, src_uri, abs_src_path=…)` adds a page backed by a file outside `docs_dir`; `exclude_docs`, `not_in_nav`; `validation.nav.{omitted_files,not_found,absolute_links}` and `validation.links.{not_found,absolute_links,unrecognized_links,anchors}` with defaults `info`, `warn`, `info` / `warn`, `info`, `info`, `info`: anchors, omitted pages and unrecognized links only fail `--strict` when set to `warn`.

**Repository facts:** there is no root `README.md`. `docs/migration/` holds `adf-mapping.md`, `synapse-mapping.md`, `phased-approach.md`, `reconciliation.md` with 40+ repository-relative links (`../../migration/…`, `../../bundles/…`, `../../src/…`): without the hook `--strict` fails on all of them. The scenario READMEs `src/pipelines/s01…s08/README.md` already have "Use when" / "Avoid when"; s09 (backfill: `src/jobs/backfill_driver.py`, job `reference_s09_backfill`) and s10 (shared library: `src/dataplatform/README.md`) have no scenario README. 22 READMEs in total. Status flags: 41 markers ([PREVIEW] 14, [PUBLIC PREVIEW] 10, [BETA] 5, [STATUS UNCONFIRMED] 12). Settings: 82 Terraform layer variables (00: 13, 10: 18, 15: 3, 20: 20, 30: 28; heredoc descriptions in 00 and 30), 23 bundle variables, config schemas in `src/config/schemas/`, the template schema, `ci/versions.env`, GitHub `vars.*`, `.azuredevops/templates/variables.yml`. Design §10 is the register's starting point, §11 the values to fill in.

## File structure

```text
README.md                              # what the template is, layout, quickstart (same as docs/index.md), links
mkdocs.yml                             # Material, nav, Mermaid, validation at warn, hooks, repository pages
docs/
  hooks/repository.py                  # repository READMEs as pages; repository links -> site or repo URL; missing target fails
  index.md                             # quickstart (15 min)
  architecture/{overview,environments,networking,unity-catalog,medallion,cicd}.md
  decisions/{index,orchestration,dataset-types,ingestion,change-data,compute,triggers,table-layout,terraform-vs-bundles,metadata-driven,catalog-strategy}.md
  how-to/{index,add-source,add-table,add-environment,add-domain,onboard-users,run-backfill,migrate-adf-pipeline,migrate-synapse-procedure,adopt-existing-job}.md
  patterns/{index,s09-backfill,s10-shared-library}.md   # s01–s08: the scenario READMEs, rendered by the hook
  migration/index.md                   # + the four Phase 5 pages; migration READMEs rendered by the hook
  governance/{index,naming,access-model,tagging-classification,lineage}.md
  operations/{index,observability,cost-controls,runbooks}.md
  standards/{index,coding,data-quality,documentation,pull-requests,production-readiness}.md
  reference/{configuration,feature-status,glossary}.md  # configuration.md is generated
  troubleshooting.md
  faq.md
ci/scripts/
  docs.sh                              # mkdocs build --strict (CI and `just docs`)
  config_reference.py                  # writes / checks docs/reference/configuration.md
.github/workflows/docs.yml             # build on every PR and main; GitHub Pages publish when vars.DOCS_PUBLISH == 'true'
.azuredevops/pipelines/ci.yml          # + docs job
tests/
  unit/test_docs_hook.py
  unit/test_config_reference.py
  contract/test_docs.py                # strict build, required pages, structure, register, quickstart, READMEs mapped
```

## Tasks

### Task 1: Site skeleton, repository hook, build gate
**Files:** Create `mkdocs.yml`, `docs/hooks/repository.py`, `docs/index.md` (heading and quickstart outline, completed in Task 5), `ci/scripts/docs.sh`, `tests/unit/test_docs_hook.py`, `tests/contract/test_docs.py`; modify `pyproject.toml` (group `docs` = `mkdocs>=1.6.1,<2`, `mkdocs-material>=9.8,<10`; `dev` includes it), `uv.lock`, `justfile` (`docs`, `docs-serve`), `.gitignore` (`site/`), `PROGRESS.md` (Phase 6 committed, Phase 7 in progress).
**Interfaces (produced):**
- `mkdocs.yml`: `docs_dir: docs`, `exclude_docs: superpowers/` and `hooks/`, `hooks: [docs/hooks/repository.py]`, theme `material` (navigation tabs/sections/indexes, search, code copy, light/dark palette), `markdown_extensions`: `admonition`, `attr_list`, `md_in_html`, `tables`, `toc` (permalink), `pymdownx.details`, `pymdownx.superfences` (custom fence `mermaid`), `pymdownx.tabbed` (alternate style), `pymdownx.tasklist`, `pymdownx.highlight`, `pymdownx.inlinehilite`; `validation` all `warn`; `extra.repository.file_url` (empty by default: repository links render as code spans; e.g. `https://github.com/<org>/<repo>/blob/main/{path}`) and `extra.repository.pages` (`<site path>: <repository path>`).
- `repository.py`: `rewrite_links(markdown, *, page_repo_path, page_src_uri, site_pages, repo_pages, file_url, exists) -> str` (pure; raises `LinkError(page, target)`); MkDocs events `on_config` (reads `extra.repository`), `on_files` (adds each repository page with `File.generated(..., abs_src_path=...)`, fails on a missing file or a clash with a docs page), `on_page_markdown` (calls `rewrite_links` with the page's repository path).
- Link rules: absolute URLs, `mailto:`, in-page anchors and links inside fenced or inline code are left alone; a relative target is resolved against the page's repository location (`docs/<src_uri>` or its repository path); a target outside the repository raises; a built page (docs page or repository page) becomes a link relative to the current page's site path, anchor kept; any other existing file or folder becomes `file_url.format(path=…)` or, without `file_url`, the link text followed by the path as a code span; a missing target raises.
- `docs.sh [--serve]`: `uv run --frozen --only-group docs mkdocs build --strict --site-dir "${SITE_DIR:-$CI_TMP/site}"` (`--serve`: `mkdocs serve --strict`).
- [ ] Tests first: hook unit tests for each link rule (docs page to docs page unchanged; repository page to repository page and to a docs page rewritten; file and folder targets with and without `file_url`; anchors; images; code blocks and inline code untouched; missing target and a path escaping the repository raise with page and target in the message; excluded `docs/superpowers/` files treated as repository files); contract test `test_the_site_builds_strict` runs `mkdocs build --strict` into `tmp_path` (fails, then passes with the skeleton: index, the four migration pages in the nav).

### Task 2: CI docs gate
**Files:** Create `.github/workflows/docs.yml`; modify `.azuredevops/pipelines/ci.yml` (job `docs`), `tests/contract/test_ci.py` (`ALLOWED_ACTIONS` + docs workflow tests), `ci/README.md` (stage table "Docs"; "Not automated" loses the docs bullet; GitHub Pages and Azure DevOps publishing notes), `ci/bundle-paths.yml` only if a registry check requires it (docs paths trigger no bundle).
**Interfaces (produced):**
- `docs.yml`: on `pull_request` (main), `push` (main), `workflow_dispatch`; `permissions: contents: read`; job `build` on `ubuntu-latest`: checkout (pinned SHA, `persist-credentials: false`), `export-versions.sh`, setup-uv (pinned, `require-checksums`), `bash ci/scripts/docs.sh` with `SITE_DIR`, uploads the site with `actions/upload-pages-artifact` only when publishing; job `publish` (main, `vars.DOCS_PUBLISH == 'true'`) with `pages: write`, `id-token: write`, environment `github-pages`, `actions/deploy-pages`. Both new actions pinned to SHAs verified with `git ls-remote` and their action.yml read at that commit.
- Azure DevOps `ci.yml`: job `docs` (hosted, `steps-tools.yml` with `tools: [uv]`, `bash ci/scripts/docs.sh`); publishing not automated (alternatives in ci/README.md: Azure Static Web Apps, a storage static website behind the VNet).
- [ ] Tests first (contract): docs.yml calls `ci/scripts/docs.sh`, only hosted runners, `contents: read` at the top, `pages`/`id-token` only in `publish`, `publish` gated on main and `vars.DOCS_PUBLISH`, actions in `ALLOWED_ACTIONS` at SHAs; the Azure DevOps `docs` job exists and calls the script; existing checks (one-line script steps, timeouts, pinned actions) cover the new files → FAIL → implement → PASS; actionlint and the Azure Pipelines schema pass.

### Task 3: Generated configuration reference
**Files:** Create `ci/scripts/config_reference.py`, `tests/unit/test_config_reference.py`, `docs/reference/configuration.md` (generated); modify `ci/scripts/lint.sh` (check "configuration reference": `--check`), `pyproject.toml` (dev group `python-hcl2>=8.2`), `uv.lock`, `mkdocs.yml` (nav).
**Interfaces (produced):**
- `terraform_variables(path) -> list[Variable]` (`name`, `type` as written, `required` = no default, `default` as text, `description`; heredoc descriptions; `sensitive`), `bundle_variables(path)`, `template_properties(path)`, `schema_properties(path) -> list[Property]` (dotted path, type, required, description, nested to the leaves), `tool_versions(path)` (key, value, the comment above it), `ci_settings(repo)` (GitHub `vars.<NAME>` found in `.github/workflows/*.yml` with the jobs using them; Azure DevOps `templates/variables.yml` keys with their comments), `fill_me(repo) -> dict[str, int]` (`<<FILL_ME>>` count per tracked file, design §11), `render(repo) -> str` (sections in that order, rows sorted as in the source files), `main(argv)`: `--write` | `--check` (exit 1 with a unified diff when stale).
- [ ] Tests first: parsing of a sample `variables.tf` (string, object with `optional()`, heredoc description, no default, sensitive), a JSON schema with nested objects and arrays, a versions file with comments; `render` is stable; `--check` passes on the committed page and fails with a diff after a variable is added (temporary repository copy); contract: every variable of every layer and every bundle variable appears in the page → FAIL → implement → PASS.

### Task 4: Feature-status register, glossary, troubleshooting, FAQ
**Files:** Create `docs/reference/feature-status.md`, `docs/reference/glossary.md`, `docs/troubleshooting.md`, `docs/faq.md`; extend `tests/contract/test_docs.py`; modify `mkdocs.yml`.
**Interfaces (produced):** register table `| Area | Feature | Status | Used in | Checked | Source |` (Checked `YYYY-MM-DD`, Source an `https://` link to the official page; Used in = repository paths), starting from design §10 and every flagged file; glossary of the terms the docs use (bundle, target, data product, domain, layer, medallion, ST, MV, AUTO CDC, SCD, wave, …); troubleshooting entries as `### Symptom` + cause + fix (CLI older than 1.30, bash < 4.4, Windows without `HADOOP_HOME`, private workspace unreachable from a hosted runner, approval timed out / `incomplete` failed, re-run of main refused, destructive deployment refused, stale configuration reference, `bundle validate` conformance errors).
- [ ] Tests first: every file outside `docs/superpowers/` with a status flag appears in "Used in"; every row has a status, a date and an `https://` source; the troubleshooting page names each script error message it explains as written in `ci/scripts` (the message strings are read from the scripts) → FAIL → write → PASS; strict build.

### Task 5: README, quickstart, architecture
**Files:** Create `README.md`, `docs/architecture/{overview,environments,networking,unity-catalog,medallion,cicd}.md`; complete `docs/index.md`; extend `tests/contract/test_docs.py`; modify `mkdocs.yml`.
- [ ] Quickstart (15 min, identical `## Quickstart` section in `README.md` and `docs/index.md`): prerequisites (uv, Git Bash on Windows, Databricks CLI ≥ 1.30, Terraform for infra work), `uv sync`, `uv run just --summary`, `bash ci/scripts/lint.sh`, `bash ci/scripts/test.sh unit`, offline `just validate bundles/reference`, then deploying the reference bundle to your dev target with a profile you choose, and the next pages to read. Architecture pages with Mermaid: overview (repository layout and owners, Terraform layers vs bundles), environments (dev/test/prod workspaces, targets, identities), networking (VNet injection, private endpoints, NCC, self-hosted runners), Unity Catalog (catalogs per environment and domain, schemas, volumes, grants: infra layer 30), medallion (bronze/silver/gold of the reference scenarios), CI/CD (stages, change detection, approvals: summarises ci/README.md and links to it).
- [ ] Tests first: the quickstart sections are identical; every command in them names an existing `ci/scripts` file or justfile recipe; each architecture page has a Mermaid block → FAIL → write → PASS; strict build.

### Task 6: Decision guides
**Files:** Create `docs/decisions/{index,orchestration,dataset-types,ingestion,change-data,compute,triggers,table-layout,terraform-vs-bundles,metadata-driven,catalog-strategy}.md`; extend `tests/contract/test_docs.py`; modify `mkdocs.yml`.
- [ ] One guide per §9 item: pipeline vs job vs dbt; streaming table vs materialized view vs view vs temporary view vs Delta table; Lakeflow Connect vs Federation vs Auto Loader vs JDBC vs ADF (SAP path included); AUTO CDC vs MERGE, SCD1 vs SCD2, feed vs snapshot; serverless vs classic vs all-purpose, warehouse type and size; triggered vs continuous, schedule vs file arrival vs table update; liquid clustering (AUTO) vs partitioning, managed vs external; Terraform vs bundles (design §4.3); metadata-driven vs per-source; catalog and schema strategy (design §8.1, option A recommended). Each: the question, a Mermaid decision tree, the comparison table, "In this template" (links to the code and bundles that implement the recommendation), status flags.
- [ ] Tests first: all eleven pages exist; each guide has a Mermaid block, a table with the columns Option / Use when / Avoid when / Status and an "In this template" section with at least one repository link → FAIL → write → PASS; strict build.

### Task 7: How-to guides
**Files:** Create `docs/how-to/{index,add-source,add-table,add-environment,add-domain,onboard-users,run-backfill,migrate-adf-pipeline,migrate-synapse-procedure,adopt-existing-job}.md`; extend `tests/contract/test_docs.py`; modify `mkdocs.yml`.
- [ ] Each how-to: when to use it, prerequisites, numbered steps with the exact files to change and commands (`just new-product <domain> <profile>`, `ci/bundle-paths.yml` entry, tfvars of layer 30 for catalogs and grants, `src/config/sources/*.yml` for a metadata-driven source, `databricks bundle deployment bind` for adopting a job, `reference_s09_backfill` parameters, the Phase 5 mapping guides for ADF and Synapse), and how to verify. Add environment covers infra/envs/<env>, layer order, backends, federated credentials, targets and the CI environments.
- [ ] Tests first: all ten pages exist; each has `## Steps` with an ordered list and `## Verify`; every repository path and justfile recipe they name exists → FAIL → write → PASS; strict build.

### Task 8: Patterns, migration and repository pages
**Files:** Create `docs/patterns/{index,s09-backfill,s10-shared-library}.md`, `docs/migration/index.md`; modify `mkdocs.yml` (`extra.repository.pages` for every README and the cutover checklist and runbook template; nav for patterns, migration and a "Repository" section), `PROGRESS.md` (Phase 7 follow-up "migration nav" done); extend `tests/contract/test_docs.py`.
- [ ] Patterns: s01–s08 are their READMEs (`patterns/s01-files.md` ← `src/pipelines/s01_files_autoloader/README.md`, …); s09 (date-range backfill job, selective full refresh, recovery) and s10 (the `dataplatform` wheel built with uv, Poetry as alternative) are written with Use when / Avoid when; the index is a table of the ten scenarios with their primary implementation and fallback (design §6.2). Migration: an index page (phases, where each guide fits, the toolkit READMEs), the four Phase 5 pages, and the migration READMEs as pages.
- [ ] Tests first: every pattern page (written or rendered) has "Use when" and "Avoid when"; every `README.md` in the repository is a repository page, and so are `migration/cutover/checklist.md` and `runbook-template.md` → FAIL → map/write → PASS; strict build.

### Task 9: Governance, operations, standards
**Files:** Create `docs/governance/{index,naming,access-model,tagging-classification,lineage}.md`, `docs/operations/{index,observability,cost-controls,runbooks}.md`, `docs/standards/{index,coding,data-quality,documentation,pull-requests,production-readiness}.md`; extend `tests/contract/test_docs.py`; modify `mkdocs.yml`.
- [ ] Governance: naming (catalogs, schemas, tables, resources, the Terraform naming module and bundle variables), access model (groups, service principals, grants from layer 30, run-as, ci_reads/deploy_access), tagging and classification (mandatory tags, data classification, tag policies), lineage (Unity Catalog lineage, system tables). Operations: observability (`bundles/platform-observability`, system tables, DQ results, alerts; flagged sources), cost controls (serverless, performance target, usage policies flag, budgets, warehouse sizing), runbooks (failed job, pipeline full refresh, backfill, reconciliation failure, deployment rollback, approval timeout). Standards: coding (ruff, sqlfluff, tests per layer, library vs product code), data quality (expectations warn/drop/fail, YAML rule sets, quarantine), documentation (where docs live, READMEs as pages, flags and register), pull requests (template, CODEOWNERS, checks), production readiness (checklist `- [ ]`).
- [ ] Tests first: all fifteen pages exist; production readiness is a task list; each governance and operations page links to the repository code it describes → FAIL → write → PASS; strict build.

### Task 10: Gates, review, finish
- [ ] `ci/scripts/docs.sh` (strict build); `ci/scripts/lint.sh` (includes the configuration reference check); `ci/scripts/test.sh unit`; `ci/scripts/test.sh bundles` only if bundle files changed.
- [ ] Independent reviews (requesting-code-review): documentation accuracy against the repository (commands, paths, behaviour, current Databricks names, flags) and the hook and generator code. Fix findings (receiving-code-review), PROGRESS.md (Phase 7 rows, decisions, Phase 8 follow-ups), ask the user before committing, Phase 7 summary.

## Verification commands

```bash
uv sync
bash ci/scripts/docs.sh                       # mkdocs build --strict
uv run --frozen python ci/scripts/config_reference.py --check
bash ci/scripts/lint.sh
bash ci/scripts/test.sh unit
uv run just docs-serve                        # local preview on http://127.0.0.1:8000
```
