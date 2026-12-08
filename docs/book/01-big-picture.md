# Chapter 1: The big picture

## What you'll learn

- The four parts of the platform, who owns each one, and the rule that decides which tool builds
  what.
- How the three environments are laid out: three workspaces, one Unity Catalog metastore, and
  catalogs named after the environment and the business domain.
- Which people and which service principals do what, and why deploying and running are two
  separate identities.
- The two lifecycles that every engineer works with: how a change travels from a commit to
  production, and how data travels from a source system to a number in Power BI.

## Four parts, two kinds of owner

The repository builds the platform in four parts, plus the CI/CD that ships them:

| Part | Folder | Builds | Owner |
|---|---|---|---|
| Infrastructure | `infra/` | the Azure network, storage and Key Vault; the Databricks workspaces, identities, catalogs, grants, SQL warehouses and policies | platform team |
| Bundles | `bundles/`, `templates/data-product/` | the jobs, pipelines, dashboards and alerts of each data product | product teams (the shared files in `bundles/_shared/`: platform team) |
| Library and reference code | `src/` | the shared `dataplatform` wheel and the reference scenarios | data platform team |
| Migration toolkit | `migration/` | inventories, conversion examples, the reconciliation bundle, the cutover checklist | data platform team, used by the migration team |
| CI/CD | `ci/`, `.github/`, `.azuredevops/` | the scripts every stage runs, and two CI options that call them | platform team |

Two owners matter most: the **platform team**, which runs the shared foundation, and the **product
teams** (also called domain teams), which build data products on top of it. The split between
Terraform and bundles follows that line, and the design states it as one rule:

> Slow-changing, platform-owned, shared or security-relevant: Terraform. Workload-owned, changes
> with the code, deployed with the code: bundles.

So a catalog, a grant or a SQL warehouse is Terraform, because many products share it and a mistake
there is a security problem. A job or a pipeline is a bundle, because it changes every time its
code changes and belongs to one team. A conformance check in CI enforces the rule: a bundle that
declares a catalog or a cluster policy fails its pull request. [Chapter 4](04-infrastructure.md) covers Terraform and
[Chapter 6](06-bundles.md) covers bundles; the [Terraform or bundles](../decisions/terraform-vs-bundles.md) decision
guide has the full comparison, and the [architecture overview](../architecture/overview.md) the
reasoning behind the folder split.

The diagram shows what lives where once everything is deployed, for one environment.

```mermaid
flowchart LR
  subgraph repo["Git repository"]
    infra["infra/<br/>Terraform layers"]
    bundles["bundles/<br/>one bundle per product"]
    src["src/<br/>library and patterns"]
    ci["ci/scripts<br/>GitHub or Azure DevOps"]
  end
  subgraph azure["Azure subscription of the environment"]
    vnet["VNet, private endpoints"]
    adls[("ADLS Gen2: landing data,<br/>Unity Catalog storage")]
    kv["Key Vault"]
    ac["Access connector<br/>(managed identity)"]
  end
  subgraph dbx["Databricks"]
    ms[("Unity Catalog metastore<br/>(one per region)")]
    ws["Workspace: catalogs, SQL warehouses,<br/>policies, secret scope"]
    runs["Jobs, pipelines,<br/>dashboards, alerts"]
  end
  pbi["Power BI"]
  ci -->|"plan and apply"| infra
  ci -->|"validate and deploy"| bundles
  infra --> azure
  infra --> ws
  src -->|"wheel and source files"| bundles
  bundles --> runs
  ws --- ms
  ac -->|"reads and writes"| adls
  runs -->|"serverless or classic compute"| adls
  ws -->|"secrets"| kv
  pbi -->|"SQL warehouse"| ws
```

Notice that the data never leaves the company's own storage account: Unity Catalog stores managed
tables in the ADLS Gen2 account that Terraform created, and reaches it through the **access
connector**, an Azure managed identity that holds the storage roles. No storage key appears
anywhere. [Chapter 4](04-infrastructure.md) explains the storage and network pieces.

## Three environments, one metastore

The platform has three environments, each a Databricks workspace with its own Azure subscription,
VNet, storage and service principals:

