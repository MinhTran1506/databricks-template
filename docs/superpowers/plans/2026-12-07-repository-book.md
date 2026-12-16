# Repository Book Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan
> task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. This file is also the resume point:
> tick a task's boxes as soon as its chapter is saved and its gates pass (PROGRESS.md is not updated
> for the book, as the user asked).

**Goal:** A book-style guide to the repository in `docs/book/` (one Markdown file per chapter plus
`index.md`), in the MkDocs navigation, that lets a new data or platform engineer build, deploy,
extend and troubleshoot the repository without asking.

**Architecture:** Seventeen chapter files that build on each other (outline approved 2026-12-07),
each opening with "What you'll learn" and closing with "Key takeaways", linking the existing
`docs/` pages and READMEs for depth instead of repeating them. A contract test in
`tests/contract/test_docs.py` keeps the structure; the strict MkDocs build keeps the links.

**Tech Stack:** MkDocs 1.6 + Material 9.8 (strict), Mermaid through `pymdownx.superfences`,
`docs/hooks/repository.py` (repository links), pytest contract tests.

## Global Constraints

- Audience: data and platform engineers who know SQL and Python and may be new to Databricks,
  Unity Catalog, Declarative Automation Bundles, Terraform and uv. Plain English, friendly and
  professional, second person; jargon explained at its first use (and in the glossary appendix).
- Describe only what is in the repository: real paths, names, variables and commands. Something
  documented but not built is labelled **documented only**; something built that never ran against
  a workspace is labelled **built, not yet run** (PROGRESS.md "First CD run").
- Explain each design choice: the alternatives, the trade-offs, when to choose differently, based on
  current Databricks, Microsoft Learn, Terraform and uv documentation. Unsure of a status: say so.
- Code excerpts are short (about 25 lines at most), copied from the file as it is, with the path
  named above the block and the important lines explained below it.
- Status flags only as the repository writes them (`[PUBLIC PREVIEW]`, `[BETA]`, `[PREVIEW]`,
  `[EXPERIMENTAL]`, `[STATUS UNCONFIRMED]`), each taken from or rechecked against
  `docs/reference/feature-status.md`; a chapter that carries one is added to the "Used in" column of
  that row (`test_every_flagged_file_is_in_the_register`).
- Links: a docs page by its docs-relative path (`../architecture/overview.md`); a README page by its
  repository path (`../../bundles/README.md`); a code file by its repository-relative path
  (`../../bundles/_shared/targets.yml`). Heading anchors in Git-host style (lowercase, hyphens).
- Never write the word "just" followed by a lowercase word unless it is a recipe of `justfile`
  (`test_commands_in_the_docs_exist` reads it as one); every `ci/scripts/<file>` named exists.
- Commands use `--profile <your-profile>`; no company names, IDs, hosts or IPs (`<<FILL_ME>>`).
- A conflict between an existing page and the code: an admonition in the chapter
  (`!!! note "The code differs from ..."`) and a line in "Issues found while writing" below.
- Pitfalls as `!!! warning "Pitfall"` admonitions; diagrams as ```` ```mermaid ```` blocks.
- Chapter heading: `# Chapter N: <title>` for 01-15; `# Introduction` and `# Appendices` for 00 and
  16. The first `##` is `What you'll learn`, the last `##` is `Key takeaways`.
- Gates after every chapter: `bash ci/scripts/docs.sh` (strict build) and
  `uv run --frozen pytest tests/contract/test_docs.py -q -p no:cacheprovider`, both from the
  repository root. Commit only when the user asks.

---

### Task 0: Book skeleton and structure test

**Files:**
- Create: `docs/book/index.md`
- Modify: `mkdocs.yml` (nav section `Book` after `Home`), `tests/contract/test_docs.py`

- [x] **Step 1: Write the failing test** (append to `tests/contract/test_docs.py`, section "book")

```python
# --- book ----------------------------------------------------------------------------------------

# The chapters of the book (docs/book/), in reading order. A chapter is added here when it is written.
BOOK = ["00-introduction"]


def test_the_book_index_links_every_chapter_in_order():
    index = page_text("book/index.md")
    positions = [index.find(f"]({chapter}.md)") for chapter in BOOK]
    assert -1 not in positions, "docs/book/index.md links every chapter"
    assert positions == sorted(positions), "in reading order"


@pytest.mark.parametrize("chapter", BOOK)
def test_book_chapters_open_with_goals_and_close_with_takeaways(chapter):
    headings = re.findall(r"^## (.+)$", page_text(f"book/{chapter}.md"), re.MULTILINE)
    assert headings[0] == "What you'll learn", chapter
    assert headings[-1] == "Key takeaways", chapter
```

