# Bundles

Every job, pipeline, dashboard and alert is deployed by a **Declarative Automation Bundle** (DAB):
YAML plus source code, validated in CI and deployed by a service principal. Nothing is created by
hand in test or prod.

Terraform (`infra/`) owns the platform: catalogs, schemas, volumes, grants, external locations,
secret scopes, cluster policies, SQL warehouses, service principals. Bundles own what runs on it.
`ci/scripts/check_bundle_conformance.py` rejects a bundle that declares Terraform-owned resource types.

## Structure

```text
bundles/
├── _shared/                     # included by every bundle — never copied
│   ├── targets.yml              # dev / test / prod: hosts, modes, run_as, mandatory tags
│   ├── variables.yml            # naming conventions: catalog, schemas, warehouse, policies, emails
│   ├── permissions.yml          # who may view / run / manage deployed objects, per target
│   └── resource-library/        # copy-ready snippets of every resource type (validated, never deployed)
├── platform-observability/      # platform team: cost, job and pipeline health views, dashboard, alerts
└── <domain>/<product>/          # one bundle per data product, generated from templates/data-product
    ├── databricks.yml
    ├── resources/*.yml
    ├── src/
    └── tests/
```

A product's `databricks.yml` includes the shared files (`../../_shared/*.yml`) and sets only what
is specific to it: `domain`, `product`, `cost_center`, `owner_group`, `engineers_group`, and its
own variables. Everything else (catalog `<target>_<domain>`, warehouse `<target>-etl`, tags,
permissions, identities) follows from the convention.

One bundle lives outside this folder: `migration/reconciliation`, the migration toolkit's
reconciliation jobs (one per wave, for the length of the migration). It includes the same shared
files (`../../bundles/_shared/*.yml`), and the bundle tests cover it like the others.

Requirements: Databricks CLI **≥ 1.30.0, < 2.0.0** (pinned in every bundle), the **direct**
deployment engine (`bundle.engine: direct`). The Terraform deployment engine was removed in CLI 1.20;
bundles deployed with it by an older CLI are migrated automatically on the next `bundle deploy`.

## Targets and identities

| Target | Mode | Who deploys | Runs as | Schedules | Workspace folder |
|---|---|---|---|---|---|
| `dev` (default) | development | each engineer, from a laptop | the engineer | paused | `~/.bundle/<bundle>/dev` |
| `test` | production | CI, deploy service principal | run service principal | paused; CI starts runs | deploy SP home `/.bundle/<bundle>/test` |
| `prod` | production | CI from `main`, after approval | run service principal | active | deploy SP home `/.bundle/<bundle>/prod` |

- **Development mode** prefixes job and pipeline names with `[dev <user>]`, pauses schedules and
  triggers, runs pipelines in development mode and prefixes bundle-managed schemas with
  `dev_<user>_`. It does **not** pause SQL alerts, so `alert_pause_status` is `PAUSED` in dev and test.
- **Production mode** checks that `run_as` is set, the root path is not shared and the run identity
  has a permission on the bundle. It reports a missing one as a warning; `bundle validate --strict`
  (what CI runs) turns the warnings into errors. `prod` deploys only from `main` (`git.branch`;
  any other branch is an error unless `--force` is given, which CI never does).
- **Authentication** is OAuth only, never personal access tokens:
  - engineers: `databricks auth login --host <dev host>` (U2M OAuth);
  - CI: workload identity federation (GitHub Actions OIDC / Azure DevOps service connection) for the
    deploy service principal (see `ci/`).
- **Permissions** (`_shared/permissions.yml`): platform admins `CAN_MANAGE` everywhere; engineers
  `CAN_VIEW` on other people's dev copies (each engineer manages what they deploy), `CAN_RUN` in
  test, `CAN_VIEW` in prod; the run SP `CAN_VIEW`. `CAN_MANAGE` for all engineers in dev would let
  anyone change a colleague's job and run code as that colleague. They cover
  workspace objects only. Data access is Unity Catalog grants, managed by Terraform.

### Values to fill in

All values come from Terraform layer 30 (`terraform -chdir=infra/layers/30-databricks-workspace output bundle_settings`, run once per environment).

| Where | Value | Source |
|---|---|---|
| `_shared/targets.yml` `targets.<env>.workspace.host` | workspace URL | `bundle_settings.host` |
| `_shared/targets.yml` `run_as_service_principal` | run SP application ID | `bundle_settings.run_as_service_principal` |
| `_shared/targets.yml` `deploy_service_principal` | deploy SP application ID | `bundle_settings.deploy_service_principal` |
| `_shared/variables.yml` `platform_admins_group` | platform team Entra ID group | your directory |
| `_shared/variables.yml` `timezone` | schedule time zone | e.g. `Europe/Amsterdam` |
| each product: `cost_center`, `data_classification`, `owner_group`, `engineers_group`, `consumers_group`, `notification_emails` | product values | product owner |
| each product (optional): `budget_policy_id` | serverless usage policy | layer 20 output `usage_policy_ids` |
| bundles with alerts: `alert_destination_id` | notification destination ID | workspace admin: Settings > Notifications |

Every placeholder is marked `<<FILL_ME>>`: `grep -rn "<<FILL_ME>>" bundles/`.

### Variable precedence

A default declared in an included file (`_shared/variables.yml`) is **not** replaced by a bundle's
own top-level `variables.<name>.default`; the included default wins without a warning (checked with
CLI 1.30). Therefore:

- variables each product must set (`domain`, `product`, `cost_center`, `data_classification`,
  `owner_group`, `engineers_group`, `notification_emails`) have **no** default in `_shared`;
