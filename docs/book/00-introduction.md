# Introduction

## What you'll learn

- Why this repository exists: the move from Azure Data Factory and Synapse to Azure Databricks.
- What the template gives you, and what it deliberately leaves out.
- The principles behind its choices, which the rest of the book keeps coming back to.
- What has been built and tested, and what has not yet run against a real workspace.
- How to read the book, and the conventions it uses.

## Why this repository exists

Many data platforms on Azure grew up around two services. **Azure Data Factory** (ADF) moves data
and orchestrates the work: copy activities pull tables and files from source systems, mapping data
flows transform them, triggers start pipelines on a schedule, and a self-hosted integration runtime
(SHIR, a small agent installed inside the company network) reaches the on-premises databases. An
**Azure Synapse dedicated SQL pool** holds the warehouse: tables spread over distributions, T-SQL
stored procedures that load and transform them, and the views Power BI reads.

That estate works, but it has two engines, two languages for transformations (data flows and
T-SQL), compute you pay for while it is idle, and governance spread across several services. The
target of this repository is a single platform: **Azure Databricks** with **Unity Catalog** as the
one place where tables, permissions, lineage and audit live.

```mermaid
flowchart LR
  subgraph before["Today: ADF and Synapse"]
    s1[("Source systems")] --> adf["Azure Data Factory<br/>copy, data flows, triggers, SHIR"]
    adf --> landing[("ADLS landing files")]
    landing --> pool[("Synapse dedicated SQL pool<br/>tables, stored procedures")]
    pool --> pbi1["Power BI"]
  end
  subgraph after["Target: Azure Databricks on Unity Catalog"]
    s2[("Source systems")] --> ingest["Lakeflow Connect, Auto Loader,<br/>Federation, JDBC, REST, Event Hubs"]
    ingest --> tables[("bronze, silver, gold<br/>Unity Catalog tables")]
    tables --> serve["SQL warehouse<br/>gold tables, metric views"]
    serve --> pbi2["Power BI"]
  end
```

A few names in the diagram come up on every page of this book:

- **Unity Catalog** is the governance layer of Databricks. Every table, view, volume (a governed
  folder of files) and connection is an object in it, addressed by a three-part name
  `catalog.schema.object`, with permissions granted on it. [Chapter 3](03-foundations.md) explains it.
- **Lakeflow** is the Databricks family of data engineering services: **Lakeflow Jobs** (the
  orchestrator, the counterpart of ADF pipelines and triggers), **Lakeflow Spark Declarative
  Pipelines** (formerly Delta Live Tables: you declare tables and the engine works out how to keep
  them up to date) and **Lakeflow Connect** (managed connectors that ingest from databases and SaaS
  applications).
- **Bronze, silver and gold** are the layers of the *medallion architecture*: raw data as it
  arrived, cleaned and conformed data, and business-ready data products.
- **Serverless compute** is compute that Databricks runs and scales for you: there is no cluster to
  size, start or stop.

The migration itself is not a single switch-over. The repository supports a phased approach:
inventory the old estate, convert it one *wave* (a group of related pipelines and tables) at a
time, run old and new side by side, reconcile the results, point Power BI at the new tables, and
only then retire the old objects. [Chapter 11](11-migration.md) walks through it, and the
[migration guides](../migration/index.md) go deeper.

## What the template gives you

The repository is a **template monorepo**: one Git repository that a company adopts once, fills in
with its own values, and that every data team then builds on. It covers the whole lifecycle of the
platform, each part in its own top-level folder.

| Part | Folder | What you get |
|---|---|---|
| Platform infrastructure | `infra/` | Terraform for the Azure network, storage, Key Vault, the Databricks workspaces, identities, catalogs, grants, SQL warehouses and policies, split into layers and applied per environment |
| Workload deployment | `bundles/` | Declarative Automation Bundles (formerly Databricks Asset Bundles): YAML that declares the jobs, pipelines, dashboards and alerts of each data product, deployed with the Databricks CLI |
| Shared code and patterns | `src/` | the shared Python library `dataplatform`, built as a wheel, and runnable reference implementations of the ingestion and transformation scenarios s01 to s09 |
| New products | `templates/data-product/` | a `databricks bundle init` template that stamps out a new data product with the standard layout |
| Migration | `migration/` | inventory templates and scripts for ADF and Synapse, worked conversion examples, Lakebridge configuration, a reconciliation bundle, the cutover checklist |
| CI/CD | `ci/`, `.github/`, `.azuredevops/` | one set of scripts, called by GitHub Actions or by Azure DevOps (you keep one of the two) |
| Quality | `tests/` | unit, contract, data quality, bundle and integration tests |
| Documentation | `docs/` | the site you are reading: architecture, decision guides, how-tos, patterns, governance, operations, standards and this book |