| Environment | Purpose | Who deploys | Schedules |
|---|---|---|---|
| `dev` | development: each engineer deploys a personal copy | the engineer, signed in with OAuth | paused |
| `test` | integration tests, user acceptance, and the old-and-new parallel run during the migration | CI, from `main` | paused: CI starts the runs |
| `prod` | production | CI, from `main`, after an approval | active |

All three workspaces attach to the same **Unity Catalog metastore**: the top-level container of
catalogs, of which an Azure Databricks account has one per region. The environments are therefore isolated
by **catalogs**, not by metastores. Every catalog name starts with its environment, `<env>_<domain>`:
the sales domain has `dev_sales`, `test_sales` and `prod_sales`, and the platform's own tables live
in `<env>_platform`. Each catalog is **bound** to its environment's workspace, so `prod_sales`
cannot be queried from the dev workspace even by someone who holds a grant on it.

```mermaid
flowchart TB
  subgraph account["Databricks account, one Azure region"]
    ms[("Unity Catalog metastore")]
  end
  subgraph devws["dev workspace"]
    dcat["dev_sales, dev_platform,<br/>dev_reference"]
  end
  subgraph testws["test workspace"]
    tcat["test_sales, test_platform,<br/>test_reference"]
  end
  subgraph prodws["prod workspace"]
    pcat["prod_sales, prod_platform"]
  end
  dcat --- ms
  tcat --- ms
  pcat --- ms
```

Inside a domain catalog, schemas follow the medallion layers: `bronze_<source>` for each source
system (`bronze_crm`, `bronze_sap`), then `silver`, `gold`, `ops` for pipeline event logs and run
audit, and a `landing` schema whose volumes hold the files that arrive from the sources
(`/Volumes/prod_sales/landing/crm`). The `reference` domain, which holds the reference scenarios
and the integration suite, exists in dev and test only. [Chapter 3](03-foundations.md) explains catalogs, schemas and
volumes; the [environments](../architecture/environments.md) and
[Unity Catalog](../architecture/unity-catalog.md) pages give every detail.

Why one metastore and catalog-level isolation, rather than a metastore per environment? An account
has one metastore per region, so separate metastores would need separate regions or accounts. One
metastore also keeps one set of groups and one lineage graph, keeps the system tables (billing,
audit, job history) in one place, and still lets you open a door on purpose: an extra read-only
binding (`additional_workspace_bindings` in layer 30) lets another workspace read a catalog when
you decide it should. The price is discipline: names must carry the environment, and bindings must
be in place. Terraform creates both, so nobody has to remember.
The [catalog strategy](../decisions/catalog-strategy.md) guide compares this layout with a catalog
per layer and with environment-free catalog names.

!!! warning "Pitfall"
    Code that hard-codes a catalog name, such as `prod_sales.silver.orders`, works in one
    environment only. Every catalog and schema in the repository arrives as a parameter: a bundle
    variable such as `${var.catalog}`, a pipeline `configuration` value, or a job parameter. [Chapter 6](06-bundles.md)
    shows how a variable becomes `dev_sales` in dev and `prod_sales` in prod.

## People and service principals

A **service principal** (SP) is a machine identity: an application registered in Microsoft Entra ID
that Databricks and Azure recognise like a user. The platform uses three per environment, and keeps
people out of test and production deployments altogether.

| Identity | Example name | Does | Cannot |
|---|---|---|---|
| Terraform SP | `sp-<prefix>-tf-prod` | applies the Terraform layers of its environment | deploy bundles |
| Deploy SP | `sp-<prefix>-deploy-prod` | deploys bundles from CI (`databricks bundle deploy`) | read or write the domain data in prod (it sees names only; in dev it writes, and in dev and test it reads where a domain sets `ci_reads`) |
| Run SP | `sp-<prefix>-run-prod` | runs every job and pipeline in test and prod (`run_as`) | sign in from CI: it has no federated credential |
| Engineers | Entra group per domain, e.g. `grp-dbx-sales-engineers` | build and deploy their own copies in dev, read test and prod | deploy to test or prod |
| Analysts | Entra group per domain, e.g. `grp-dbx-sales-analysts` | read gold through a SQL warehouse, from Power BI or dashboards | write anything |

