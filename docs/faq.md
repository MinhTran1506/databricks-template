# FAQ

Short answers, with links to where the template decides or does it. For error messages, see
[troubleshooting](troubleshooting.md); for terms, the [glossary](reference/glossary.md).

## Platform and architecture

### Why a VNet-injected workspace rather than a serverless workspace?

Azure Databricks also offers serverless workspaces (no VNet injection, default storage, serverless
compute only). The template recommends a VNet-injected Premium workspace with serverless as the
default compute instead, because:

1. The Lakeflow Connect ingestion gateway runs on classic compute and must reach on-premises SQL
   Server or Oracle over ExpressRoute or VPN, which needs a VNet you control.
2. The documented classic fallbacks (JDBC extraction, SAP or legacy drivers, init scripts) need
   classic compute in your network.
3. Every environment keeps one network model, the spoke workspace of the Security Reference
   Architecture.

A serverless workspace fits an analytics-only business unit (SQL warehouses and dashboards, no
on-premises sources). The template documents that option and does not build it
([networking](architecture/networking.md), [compute](decisions/compute.md)).

### Why serverless compute by default?

No clusters to size, patch or keep warm, and cost is still attributed per product: every job and
pipeline carries the mandatory bundle tags. Serverless usage records carry only the tags of a usage
policy ([PUBLIC PREVIEW]), so the cost views `v_cost_daily` and `v_untagged_cost` attribute
serverless usage through the tags of its job or pipeline in `system.lakeflow`, which holds this
region's workspaces ([platform observability](../bundles/platform-observability/README.md)).
Classic compute stays for what serverless cannot run (the
Lakeflow Connect gateway, custom native libraries, GPUs), under a Terraform cluster policy and with
a `classic_compute_reason` tag that the conformance check requires
([compute](decisions/compute.md), [cost controls](operations/cost-controls.md)).

### Why Terraform and bundles, not one tool?

They own different things. Terraform (`infra/`, the platform team, approvals per environment)
creates what is slow-changing, shared or security-relevant: network, workspaces, identities,
catalogs, schemas, grants, storage credentials, secret scopes, warehouses and cluster policies.
Bundles (`bundles/`, each product team) deploy what changes with the code: jobs, pipelines,
dashboards and alerts. Bundles could manage some platform objects too; the conformance check
refuses them so that security boundaries stay in one place
([Terraform or bundles](decisions/terraform-vs-bundles.md)).

### Can we add a second region?

Yes, as a second set of environments. Unity Catalog has one metastore per region: each
environment's `common.tfvars` sets `location`, layer 20 looks up the region's metastore, and layer
15 creates one (`metastores`) only if the region has none. Sharing data across regions would go
through Delta Sharing, which the template does not build
([environments](architecture/environments.md), [add an environment](how-to/add-environment.md)).

### Why one catalog per domain and environment?

Catalogs `<env>_<domain>` (such as `prod_sales`) give each domain its own ownership and grants and
keep the environment in every name. Each catalog is isolated and bound to its environment's
workspace, so a prod catalog cannot be used from the dev workspace even with a wrong grant
([catalogs and schemas](decisions/catalog-strategy.md), [Unity Catalog](architecture/unity-catalog.md)).

## Data and governance

### What replaces the Hive metastore and DBFS mounts?

Unity Catalog. Every table lives in a Unity Catalog catalog and every file in a volume
(`/Volumes/<catalog>/landing/<source>`), so one set of grants, lineage and audit covers all data;
the Hive metastore and DBFS mounts they replace sat outside that governance, and a mount shared its
credentials with every user of the workspace. Layer 30 turns off legacy DBFS and legacy access in
each workspace (`workspace_settings.disable_legacy_dbfs`, `disable_legacy_access`). During a
migration, read-only external locations (`additional_external_locations`) replace mounts for the
legacy ADLS containers ([medallion](architecture/medallion.md),
[Unity Catalog](architecture/unity-catalog.md)).

### Where do secrets live?

