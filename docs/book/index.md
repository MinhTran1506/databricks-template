# The repository book

One continuous guide to this repository, from top to bottom: how every component works, why it
was designed that way, and how to build, deploy, extend and troubleshoot it. It is written for
data engineers and platform engineers joining the team who know SQL and Python but may be new to
Databricks, Unity Catalog, Declarative Automation Bundles, Terraform or uv.

Read it in order the first time: each chapter builds on the ones before it. The
[introduction](00-introduction.md) suggests a reading path for each role. For depth on one topic,
every chapter links to the pages of this site that cover it in full, such as the
[decision guides](../decisions/index.md), [how-to guides](../how-to/index.md) and the
[configuration reference](../reference/configuration.md).

## Contents

| | Chapter | What it covers |
|---|---|---|
| | [Introduction](00-introduction.md) | the migration context, what the template is for, conventions, how to read the book |
| 1 | [The big picture](01-big-picture.md) | architecture, environments, identities, the lifecycle from a commit to data in Power BI |
| 2 | [A tour of the repository](02-repository-tour.md) | the folders, their owners, the bundles, where values live, and why the layout is this way |
| 3 | [Foundations primer](03-foundations.md) | Unity Catalog, the medallion layers, Lakeflow Jobs and pipelines, serverless and classic compute |
| 4 | [Infrastructure with Terraform](04-infrastructure.md) | layers, state, modules, environments, domains, SRA alignment |
| 5 | [The Python project and uv](05-python-and-uv.md) | the uv workspace, the lockfile, dependency groups, the wheel, daily commands |
| 6 | [Declarative Automation Bundles](06-bundles.md) | `databricks.yml`, includes, variables, targets, presets, identities, deploying, the template, adopting jobs |
| 7 | [The shared library](07-shared-library.md) | configuration, naming, logging, audit columns, data quality, secrets |
| 8 | [Ingestion patterns](08-ingestion.md) | Auto Loader, Federation, JDBC, REST, streaming, Lakeflow Connect, the metadata-driven framework |
| 9 | [Transformation](09-transformation.md) | silver, `AUTO CDC` and `MERGE`, gold modelling, metric views, serving Power BI |
| 10 | [Data quality, backfill and reconciliation](10-quality-backfill-reconciliation.md) | expectations, quarantine, the DQ collector, backfills, reprocessing, reconciliation |
| 11 | [Migrating from ADF and Synapse](11-migration.md) | inventory, waves, conversion, Lakebridge, parallel run, cutover |
| 12 | [Governance and security](12-governance-security.md) | groups, service principals, grants, secrets, tags, classification, lineage |
| 13 | [CI/CD and testing](13-cicd-testing.md) | the pipelines stage by stage, authentication, change detection, the testing strategy |
| 14 | [Operations](14-operations.md) | system tables, the observability bundle, alerts, cost controls, runbooks |
| 15 | [Hands-on walkthroughs](15-walkthroughs.md) | a new product, a new source to production, a backfill, one ADF pipeline, one Synapse procedure |
| | [Appendices](16-appendices.md) | commands, decisions, where values live, glossary, FAQ and troubleshooting |