- [x] **Step 2: Run it, expect FAIL** (`docs/book/index.md` does not exist)
- [x] **Step 3: Create `docs/book/index.md`** (table of contents of all seventeen chapters, how to
  read the book; chapters not yet written are listed without links) and the nav section with the
  index and each written chapter.
- [x] **Step 4: Gates** after the introduction is written (Task 1).

### Tasks 1-17: one chapter each

For every chapter task:

- [ ] Add the chapter to `BOOK` and to the nav; run the book tests: FAIL (no file).
- [ ] Read the files listed for the chapter (and the docs pages it links) before writing.
- [ ] Recheck on Microsoft Learn any status the chapter states that the register does not hold.
- [ ] Write the chapter in one go and save it; link it from `docs/book/index.md`.
- [ ] Add flagged chapters to the register's "Used in"; run both gates: PASS.
- [ ] Tick the task below and add repository issues to "Issues found while writing".

| Task | File | Content (approved outline) | Diagrams | Read first |
|---|---|---|---|---|
| [x] 1 | `00-introduction.md` | migration context ADF + Synapse to Azure Databricks on UC; what the template provides and leaves out; reading paths; conventions; built vs not yet run | estate before and after | design spec §1, README.md, docs/index.md, migration/README.md, PROGRESS.md |
| [x] 2 | `01-big-picture.md` | four parts and owners, Terraform-or-bundles rule; dev/test/prod, one metastore per region, `<env>_<domain>`, bindings; three SP kinds; lifecycle commit to Power BI | architecture; environments + metastore; lifecycle sequence | docs/architecture/*.md, bundles/_shared/targets.yml, infra/README.md |
| [x] 3 | `02-repository-tour.md` | folders, owners, CODEOWNERS; why the layout; the six bundle roots; where values live | folder map with owners and deploy targets | design §2.1, .github/CODEOWNERS, bundles/*/databricks.yml, ci/bundle-paths.yml |
| [x] 4 | `03-foundations.md` | UC objects used; managed tables + CLUSTER BY AUTO; medallion names; jobs vs SDP, ST vs MV vs view, `dp` API; serverless vs classic, warehouses, performance_target, environment version | UC hierarchy; medallion flow; job vs pipeline | docs/architecture/unity-catalog.md, medallion.md, decisions/dataset-types.md, compute.md |
| [x] 5 | `04-infrastructure.md` | layers 00/10/15/20/30, state, backend, remote state, provider aliases; modules; domains map, bundle_settings; SRA and deviations; add env/domain; tests and checks | layer/state graph; domain map to catalogs/schemas/grants | infra/README.md, infra/layers/*/main.tf, infra/modules/workspace/uc-domain, infra/envs/* |
| [x] 6 | `05-python-and-uv.md` | uv workspace, lock, venv, groups, --frozen; wheel build; product projects; daily commands; why uv; pitfalls | workspace to lock to venv to wheel to artifact | pyproject.toml, src/dataplatform/pyproject.toml, bundles/sales/orders/pyproject.toml, justfile, ci/scripts/test.sh |
| [x] 7 | `06-bundles.md` | databricks.yml anatomy; targets, presets, root_path, run_as, git.branch, permissions, personal schemas, precedence; validate/plan/deploy/run/destroy; conformance; resource library, template, adopting jobs | config resolution; deploy sequence; identities and state | bundles/README.md, bundles/_shared/*.yml, bundles/sales/orders, templates/data-product, ci/scripts/check_bundle_conformance.py, bundle-*.sh |
| [x] 8 | `07-shared-library.md` | rules, module map; config, naming, logging, audit, secrets; quality, ingestion, cdc, backfill, reconcile; install and test | modules and consumers | src/dataplatform/README.md and sources, tests/fake_dp.py |
| [x] 9 | `08-ingestion.md` | decision flow; s01, s02, s03, s04, Lakeflow Connect snippets, s08; use when / avoid when; pitfalls | decision flowchart; JDBC watermark sequence; metadata-driven generation | src/pipelines/s01-s04, s08, src/jobs/jdbc_incremental_extract.py, bundles/reference*, resource library lakeflow_connect_* |
| [x] 10 | `09-transformation.md` | s06 silver; s05 AUTO CDC vs MERGE; s07 gold, dbt; metric views and Power BI | silver to gold; SCD2 timeline; serving path | src/pipelines/s05-s07, src/jobs/merge_upsert.py, create_metric_views.py, metric_views/, src/dbt |
| [x] 11 | `10-quality-backfill-reconciliation.md` | expectations, rule sets, quarantine, event log, dq_collector; s09 backfill; reconcile and the reconciliation bundle; maintenance and reset jobs | DQ flow; backfill resume states | src/dataplatform/quality, backfill, reconcile; src/jobs; migration/reconciliation; bundles/platform-observability |
| [x] 12 | `11-migration.md` | inventory and waves; ADF mapping, examples, hybrid; Synapse examples, Lakebridge; parallel run, cutover | phased timeline; hybrid ADF to job | docs/migration/*.md, migration/** |
| [x] 13 | `12-governance-security.md` | identities, groups, SPs; grants as code, bundle permissions; secrets; tags, classification, lineage; row filters/masks documented only | identity to securable | docs/governance/*.md, infra/modules/account/identities, workspace/*, bundles/_shared/permissions.yml |
| [x] 14 | `13-cicd-testing.md` | ci/scripts, change detection; pipelines stage by stage (both systems); auth, runners, pinned tools; test layers | CI/CD flow; OIDC sequence; test pyramid | ci/README.md, docs/architecture/cicd.md, .github/workflows, .azuredevops, tests/ |
| [x] 15 | `14-operations.md` | observability views, dashboard, alerts; cost controls; runbooks | system tables to views to dashboard/alerts | docs/operations/*.md, bundles/platform-observability |
| [x] 16 | `15-walkthroughs.md` | new product to dev; new source to prod; backfill; ADF pl_sqlserver_incremental; Synapse example 05 | one step flow per walkthrough | docs/how-to/*.md and the files they touch |
| [x] 17 | `16-appendices.md` | command cheat sheet; decision summary; where values live; glossary terms; FAQ and troubleshooting highlights | none | justfile, ci/scripts, docs/reference/*, docs/faq.md, docs/troubleshooting.md |

### Task 18: Final pass and review

- [x] Consistency pass over all chapters: turn plain "Chapter N" references into links (forward
  references stay plain text until the chapter exists), terminology (glossary terms), paths, commands, cross-links,
  chapter numbers in cross-references.
- [x] Independent review (requesting-code-review, a fresh reviewer given the chapters and the
  repository, not this plan's conclusions): claims checked against the code.
- [x] Fix confirmed findings; gates; the list of repository issues to the user; ask about commits.

## Issues found while writing

Repository issues met while writing (reported to the user at the end):

1. No single root `databricks.yml`: six bundle roots, one of them validate-only (resource library).
2. Row filters, column masks and ABAC policies are documented only; only governed tag policies exist.
3. Lakeflow Connect exists only as resource-library snippets (validated, never deployed); the
   Federation, JDBC, REST and Event Hubs references need real sources and are outside the
   integration suite.
4. Power BI: no artefacts (design non-goal); guidance in the s07 README and the metric views.
5. Never run against a workspace: Terraform apply, the CI/CD pipelines, the integration suite,
   `bundle-bind`, Lakebridge, reconciliation against Synapse.
6. Design spec vs repository: five Terraform layers (layer 15), `budget_policy_id` rather than
   `usage_policy_id`, fewer presets, no `grants` / `uc-volumes` modules (recorded in PROGRESS.md).
7. `test_commands_in_the_docs_exist` reads any prose "just <word>" as a recipe name (brittle).
8. `docs/decisions/table-layout.md` says every Python dataset passes `cluster_by_auto=True`, but
   `bundles/sales/orders` bronze and gold and the template's Auto Loader bronze and gold
   (`templates/data-product/template/.../transformations/{bronze,gold}.py.tmpl`) do not; only silver
   (and the template's REST bronze) do.
9. No `.python-version`: `requires-python = ">=3.12"` lets uv pick any newer interpreter for the local
   `.venv` (this machine's is 3.13.1), while serverless environment 6 and CI (`PYTHON_VERSION=3.12`)
   run 3.12. A `.python-version` with `3.12` (or `uv sync --python 3.12` in `just setup`) would match.
10. `bundles/sales/orders/README.md` and the template README tell you to run `uv run --group dev pytest`
   inside the product folder: uv then creates a separate, unpinned `.venv` and a `uv.lock` there
   (`uv.lock` is not in the product `.gitignore`, so it would be committed and synced). CI runs the
   product tests from the root environment (`ci/scripts/test.sh unit`, `-c <product>/pyproject.toml`).
11. Nothing checks that `uv.lock` matches `pyproject.toml`: CI and the hooks use `uv run --frozen`
   (which ignores the project files) and no step runs `uv lock --check`, so a pull request that edits
   a dependency without re-locking passes CI on the old lock file.
12. `bundles/README.md` "Creating a data product" lists three ingestion patterns (Auto Loader, Lakeflow Connect or none); `templates/data-product/databricks_template_schema.json` offers six (also `jdbc`, `rest`, `metadata-driven`). Noted in Chapter 6.
13. `src/dataplatform/README.md` "Develop" says to find callers with `grep -rn "from dataplatform" src bundles templates`; `migration/reconciliation/src` also imports the library and is missed. Minor.
14. The docstring of `src/dataplatform/src/dataplatform/quality/rules.py` says "expectations on a materialized view force a full refresh of that view"; Microsoft Learn (incremental refresh page, 2026-11-30) and `src/pipelines/s06_silver/README.md` say materialized views with expectations refresh incrementally, except when they read a view with expectations or have a DROP expectation and NOT NULL columns. Docstring outdated. Noted in Chapter 10.
15. When the hybrid ADF objects go: `docs/migration/adf-mapping.md` ("The hybrid phase"), `migration/adf/README.md` (section 4) and `docs/migration/phased-approach.md` ("The hybrid phase") say the ADF pipeline and trigger are deleted at the wave's cutover; `migration/cutover/checklist.md` stops the triggers at cutover (kept for rollback) and deletes the ADF objects at the decommission. The checklist is the safer rule. Noted in Chapter 11.
16. The ADF managed identity is registered by layer 20 (`additional_service_principals`), but no bundle grants it `CAN_MANAGE_RUN` on the jobs it calls (`bundles/_shared/permissions.yml` prod: admins and deploy SP CAN_MANAGE, run SP and engineers CAN_VIEW), and no doc says to; the Databricks Job activity would fail on permissions. Noted in Chapter 11.
17. The Power BI guidance (`docs/migration/phased-approach.md` step 6, `migration/cutover/checklist.md`) does not mention Microsoft Learn's 1-hour limit for M2M OAuth with Entra ID managed service principals (Databricks-managed ones refresh the token). Noted in Chapter 11.
18. The feature-status row for Unity Catalog secrets says "documented as the future option", but only the design spec (§ feature table) mentions them; no page in `docs/` or a README did until Chapter 12. Minor.
19. `ci/README.md` gives the recipes without `uv run` (`just deploy <bundle> <profile>` in the stage notes, `just setup` in the pre-commit row), while `docs/architecture/cicd.md` and the book use `uv run just ...`; `.pre-commit-config.yaml` and `.devcontainer/post-create.sh` also say `just setup`.
20. The `daily_cost` alert sums `v_cost_daily` without a filter, so it watches the whole account (every workspace, every region); only the variable's description in `bundles/platform-observability/databricks.yml` says so, while `docs/operations/observability.md` and `cost-controls.md` describe it as "yesterday's cost".
21. No table sets `pipelines.reset.allowed = false`, although the runbooks warn that a full refresh of a bronze table whose source does not keep history (Event Hubs s04, the API s03, CDC feeds) loses data for good.
22. Microsoft Learn's SQL Server connector page now describes an integrated CDC architecture (one pipeline referencing the connection, `connector_type: CDC`, no separate always-on gateway). The template, the resource library and the docs know only the gateway-based architecture; feature-status records integrated CDC for MySQL only.
23. `docs/how-to/add-domain.md` (step 9) and `docs/how-to/migrate-adf-pipeline.md` (step 5) also run `uv run --group dev pytest` inside the product folder (extends issue 10); `uv run just test` runs the product tests from the root with the locked environment.
24. The header of `src/config/quality/orders.yml` says the rule set is "Used by s06_silver and the metadata-driven pipeline"; no file in `src/config/sources/` names `orders` (s08 uses `outlets` and `products`). Noted in Chapter 10.
25. The header of `bundles/reference/resources/dbt.job.yml` and `docs/faq.md` say to delete the job, `src/dbt` and `tests/contract/test_dbt_project.py` when no team uses dbt; they omit the `sqlfluff dbt` check in `ci/scripts/lint.sh` (which then fails on `cd src/dbt`), its assertion in `tests/unit/test_ci_scripts.py` and the `sqlfluff-dbt` hook in `.pre-commit-config.yaml`. Noted in Chapter 9.
26. `docs/governance/access-model.md` says "a leaked CI token therefore reaches neither prod data nor the identity that has it". The deploy SP holds `servicePrincipal.user` on the run SP and `CAN_MANAGE` on the prod jobs, so it can deploy code that runs as the run SP; the split keeps credentials apart, not capabilities. Noted in Chapter 12 (review finding, Critical).
27. Unconfirmed: `bundles/README.md` says production mode checks that "the root path is not shared" and reports missing checks as warnings. Microsoft Learn (deployment modes, 2026-11-06) says production mode checks that the paths are not overridden to a specific user and that `run_as` and `permissions` are set, both only when not deploying as a service principal, plus `development: false` pipelines and the Git branch. Check against the pinned CLI (`ci/versions.env`) before changing either. Not in the book.

Issue 18 is resolved: Chapter 12 now documents Unity Catalog secrets as the future option, and the register row names it.