In Azure Key Vault, one per environment (layer 10). Layer 30 creates a Key Vault-backed secret
scope with the same name in every environment (`keyvault`); the run service principal reads it, and
engineers only in dev. Code reads secrets through
[dataplatform.common.secrets](../src/dataplatform/src/dataplatform/common/secrets.py). Connection
secrets for Lakehouse Federation and Lakeflow Connect are read by Terraform with an ephemeral
resource and sent through a write-only argument, so they never reach the state. CI holds no
secrets at all (federated credentials), and engineers sign in with OAuth: layer 30 disables
personal access tokens (`workspace_settings.disable_personal_access_tokens`). To rotate a
connection password, update Key Vault and bump `secret_version`
([access model](governance/access-model.md), [Day-2 changes](../infra/README.md#day-2-changes)).

### How are preview features controlled?

Three ways:

- Every file that uses a feature that is not generally available marks it (`[PUBLIC PREVIEW]`,
  `[PREVIEW]`, `[BETA]`, `[STATUS UNCONFIRMED]`), and the
  [feature-status register](reference/feature-status.md) lists each one with its status, check
  date, official source and the files that use it.
- Preview features are off in prod by default (design §11 item 21): serverless usage policies are
  enabled in dev and test and not in prod
  ([prod values](../infra/envs/prod/20-databricks-account.tfvars)), and the conformance check
  requires `budget_policy_id` only when it runs with `--require-budget-policy`.
- The exception is the pipeline `environment` [PREVIEW], which installs the shared library on
  serverless pipelines: data products generated with the `rest` or `metadata-driven` ingestion
  pattern use it in prod too. Confirm its register row before such a product's first prod
  deployment.

### Why is dbt not the default?

Lakeflow Spark Declarative Pipelines give streaming tables, AUTO CDC and expectations; dbt models
run as batch SQL on a warehouse without them. dbt is optional: keep it for existing models that a
team maintains, often the reporting layer of a Synapse migration, on the gold tables. The reference
[dbt job](../bundles/reference/resources/dbt.job.yml) runs `src/dbt` with a `dbt_task`, and data
products get the same with the template's `include_dbt` answer. Delete the job, `src/dbt` and
`tests/contract/test_dbt_project.py` if no team uses dbt
([pipeline, job or dbt](decisions/orchestration.md)).

## Development

### Why do my dev deployments write to personal schemas?

So that two engineers never overwrite each other's tables. A bundle declares its dev schemas under
`targets.dev.resources.schemas`, and development mode names them `dev_<user>_<product>_<layer>`:
the first `databricks bundle deploy` creates them and `databricks bundle destroy` drops them. Never
write the prefix by hand. Landing volumes are shared: everyone in dev reads the same landing data
([personal dev schemas](../bundles/README.md#personal-dev-schemas)).

### Can I deploy to test or prod from my laptop?

No. `uv run just deploy <bundle> <your-profile>` deploys to your dev target only; test and prod are
deployed by CI from `main`, as the environment's deploy service principal, prod after an approval.
Shared dev is a manual CD run from any branch ([CI/CD](../ci/README.md)).

### Which commands do I run locally?

The same ones CI runs: `uv run just` lists the recipes (`setup`, `lint`, `test`, `validate`,
`deploy`, `new-product`, `tf-plan`, `integration`, `docs`, `docs-serve`), and each calls a script
in `ci/scripts` or the Databricks CLI with the profile you name
([developer tooling](../ci/README.md#developer-tooling)).

## CI/CD

### Why are there two CI options?

Companies run either GitHub or Azure DevOps. Both options run the same stages with the same
scripts, so they behave alike; keep the one of your platform and delete the other
([choose one option](../ci/README.md#choose-one-option)). The GitHub option needs GitHub
Enterprise Cloud: on other plans, environments with required reviewers, which the approvals need,
are available only in public repositories ([GitHub Actions](../ci/README.md#github-actions)).

### Why does CD deploy what changed since the last successful run?

So that nothing is lost: a failed run, a rejected or timed-out approval, or a run that a newer one
replaced leaves its changes in the next diff. For the same reason a re-run of a run of `main` is
refused: it would deploy its older commit over a newer successful run
([change detection](../ci/README.md#change-detection)).

### Why do some CI jobs need self-hosted runners?

Workspaces and the Terraform state are private (Private Link, firewalled storage). Offline jobs
run on hosted runners; the jobs that reach a workspace or the state run on ephemeral self-hosted
runners in the VNet, split into dev and release groups ([runners](../ci/README.md#runners)).

## Migration

### Why our own reconciliation for Synapse rather than Lakebridge Reconcile?

Synapse is not a supported Lakebridge Reconcile source. The
[reconciliation bundle](../migration/reconciliation/README.md) reads each Synapse table in place
through Lakehouse Federation (foreign catalog `<env>_synapse_dw`) and compares it with the migrated
table per wave, cheapest check first (`counts`, `aggregates`, `column_hashes`, then `rows`), into
`<env>_platform.reconciliation.reconciliation_results`. Lakebridge Reconcile is used for SQL Server
and Oracle sources that bypass Synapse ([reconciliation](migration/reconciliation.md),
[Lakebridge](../migration/lakebridge/README.md)).

### Does the migration switch everything at once?

No: it moves one wave at a time, a domain's slice of pipelines, tables and reports. Each wave is
assessed, converted, landed, read through Lakehouse Federation, run in parallel and reconciled,
then its Power BI models switch and its ADF and Synapse objects are removed. ADF can keep
orchestrating and call migrated jobs in the meantime (the hybrid phase)
([phased approach](migration/phased-approach.md),
[cutover checklist](../migration/cutover/checklist.md)).

## Documentation

### Can the documentation site be published?

Optionally. On GitHub, set the repository variable `DOCS_PUBLISH` to `true` to publish to GitHub
Pages from `main`; a Pages site of a private repository is restricted to its readers only on
GitHub Enterprise Cloud, otherwise it is public. Azure DevOps publishing is not automated
([documentation site](../ci/README.md#documentation-site)).

### Why MkDocs 1.6 with Material, now that Material is in maintenance mode?

Material for MkDocs receives critical bug and security fixes until 2027-05-05, MkDocs 2.0 is not
compatible with it, and its successor Zensical (0.x) reads `mkdocs.yml` but does not yet support
the `hooks` this site depends on (`docs/hooks/repository.py`). The register tracks these rows
([feature status](reference/feature-status.md)).