[Chapter 2](02-repository-tour.md) tours these folders in detail.

## What it deliberately leaves out

The design spec (`docs/superpowers/specs/2026-12-05-lakehouse-template-design.md`, §1; the record of
how the template was designed, not part of this site) draws three boundaries on purpose:

- **No company values.** Nothing in the repository names a company, a workspace URL, a subscription
  or an ID. Every such value is a placeholder, `<<FILL_ME>>`, next to a comment saying where the
  value comes from. The [configuration reference](../reference/configuration.md) lists them all.
- **No ML or AI workloads.** Model serving, vector search and agents are out of scope; the layout
  leaves room for them.
- **No Power BI files.** The repository documents how Power BI connects to gold tables and metric
  views ([Chapter 9](09-transformation.md)), but reports and semantic models stay in the BI teams' own repositories.

There is a fourth boundary inside the repository itself: **when two options are equally valid,
only one is built.** The recommended option is the default and is implemented; the other is
documented with when you would choose it. The [decision guides](../decisions/index.md) collect
these choices, and every chapter of this book explains the ones it touches.

## The principles behind the choices

The same handful of principles explains most design decisions you will meet. When a choice in the
repository surprises you, one of these is usually the reason.

1. **Unity Catalog for everything.** Tables are managed Unity Catalog tables, files sit in volumes,
   sources are reached through Unity Catalog connections and credentials. Nothing uses the legacy
   Hive metastore, DBFS mounts or storage keys in code.
2. **Serverless first.** Jobs, pipelines and SQL run on serverless compute unless a workload cannot
   (an on-premises database behind the company network, for example). Classic clusters are the
   documented exception, governed by cluster policies.
3. **Declarative and incremental.** Pipelines declare streaming tables and materialized views and
   let the engine process only what changed; tables use liquid clustering with `CLUSTER BY AUTO`
   instead of hand-tuned partitions.
4. **Current APIs only.** Pipelines use `from pyspark import pipelines as dp` and `AUTO CDC`, not
   the older `import dlt` and `APPLY CHANGES`; bundles use the direct deployment engine. A feature
   that is not generally available carries a status flag (see "Conventions" below).
5. **Idempotent and parameterized.** Every job and pipeline can run again without duplicating data,
   and every environment-specific value (catalog, schema, warehouse) arrives as a parameter or a
   bundle variable, never as a literal in code.
6. **Machines deploy, people review.** Service principals deploy and run everything in test and
   production, authenticated with OAuth and federated credentials: no personal access tokens and no
   client secrets. People change the repository through pull requests.
7. **Comments explain why.** Configuration files and code carry comments that explain the reason
   for a setting, not only what it does. Reading them is often the fastest way to understand a file.

## What is built, and what has not run yet

The repository was built in eight phases, recorded in [PROGRESS.md](../../PROGRESS.md). That file
also lists the decisions taken while building, which override the design spec where the two
differ. Everything described in this book exists in the repository, and a large part of it is
tested without any cloud access:

- the Python library and the pipeline logic, with unit tests on a local Spark session (the tests
  that need Delta Lake or write files through Spark skip on Windows without `HADOOP_HOME`, and have
  not run yet either);
- the configuration files, against JSON schemas (contract tests);
- every bundle, with `databricks bundle validate` against an in-process fake workspace;
- the Terraform modules, with `terraform test` and mocked providers, plus `tflint` and Checkov;
- the documentation site, built in strict mode so that a broken link fails.

Some parts, however, need a real Azure subscription and Databricks account, and have never run
against one. This book marks them **built, not yet run**:

