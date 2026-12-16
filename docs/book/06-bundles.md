# Chapter 6: Declarative Automation Bundles

## What you'll learn

- What a bundle is, and how one `databricks.yml` becomes jobs, pipelines and dashboards in three
  workspaces.
- How the three shared files in `bundles/_shared/` give every bundle the same targets, identities,
  tags and permissions, and the variable-precedence trap they are designed around.
- How personal dev schemas let several engineers work in one catalog without overwriting each
  other.
- The commands of the bundle life cycle (`validate`, `plan`, `deploy`, `run`, `destroy`), where the
  deployment state lives and whose identity does what.
- What the conformance check enforces, and how the template, the resource library and the bind
  workflow help you create new bundles and adopt existing jobs.

## What a bundle is

A **Declarative Automation Bundle** (formerly *Databricks Asset Bundle*, often shortened to DAB) is
a folder with a `databricks.yml` file, some resource definitions in YAML and the source code they
run. The Databricks CLI reads the folder, works out the final configuration for one **target**
(an environment), uploads the files and creates or updates the resources through the Databricks
APIs. The same folder deploys to dev, test and prod; only the target changes.

Bundles own *what runs* on the platform: jobs, pipelines, dashboards, alerts, and in dev the
personal schemas. Terraform owns *the platform itself*: catalogs, shared schemas, grants,
warehouses, cluster policies and service principals ([Chapter 4](04-infrastructure.md)). The conformance check, described
later in this chapter, rejects a bundle that tries to cross that line.

The repository has six bundle roots ([Chapter 2](02-repository-tour.md)): `bundles/reference`,
`bundles/reference-sources`, `bundles/platform-observability`, `bundles/sales/orders`,
`migration/reconciliation`, and `bundles/_shared/resource-library`, which is validated but never
deployed. This chapter uses the example product `bundles/sales/orders` throughout.

## Anatomy of a product bundle

`bundles/sales/orders/databricks.yml` starts like this:

```yaml
bundle:
  name: sales_orders
  databricks_cli_version: ">= 1.30.0, < 2.0.0"
  engine: direct

include:
  - resources/*.yml
  - ../../_shared/targets.yml
  - ../../_shared/variables.yml
  - ../../_shared/permissions.yml

variables:
  domain:
    default: sales
  product:
    default: orders
  cost_center:
    default: CC-1234
  ...
  bronze_schema:
    description: Bronze schema of the source (Terraform layer 30 creates bronze_<source>).
    default: bronze_crm
```

- `bundle.name` names the deployment. It appears in the workspace folder
  (`.bundle/sales_orders/<target>`), so two bundles with the same name, deployed by the same
  identity, would share one folder and one deployment state: keep names unique (the template uses
  `<domain>_<product>`).
- `databricks_cli_version` makes an older or a 2.x CLI refuse the bundle instead of deploying it
  differently. Every bundle pins the same range.
- `engine: direct` selects the deployment engine that calls the Databricks APIs itself. Older CLIs
  generated Terraform behind the scenes; from CLI 1.20.0, `direct` is the only valid value.
- `include` merges other YAML files into this one. `resources/*.yml` holds the product's job,
  pipeline and dashboard (one file per resource, named after the product or scenario and the
  resource type, such as `orders.job.yml` for the key `orders_job`). The three `_shared`
  files are included by path and **never copied**, so a change to a target or a permission reaches
  every bundle at once.
- `variables` gives the product its own values: its domain, name, cost center, groups and source.
  Everything else follows from them by convention: the catalog is `<target>_<domain>`, the
  warehouse `<target>-etl`, the tags and the permissions are the shared ones.

A resource file then uses those values. From `resources/orders.job.yml`:

```yaml
resources:
  jobs:
    orders_job:
      name: ${var.domain}_${var.product}
      trigger:
        file_arrival:
          url: ${var.landing_path}/
      performance_target: ${var.performance_target}
      tasks:
        - task_key: transform
          pipeline_task:
            pipeline_id: ${resources.pipelines.orders_pipeline.id}
```