Why separate the identity that deploys from the identity that runs? Because they need different
rights. Deploying means creating jobs and pipelines; running means reading and writing data. If one
identity did both, anyone who could change a CI pipeline could also read every table. Here the
deploy SP can only create objects and say "run this as the run SP", and the run SP, which holds the
data rights, cannot be signed in as from CI at all. CI signs in with **federated credentials**
(OpenID Connect tokens that GitHub or Azure DevOps issue for one run), so no client secret exists
anywhere. [Chapter 12](12-governance-security.md) covers identities and grants; [Chapter 13](13-cicd-testing.md) covers how CI authenticates.

## The lifecycle of a change

Every change, whether a new pipeline, a fixed transformation or a new grant, reaches production
through a pull request. The sequence below follows a change to a data product.

```mermaid
sequenceDiagram
  actor Eng as Engineer
  participant Dev as dev workspace
  participant PR as Pull request (CI checks)
  participant Main as main branch
  participant Test as test workspace
  participant Prod as prod workspace
  Eng->>Dev: uv run just deploy bundles/sales/orders <your-profile>
  Eng->>Eng: uv run just test (local Spark)
  Eng->>PR: push the branch, open the pull request
  PR->>PR: lint, unit, contract, data quality tests,<br/>bundle validate --strict, Terraform checks
  PR->>Main: code owners approve, merge
  Main->>Test: deploy changed bundles (test deploy SP)
  Test->>Test: integration suite, when the reference code changed
  Main->>Prod: deploy changed bundles after the prod approval
```

1. **On a branch**, the engineer deploys a personal copy to dev. Development mode prefixes every
   job and pipeline with `[dev <user name>]`, pauses its schedules and writes to personal schemas,
   so colleagues' copies never collide.
2. **The pull request** runs the same checks a laptop can run (`ci/scripts/lint.sh`,
   `ci/scripts/test.sh`), validates every bundle offline, and plans the Terraform layers a change
   touches. The code owners of every folder the change touches must approve it.
3. **The merge to `main`** deploys the changed bundles to test as the test deploy SP and, when the
   reference code changed, runs the integration suite there.
4. **After an approval**, the same commit deploys to prod. The `prod` target refuses to deploy
   from any branch other than `main`.

Terraform follows a parallel path: a change to a layer is planned on the pull request, then
applied to dev, test and prod in order, with approvals before test and prod. The
[CI/CD architecture page](../architecture/cicd.md) and [Chapter 13](13-cicd-testing.md) cover both paths, including how CI
works out which bundles and layers a change touches.

!!! warning "Pitfall"
    You cannot deploy to test or prod from your laptop, and that is deliberate: the deploy SPs are
    available only inside the CI environments, and `uv run just deploy` deploys the `dev` target only.
    If a test deployment looks wrong, fix it in a pull request; do not try to work around CI.

## The lifecycle of the data

The second lifecycle is the one the platform exists for. Follow one order record through the
example product, `bundles/sales/orders`, in production.

```mermaid
flowchart LR
  crm["CRM system<br/>(or ADF, during the migration)"] -->|"JSON files"| landing[("/Volumes/prod_sales/landing/crm/orders")]
  landing -->|"file arrival trigger"| job["Job sales_orders"]
  job -->|"pipeline task"| bronze[("prod_sales.bronze_crm.orders<br/>streaming table, Auto Loader")]
  bronze --> silver[("prod_sales.silver.orders<br/>latest version per order")]
  silver --> gold[("prod_sales.gold.orders_by_day<br/>materialized view")]
  gold -->|"prod-bi SQL warehouse"| pbi["Power BI, dashboards"]
  job -.->|"event log"| ops[("prod_sales.ops<br/>pipeline event log")]
  ops -.-> obs["platform-observability<br/>views, dashboard, alerts"]
```

1. **The file lands.** The CRM system (or, during the migration, an ADF copy activity) writes a
   JSON file into the landing volume of its source. The bundle never writes there; landing data is
   read-only to the pipelines.