- applying the Terraform layers, so no workspace exists yet;
- deploying any bundle (including the quickstart's `uv run just deploy`) and running any job or
  pipeline on Databricks;
- the CI/CD workflows and pipelines on GitHub Actions or Azure DevOps;
- the integration suite (the `reference` bundle deployed to test and checked end to end);
- the `bundle-bind` workflow that adopts existing jobs;
- the Lakebridge commands, and reconciliation against a real Synapse pool.

The "First CD run" section of PROGRESS.md lists what to check the first time each of these runs.
Expect small fixes then: that is normal the first time code meets a real workspace.

A second label you will see is **documented only**: a pattern the repository explains, with an
example, but does not implement. Row filters and column masks ([Chapter 12](12-governance-security.md)) are the main example.

## How to read this book

The chapters build on each other. Chapters 1 to 3 give everyone the same picture: the architecture,
the repository and the Databricks concepts it depends on. After that you can follow the path that
matches your role, and come back to the other chapters when you need them.

| You are | Read first | Then |
|---|---|---|
| Data engineer | Chapters 1, 2, 3, 5, 6, 7, 8, 9, 10 | the walkthroughs in [Chapter 15](15-walkthroughs.md), then 13 and 14 |
| Platform engineer | Chapters 1, 2, 3, 4, 6, 12, 13, 14 | the walkthroughs in [Chapter 15](15-walkthroughs.md), then 5 and 7 |
| Migration team | Chapters 1, 2, 3, 8, 9, 10, 11 | the ADF and Synapse walkthroughs in [Chapter 15](15-walkthroughs.md) |

The book explains how the pieces work and why. For step-by-step instructions it points to the
[how-to guides](../how-to/index.md); for the full reasoning behind a choice, to the
[decision guides](../decisions/index.md); for every setting, to the
[configuration reference](../reference/configuration.md). It never copies those pages, so when the
book and a linked page seem to disagree, the linked page and the code are the authority. Where the
book found a page that differs from the code, it says so in a note.

If you have not set up your laptop yet, do the [quickstart](../index.md#quickstart) first: it is
meant to take about fifteen minutes from a fresh clone to your own copy of the example data
product in the dev workspace, once the platform team has applied the Terraform layers (its deploy
step is **built, not yet run**). The walkthroughs in [Chapter 15](15-walkthroughs.md) assume you have.

## Conventions used in this book

- **Paths** are relative to the repository root, such as `bundles/_shared/targets.yml`. Run every
  command from the repository root unless the text says otherwise.
- **Commands** use the recipes of the `justfile` through uv, such as `uv run just lint`, or the
  scripts in `ci/scripts/`, which are the same commands CI runs.
- **Databricks profiles** are never chosen for you. A command that talks to a workspace says
  `--profile <your-profile>`: you pick the profile you created with `databricks auth login`.
- **Placeholders** in angle brackets, such as `<env>_<domain>`, stand for a value you substitute;
  `<<FILL_ME>>` marks a company value that must be filled in once, in the repository.
- **Status flags** mark features that are not generally available, exactly as the repository marks
  them: PUBLIC PREVIEW, BETA and the others, in capitals inside square brackets, next to the
  feature. Each flag has a row in the
  [feature status register](../reference/feature-status.md) with the date it was checked and the
  official page that says so. Generally available features carry no flag. Statuses change, so
  check the register (and the official page it links) before you rely on a preview feature.
- **Code excerpts** are short and copied from the file named above them; the lines that matter are
  explained underneath.
- **Pitfalls** appear in boxes like this one:

!!! warning "Pitfall"
    A pitfall box describes a mistake that is easy to make and how to avoid it.

- **Examples** use a generic consumer-goods domain: outlets, products, orders and sales.

## Key takeaways

- The repository replaces an ADF and Synapse estate with Azure Databricks on Unity Catalog, and
  supports migrating to it one wave at a time.
- It is a template monorepo: Terraform for the platform, bundles for the workloads, a shared
  library and reference scenarios, a migration toolkit, CI/CD and documentation, with every company
  value left as `<<FILL_ME>>`.
- One option is built, the alternative is documented; the principles above (Unity Catalog,
  serverless, declarative, current APIs, idempotent, service principals) explain most choices.
- Local tests cover the code, the configuration, the bundles and the Terraform modules; the parts
  that need a real workspace are marked **built, not yet run**, and patterns explained but not
  implemented are marked **documented only**.
- Start with Chapters 1 to 3, then follow the reading path for your role. Next:
  [Chapter 1](01-big-picture.md), the big picture.