- `orders_job` is the **resource key**: the bundle's own name for the job, used by
  `bundle run orders_job` and in references. The workspace name (`sales_orders`) is separate.
- `${var.<name>}` reads a variable; `${resources.pipelines.orders_pipeline.id}` reads the ID of a
  pipeline the same bundle deploys. The CLI creates the pipeline first and fills in its ID.

## The shared files

```mermaid
flowchart TB
  subgraph shared["bundles/_shared (included, never copied)"]
    tg["targets.yml<br/>hosts, modes, run_as,<br/>presets, mandatory tags"]
    vr["variables.yml<br/>naming conventions,<br/>lookups, defaults"]
    pm["permissions.yml<br/>CAN_VIEW / CAN_RUN /<br/>CAN_MANAGE per target"]
  end
  subgraph product["bundles/sales/orders"]
    db["databricks.yml<br/>product variables,<br/>dev schemas"]
    rs["resources/*.yml<br/>job, pipeline, dashboard"]
  end
  tg --> db
  vr --> db
  pm --> db
  rs --> db
  db -->|"bundle validate -t &lt;target&gt;"| resolved["resolved configuration<br/>(one target)"]
```

### `targets.yml`: environments and identities

The production target shows most of the settings:

```yaml
presets:
  tags:
    cost_center: ${var.cost_center}
    domain: ${var.domain}
    ...
    environment: ${bundle.target}

targets:
  prod:
    mode: production
    workspace:
      host: https://adb-1000000000000003.3.azuredatabricks.net # <<FILL_ME>> prod bundle_settings.host
      root_path: /Workspace/Users/${workspace.current_user.userName}/.bundle/${bundle.name}/${bundle.target}
      sync_mode: overwrite
    git:
      branch: main
    run_as:
      service_principal_name: ${var.run_as_service_principal}
    presets:
      trigger_pause_status: UNPAUSED
```

- **`presets.tags`** at the top level stamps the six mandatory tags on every job and pipeline of
  every bundle, in every target. The values come from the product's variables, so the tags cannot
  be forgotten or misspelled.
- **`mode: production`** makes the CLI check the target: pipelines must not be in development
  mode, the deploy must come from the target's `git.branch`, and, where no service principal is set
  in `run_as`, the paths must not point at one user and `run_as` and `permissions` must be set.
  Warnings become errors with `bundle validate --strict`, which is what CI runs.
  `mode: development` (the `dev` target) does the opposite: it prefixes names with `[dev <user>]`,
  pauses schedules and triggers, allows concurrent runs, runs pipelines in development mode and
  turns off the deployment lock.
- **`host`** is a literal URL because the CLI must parse it before variables resolve. The values
  come from the Terraform output `bundle_settings` ([Chapter 4](04-infrastructure.md)).
- **`root_path`** is the workspace folder that holds the uploaded files and the deployment state.
  `${workspace.current_user.userName}` is whoever deploys: in CI, the deploy service principal. So
  there is exactly one copy of each bundle per environment, under the deploy SP's home folder.
- **`sync_mode: overwrite`** uploads the bundle's files on every deploy and replaces the previous
  ones. (The other values are `in-place`, for deployments from the workspace UI, and `immutable`
  [PRIVATE PREVIEW], which uploads a read-only snapshot.)
- **`git.branch: main`** makes `bundle deploy -t prod` refuse to run from any other branch. Validate
  still works on pull requests.
- **`run_as`** makes jobs and pipelines run as the environment's **run service principal**, not as
  the identity that deployed them. [Chapter 12](12-governance-security.md) explains the split between the deploy SP and the run
  SP.
- **`presets.trigger_pause_status`** pauses every schedule and trigger in test (CI starts the runs
  it needs) and keeps them active in prod. Development mode pauses them in dev anyway.