2. **The job starts.** The job `sales_orders` has a file arrival trigger on that folder, so it
   starts when files arrive instead of polling on a schedule. Its definition, in
   `bundles/sales/orders/resources/orders.job.yml`:

    ```yaml
    trigger:
      file_arrival:
        url: ${var.landing_path}/ # a volume folder; the trailing slash matters
        # Collect bursts of files into one run.
        min_time_between_triggers_seconds: 300
        wait_after_last_change_seconds: 120
    # A pipeline update must not overlap the next one: queue instead of skipping.
    max_concurrent_runs: 1
    queue:
      enabled: true
    ```

    `url` points at the landing folder through a bundle variable, so the same file serves every
    environment. The two timing settings make a burst of files produce one run rather than many.
    `max_concurrent_runs: 1` with a queue means a second burst waits for the first run to finish
    instead of being dropped.

3. **The pipeline processes only what is new.** The job's single task is a `pipeline_task` that
   starts an update of a Lakeflow Spark Declarative Pipeline. Its bronze table is a *streaming
   table* fed by **Auto Loader**, which remembers which files it has already read. Silver keeps the
   latest version of each order, and gold is a *materialized view* with orders per day that
   refreshes incrementally where it can. All of it runs on serverless compute. Chapters 8 and 9
   explain these table types and why each layer uses the one it does.
4. **The run leaves a trail.** The pipeline writes its **event log**, which records every update,
   every data quality expectation and the lineage, to a table in the `ops` schema. The
   `platform-observability` bundle reads those logs and the Databricks **system tables** (billing,
   job runs, query history) into views, a dashboard and alerts ([Chapter 14](14-operations.md)).
5. **People read gold.** Analysts in `grp-dbx-sales-analysts` hold `SELECT` on the gold schema,
   granted by Terraform, and use the `prod-bi` SQL warehouse, sized for reporting. Power BI connects
   to that warehouse, in import mode or DirectQuery, signing in with Microsoft Entra ID. The
   repository contains no Power BI files: the reports stay with the BI teams, and the
   [gold pattern](../../src/pipelines/s07_gold/README.md#power-bi) and [Chapter 9](09-transformation.md) explain how they
   connect, including through metric views.

## From a commit to a number in Power BI

The two lifecycles meet whenever someone changes a data product. Suppose an analyst asks for the
order count per day to exclude cancelled orders.

1. A sales engineer changes the gold transformation in `bundles/sales/orders/src/`, adds a unit
   test in `bundles/sales/orders/tests/`, deploys their dev copy and checks the new numbers in
   their personal gold schema.
2. The pull request runs the product's tests and validates the bundle for every target. The sales
   code owners and, because nothing outside the product changed, nobody else must approve.
3. The merge deploys the new pipeline code to test, where triggers are paused and updates are
   started on purpose, for integration and acceptance checks. After the approval the same commit
   deploys to prod.
4. The next file that lands in prod triggers the job; the materialized view recomputes with the
   new rule, and Power BI shows the new count after its next refresh (import) or immediately
   (DirectQuery).

Nothing in that path needed the platform team, a ticket or a manual step. That is the goal of the
whole design: the platform team builds the foundation once, through Terraform, and every product
team ships through the same pull request flow.

## Key takeaways

- Four parts, two owners: the platform team owns `infra/`, `bundles/_shared/` and `ci/`; product
  teams own their bundles. Shared or security-relevant objects are Terraform; anything that changes
  with workload code is a bundle, and CI enforces the split.
- Three environments (`dev`, `test`, `prod`), each a workspace, share one Unity Catalog metastore
  per region. Isolation comes from catalog names `<env>_<domain>` and catalog-to-workspace
  bindings; nothing hard-codes a catalog.
- Three service principals per environment: Terraform, deploy and run. Deploying and running are
  separate identities, and CI signs in with federated credentials only.
- Changes travel branch, dev copy, pull request, merge, test, approval, prod. Data travels landing
  volume, trigger, bronze, silver, gold, SQL warehouse, Power BI, with event logs and system tables
  watching both.
- Next, [Chapter 2](02-repository-tour.md) tours the repository folder by folder.
