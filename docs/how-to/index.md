# How-to guides

Step-by-step changes to the platform. Each guide says when to use it, what you need first, which
files to change and which commands to run, in order, and how to check the result. The reasoning
behind the choices is in the [decision guides](../decisions/index.md); the code the steps build on
is in the [patterns](../patterns/index.md).

| Guide | Use it to | Done by |
|---|---|---|
| [Add a source](add-source.md) | bring a new source system into a domain: bronze schema, landing volume, connection, ingestion | platform team (Terraform), product team (bundle) |
| [Add a table](add-table.md) | add a bronze, silver or gold table to a data product, with its expectations and tests | product team |
| [Add an environment](add-environment.md) | add an environment such as `uat`: Terraform values, identities, bundle target, CI | platform team |
| [Add a domain or team](add-domain.md) | give a business domain its catalog, groups, code owners and first data product | platform team, then product team |
| [Onboard users and groups](onboard-users.md) | give a person or an Entra ID group access to the workspaces, the data and the bundles | platform team |
| [Run a backfill](run-backfill.md) | rebuild a date range of a table, or reprocess the tables of a pipeline | product team |
| [Migrate an ADF pipeline](migrate-adf-pipeline.md) | move one Azure Data Factory pipeline to Databricks, from inventory to decommission | migration team |
| [Migrate a Synapse stored procedure](migrate-synapse-procedure.md) | convert one stored procedure to a SQL file task and reconcile its table | migration team |
| [Adopt an existing job](adopt-existing-job.md) | bring a job or pipeline created by hand under a bundle without recreating it | product team, platform team |

Conventions used in every guide:

- Commands run from the repository root unless a step changes directory. `uv run just <recipe>`
  runs a recipe of the [justfile](../../justfile); `uv run just` alone lists them.
- `--profile <your-profile>` is your Databricks CLI profile for the workspace the command talks to
  (`databricks auth login --host <workspace-url> --profile <your-profile>` creates it). No guide
  picks a profile for you.
- `<env>` is `dev`, `test` or `prod`; `<domain>`, `<product>` and `<source>` are the names you
  chose. Values marked `<<FILL_ME>>` in the repository are yours to fill in.
- Terraform changes go through a pull request: CI plans them, then applies dev, test and prod in
  order, with an approval before test and before prod ([CI/CD](../../ci/README.md)). Bundles are
  deployed to dev by each engineer and to test and prod by CI only.