The `dev` target sets `default: true` (a command without `-t` uses it) and
`presets.artifacts_dynamic_version: true`, which gives each wheel built in dev a unique version, so
a rebuilt wheel is reinstalled instead of served from cache.

!!! warning "Pitfall"
    Development mode pauses schedules and triggers but **not SQL alerts**. That is why the shared
    variable `alert_pause_status` exists and is `PAUSED` in dev and test. Use it on every alert you
    add (`pause_status: ${var.alert_pause_status}` in the alert's schedule), as the resource
    library's alert does. And never write `pause_status: UNPAUSED` on a job's own schedule or
    trigger: a setting on the resource overrides the preset, so the job would also run on its
    schedule in test. `tests/bundles` checks that automation is paused in test and active in prod.

### `variables.yml`: the conventions

The shared variables encode the naming rules of layer 30, so a product rarely writes a catalog,
schema or warehouse name itself:

```yaml
variables:
  catalog:
    default: ${bundle.target}_${var.domain}
  silver_schema:
    default: silver
  landing_root:
    default: /Volumes/${var.catalog}/landing
  warehouse_id:
    lookup:
      warehouse: ${bundle.target}-etl
  serverless_environment_version:
    default: "6"
  performance_target:
    default: STANDARD
```

- `catalog` derives `prod_sales` from the target and the domain.
- A **lookup** (`lookup: warehouse: <name>`) finds an object's ID by its name when the bundle is
  validated, so no warehouse ID is ever written in YAML. Lookups work for warehouses, clusters,
  cluster policies, jobs, pipelines, service principals and a few other object types; the lookup
  fails if the name matches nothing or more than one object.
- `serverless_environment_version` and `performance_target` give every job the same serverless
  environment and the cheaper performance mode ([Chapter 3](03-foundations.md)).

### `permissions.yml`: who may touch the deployed objects

Permissions control the **workspace objects** a bundle deploys (jobs, pipelines, dashboards,
alerts and the bundle folder), never the data. Data access is Unity Catalog grants from
Terraform.

| Target | Platform admins | Deploy SP | Run SP | Engineers |
|---|---|---|---|---|
| `dev` | `CAN_MANAGE` | | | `CAN_VIEW` on colleagues' copies |
| `test` | `CAN_MANAGE` | `CAN_MANAGE` | `CAN_VIEW` | `CAN_RUN` (rerun and repair) |
| `prod` | `CAN_MANAGE` | `CAN_MANAGE` | `CAN_VIEW` | `CAN_VIEW` |

Why only `CAN_VIEW` for engineers in dev? A dev job runs as the engineer who deployed it.
`CAN_RUN` or `CAN_MANAGE` for the whole group would let anyone run code with a colleague's identity
and data access. A resource can add its own permissions on top, as the dashboard of `sales/orders`
does for its consumers group.

## Variable precedence

When the CLI resolves a variable, it takes the first value it finds, in this order (from the
[Microsoft Learn page on bundle variables](https://learn.microsoft.com/en-us/azure/databricks/dev-tools/bundles/variables)):

```mermaid
flowchart LR
  a["1. --var on the<br/>command line"] --> b["2. BUNDLE_VAR_&lt;name&gt;<br/>environment variable"]
  b --> c["3. .databricks/bundle/&lt;target&gt;/<br/>variable-overrides.json"]
  c --> d["4. targets.&lt;target&gt;.variables"]
  d --> e["5. default of the<br/>top-level variable"]
  e --> f["lookup:<br/>ID resolved by name"]
```

Bundle variables are **deploy-time** values: they are fixed when you deploy. To pass a value to
one run, use a job parameter (`bundle run <key> --params name=value`), not `--var`.

!!! warning "Pitfall"
    A default declared in an **included** file wins over the bundle's own top-level default,
    silently (checked with CLI 1.30, recorded in `bundles/_shared/variables.yml`). If
    `_shared/variables.yml` gave `domain` a default, `domain: {default: sales}` in a product's
    `databricks.yml` would be ignored. So the variables every product must set (`domain`,
    `product`, `cost_center`, `data_classification`, `owner_group`, `engineers_group`,
    `notification_emails`) have **no** default in `_shared`, and the defaulted ones
    (`performance_target`, `timezone`, `warehouse_id`, and so on) are changed per target
    (`targets.<t>.variables.<name>`), on the resource, or with `--var`. `tests/bundles` checks that
    the resolved tags of generated products equal their template answers.

The [Variable precedence section of the bundles README](../../bundles/README.md#variable-precedence)
records the same rule.

## Personal dev schemas

In dev, every engineer deploys their own copy of each bundle. If those copies wrote to the shared
`dev_sales.silver`, two engineers would overwrite each other's tables. So each bundle declares its
own schemas in the dev target and points the schema variables at them:

```yaml
targets:
  dev:
    resources:
      schemas:
        dev_silver:
          catalog_name: ${var.catalog}
          name: ${var.product}_silver
    variables:
      silver_schema: ${resources.schemas.dev_silver.name}
```

- Development mode prefixes the schema name, so the first deploy creates
  `dev_sales.dev_<user>_orders_silver`, and `bundle destroy` drops it again.
- The product is part of the name because all products of a domain share one catalog: two bundles
  declaring the same schema would each claim it. `tests/bundles` checks that generated products
  never collide.
- In test and prod the variables keep their defaults (`silver`, `gold`, `ops`, `bronze_<source>`),
  the shared schemas Terraform created. The conformance check refuses a schema resource outside
  dev.
- Landing volumes are **not** personal: everyone reads the shared dev landing data through
  `landing_root`.

!!! warning "Pitfall"
    Never write the `dev_<user>_` prefix by hand. The CLI derives `<user>` from your user name, and
    a hand-written copy drifts from it. `bundle validate` shows the reference unresolved
    (`${resources.schemas.dev_silver.name}`); `bundle plan -t dev` shows the resolved names.

## The life cycle

### Commands

The CLI runs **inside the bundle folder** and needs a profile. The examples use
`--profile <your-profile>`; pick your own from `databricks auth profiles`.

```bash
cd bundles/sales/orders
databricks bundle validate --strict --profile <your-profile>       # dev; add -t test / -t prod
databricks bundle plan --profile <your-profile>                    # what deploy would change
databricks bundle deploy --profile <your-profile>                  # dev only, from a laptop
databricks bundle run orders_job --profile <your-profile>          # start a run and wait for it
databricks bundle destroy --profile <your-profile>                 # remove your dev copy
```

| Command | What it does |
|---|---|
| `validate` | resolves the configuration for one target and reports errors; `-o json` prints the resolved result; `--strict` turns warnings into errors |
| `plan` | compares the configuration with the deployment state and lists what would be created, updated or deleted |
| `deploy` | builds artifacts, uploads files, creates or updates resources, writes the state |
| `run <key>` | starts a deployed job or pipeline update and waits for it to finish |
| `destroy` | deletes everything the bundle deployed for that target (in dev: your jobs, pipelines and personal schemas) |
| `generate`, `deployment bind` | write YAML for an existing object; attach an existing object to a resource key (adoption, below) |

From the repository root there are two shortcuts. `uv run just validate bundles/sales/orders test`
validates one bundle and target **offline**, as pull requests do: a small fake workspace in
`tests/bundles/fake_workspace.py` answers the few API calls that `validate` makes. And
`uv run just deploy bundles/sales/orders <your-profile>` runs `ci/scripts/bundle-deploy.sh` for
the dev target. The justfile has no deploy recipe for test or prod: CI deploys those.

### What a deploy does

```mermaid
sequenceDiagram
  participant Dev as Engineer or CI
  participant CLI as Databricks CLI
  participant WS as Workspace
  Dev->>CLI: bundle deploy -t <target>
  CLI->>CLI: resolve configuration (includes, target, variables, presets)
  CLI->>CLI: build artifacts (uv build --wheel, when declared)
  CLI->>WS: take the deployment lock (root_path/state; off in development mode)
  CLI->>WS: upload files and artifacts (root_path/files, artifacts)
  CLI->>WS: create or update pipelines, jobs, dashboards, schemas
  CLI->>WS: write the deployment state, release the lock
  Dev->>CLI: bundle run orders_job
  CLI->>WS: start a run (as run_as) and wait for the result
```

The deployment state records which workspace object belongs to which resource key. That record is
how the next deploy knows to *update* job 123 instead of creating a second job. It lives in the
workspace under `root_path`, so it belongs to the deploying identity:

```mermaid
flowchart LR
  subgraph dev["dev"]
    eng["engineer<br/>(OAuth U2M)"] --> dstate["~/.bundle/sales_orders/dev<br/>files + state"]
    dstate --> drun["runs as the engineer"]
  end
  subgraph tp["test and prod"]
    sp["deploy SP<br/>(CI, workload identity federation)"] --> pstate["/Workspace/Users/&lt;deploy SP&gt;/<br/>.bundle/sales_orders/&lt;target&gt;"]
    pstate --> prun["runs as the run SP (run_as)"]
  end
```

!!! warning "Pitfall"
    A deploy that deletes or recreates a resource can lose data: removing a pipeline from a bundle
    deletes the pipeline **and its tables**. The CLI refuses such a deploy in a non-interactive run
    unless `--auto-approve` is given. `ci/scripts/bundle-deploy.sh` passes it only when an operator
    sets the CD pipeline's `allow_destructive` input after reading the list. Read the `bundle plan`
    output before you merge a change that renames a resource key.

### How test and prod are deployed

Nobody deploys test or prod from a laptop. CI validates every changed bundle for every target on
the pull request, deploys it to test after the merge (the reference bundle is also run and checked
by the integration suite), and deploys it to prod from `main` after an approval. `ci/scripts/bundle-deploy.sh` always runs `bundle validate --strict` and the
conformance check before `bundle deploy`. [Chapter 13](13-cicd-testing.md) walks through the workflows.

## The conformance check

`bundle validate` checks that the YAML is well-formed. It does not know the repository's rules.
`ci/scripts/check_bundle_conformance.py` does: it reads the JSON of
`databricks bundle validate -t <target> -o json`, so it sees the *resolved* configuration with the
includes, target overrides and presets applied, and prints one line per violation.

| Rule | Why |
|---|---|
| test and prod run as a service principal (`run_as`) | production code never runs as a person |
| every job and pipeline carries the six mandatory tags | cost attribution and ownership ([Chapter 14](14-operations.md)) |
| classic compute needs a `classic_compute_reason` tag | serverless is the default; exceptions are explained ([Chapter 3](03-foundations.md)) |
| a job with serverless tasks sets `performance_target` | without it the job runs in the costlier `PERFORMANCE_OPTIMIZED` mode |
| every pipeline publishes an `event_log` | expectations, lineage and update history become queryable tables |
| no Terraform-owned resource types (`catalogs`, `external_locations`, `secret_scopes`, `cluster_policies`, `sql_warehouses`, `clusters`, ...) | security boundaries and shared objects belong to `infra/` |
| `schemas` only in dev | shared schemas come from Terraform; dev may create personal ones |
| with `--require-budget-policy`: a `budget_policy_id` | opt-in once serverless usage policies [PUBLIC PREVIEW] are set per environment |

Lakeflow Connect gateway pipelines are exempt from the serverless and event-log rules, because a
gateway always runs on classic compute in the workspace's VNet. `tests/bundles/test_bundles.py`
runs the check on every bundle for every target, offline, on each pull request.

## Creating a new data product

New products are generated, not copied. The template in `templates/data-product` asks for the
domain, product name, source system, groups, cost center, data classification, ingestion pattern
(`autoloader`, `lakeflow-connect`, `jdbc`, `rest`, `metadata-driven` or `none`) and the options
that depend on it, then writes a complete bundle:

```bash
uv run just new-product sales <your-profile>
# runs: databricks bundle init templates/data-product --output-dir bundles/sales
```

The result validates for every target and contains the resources, the product's code and unit
tests, a README, a `CODEOWNERS` line and a CI path snippet to add ([Chapter 15](15-walkthroughs.md) walks through it). The
patterns that use the shared library (`jdbc`, `rest` and `metadata-driven`) also get the
`dataplatform` wheel as an artifact; the Auto Loader pattern of `sales/orders` needs none.

Before the first deploy, the platform team adds the domain and source to Terraform layer 30, which
creates the catalog, the schemas, the landing volume and the grants ([Chapter 4](04-infrastructure.md) and the
[add a domain](../how-to/add-domain.md) guide).

!!! note "The code differs from the bundles README"
    The "Creating a data product" section of [`bundles/README.md`](../../bundles/README.md#creating-a-data-product)
    lists three ingestion patterns (Auto Loader, Lakeflow Connect or none). The template schema,
    `templates/data-product/databricks_template_schema.json`, offers six: it also generates `jdbc`,
    `rest` and `metadata-driven` products. The
    [template README](../../templates/data-product/README.md) is the complete reference.

## The resource library

`bundles/_shared/resource-library/` is a bundle of copy-ready snippets, one file per resource type
or pattern: a multi-task DAG, `for_each`, conditions and `run_job`, file-arrival and table-update
triggers, SQL tasks, a continuous job around a streaming pipeline, Lakeflow Connect (gateway and
ingestion pipeline), the classic-compute exception, a dashboard, an alert and a managed volume. It
is validated and conformance-checked on every pull request like the other bundles, so a snippet you
copy is known to pass, but it is never deployed. Its [README](../../bundles/_shared/resource-library/README.md)
lists the files and what each shows.

## Adopting existing jobs and pipelines

A job created by hand, or by a migration tool, can be brought under a bundle without recreating it.
The job keeps its ID and run history; a pipeline keeps its tables. In outline:

1. **Generate** the YAML from the existing object, with `databricks bundle generate job
   --existing-job-id <id> --key <key>` (or `pipeline`, `dashboard`, `alert`), and align it with the
   conventions: shared variables, tags, serverless environment, performance mode.
2. **Open a pull request** with the generated YAML, like any change.
3. **Bind** the resource key to the existing object in test or prod through the `bundle-bind`
   workflow (an Azure DevOps pipeline of the same name exists too), which runs
   `ci/scripts/bundle-bind.sh` from `main` as the target's deploy SP. The plan it prints must show
   `update` or no change for that key, never `create` or `delete`.

!!! warning "Pitfall"
    Never bind with your own profile. The binding is part of the deployment state, which lives under
    the deploying identity's `root_path`. A bind made as you lands in your folder; the next CI
    deployment, as the deploy SP, does not see it and creates a second job.

The [adopt an existing job](../how-to/adopt-existing-job.md) guide has the full steps and who runs
each one. The `bundle-bind` workflow is **built, not yet run**.

## Key takeaways

- A bundle is a folder with `databricks.yml`, resource YAML and source code; the CLI resolves it
  for one target and deploys it through the APIs (`engine: direct`).
- `bundles/_shared/targets.yml`, `variables.yml` and `permissions.yml` are included by every
  bundle and never copied. They define the three targets, the identities, the mandatory tags, the
  naming conventions and who may touch the deployed objects.
- An included default beats a bundle's own default, so the values a product must set have no
  shared default.
- Dev deploys are personal (names, schemas, state and identity are the engineer's); test and prod
  are deployed only by CI as the deploy SP and run as the run SP.
- `bundle validate --strict` plus `check_bundle_conformance.py` run before every deploy; read
  `bundle plan` before you remove or rename a resource.
- Generate new products from the template, copy patterns from the resource library, and adopt
  existing jobs through the bind workflow, never with your own profile.
- Next, [Chapter 7](07-shared-library.md) opens the shared library that the bundles install.