- the defaulted shared variables (`timezone`, `performance_target`, `warehouse_id`, ...) are changed
  per target (`targets.<t>.variables.<name>`), on the resource itself, or with `--var`;
- `tests/bundles` asserts that the resolved tags of generated products equal their answers.

## Personal dev schemas

In dev, every engineer writes to their own schemas, so two people never overwrite each other's
tables. A bundle declares its schemas under `targets.dev.resources.schemas` and points the schema
variables at them:

```yaml
targets:
  dev:
    resources:
      schemas:
        dev_silver:
          catalog_name: ${var.catalog}
          name: ${var.product}_silver     # development mode deploys it as dev_<user>_<product>_silver
    variables:
      silver_schema: ${resources.schemas.dev_silver.name}
```

- In test and prod the variables keep their defaults (`silver`, `gold`, `ops`, `bronze_<source>`),
  the shared schemas Terraform created.
- In dev the first `bundle deploy` creates `dev_<user>_<product>_silver` etc. and `bundle destroy`
  drops them. Engineers have `CREATE SCHEMA` on dev catalogs (layer 30).
- The product in the name matters: bundles of one domain share a catalog, and two bundles that
  declare the same schema name would each claim it (the second deploy fails, a destroy drops the
  other's tables). `tests/bundles` checks that generated products never collide.
- `bundle validate` shows the reference unresolved. `bundle plan -t dev` shows the resolved names.
- Never write the prefix by hand. The CLI derives `<user>` from the user name, and a hand-written
  copy drifts from it.
- Landing volumes are not personal: developers read the shared dev landing data (`landing_root`).

## Creating a data product

```bash
databricks bundle init templates/data-product --output-dir bundles/<domain>
```

The template asks for the domain, product name, source system, owner and engineer groups, cost
center, data classification, ingestion pattern (Auto Loader, Lakeflow Connect or none) and whether
to add a dashboard. It generates a bundle that validates for every target, plus unit tests, a README,
a `CODEOWNERS` line and the CI path filter to add. `bundles/sales/orders` is a generated example.

Before the first deploy, the platform team adds the domain to Terraform layer 30, which creates the
catalog, schemas, landing volume and grants.

## Validate, deploy, run

```bash
cd bundles/<domain>/<product>
databricks bundle validate --strict              # dev; add -t test / -t prod to check the others
databricks bundle plan                           # what deploy would create, update or delete
databricks bundle deploy                         # dev only from a laptop
databricks bundle run <job_key>                  # e.g. orders_job
databricks bundle destroy                        # remove your dev copy (jobs, pipelines, personal schemas)
```

Test and prod are deployed by CI only:

1. **On a pull request:** validate with `--strict` for all targets and run the conformance check.
2. **On merge:** deploy and run in `test`.
3. **After approval:** deploy to `prod`.

The conformance check (`python ci/scripts/check_bundle_conformance.py <validate.json> --target <t>`) enforces:

- `run_as` is a service principal in test and prod;
- mandatory tags `cost_center`, `domain`, `product`, `owner`, `environment`, `data_classification`
  (set once in `_shared/targets.yml` `presets.tags`);
- serverless by default: a classic job cluster or classic pipeline needs a `classic_compute_reason` tag;
- a job with serverless tasks sets its performance mode
  (`performance_target: ${var.performance_target}`);
- every pipeline publishes an `event_log` (Lakeflow Connect gateways are exempt from this and the
  serverless rule);
- no Terraform-owned resource types, and schemas only in dev (the personal schemas);
- with `--require-budget-policy`, a `budget_policy_id`: opt in once usage policies
  ([PUBLIC PREVIEW]) are set per environment (layer 20 `usage_policies`).

## Adopting existing jobs and pipelines

Jobs and pipelines created by hand (or by a migration tool) can be brought under a bundle without
recreating them: a job keeps its ID and run history, a pipeline its tables. In short
([adopt an existing job](../docs/how-to/adopt-existing-job.md) has the steps, their order and who
runs them):

- **Generate** the YAML from the existing object, without `--bind`:

  ```bash
  databricks bundle generate job --existing-job-id <job_id> --key <job_key> \
    --download-spark-python-files
  databricks bundle generate pipeline --existing-pipeline-id <pipeline_id> --key <pipeline_key>
  # (also: bundle generate dashboard | alert | app)
  ```

  It writes the whole definition but downloads only notebooks and (with
  `--download-spark-python-files`) Python files; wheels, SQL files and dbt projects that live
  elsewhere are added by hand. Align the YAML with the conventions (shared variables, tags,
  serverless environments, performance mode) before the pull request.
- **Bind** in test or prod only through the `bundle-bind` workflow (Azure DevOps: pipeline), which
  runs `ci/scripts/bundle-bind.sh` from `main` as the target's deploy service principal. The
  deployment state lives under the deploying identity's `root_path` (`_shared/targets.yml`): a
  bind with your own profile lands in your folder, and the next CI deployment creates a second
  job. The plan it prints must show `update` (or no change) for the key, never `create` or
  `delete`. Dev has no binds: each engineer's deploy creates a fresh copy.
- **Release** a resource without deleting it: the same workflow with the resource ID `unbind`.

## Resource library

`_shared/resource-library/` holds a validated snippet for every resource type and pattern: multi-task
DAG, for-each, conditions, file-arrival and table-update triggers, SQL / dashboard / alert tasks, a
continuous job wrapping a streaming pipeline, Lakeflow Connect, the classic-compute exception,
dashboards, alerts and volumes. See its README for the full list.
