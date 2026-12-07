# Production readiness

The checklist a data product passes before its first deployment to prod, and again after a change
that alters what it delivers. The product team works through it; the reviewers of the pull request
that enables prod (`deploy: [test, prod]` in `ci/bundle-paths.yml`) check it. Paste it into that
pull request and tick each item, or say why it does not apply.

`<domain>` and `<product>` stand for the product's folder `bundles/<domain>/<product>`.

## Ownership and tags

- [ ] The product's team owns its folder: the line of `CODEOWNERS.snippet` is in
  [.github/CODEOWNERS](../../.github/CODEOWNERS) (Azure DevOps: the folder is in the branch policy's
  required reviewers), and the snippet files are deleted ([pull requests](pull-requests.md#code-owners-and-reviewers)).
- [ ] No `<<FILL_ME>>` is left in the product: `grep -rn "<<FILL_ME>>" bundles/<domain>/<product>`
  prints nothing ([configuration reference](../reference/configuration.md)).
- [ ] The tags carry real values: `owner` is the accountable group, `cost_center` the one charged,
  `data_classification` the highest class the product holds
  ([tagging and classification](../governance/tagging-classification.md)).
- [ ] The domain and its source system exist in Terraform layer 30 (`domains`), applied in test and
  prod ([add a domain](../how-to/add-domain.md)).

## Code and tests

- [ ] `uv run just lint` passes, and the product's unit tests pass in its folder
  (`uv run --group dev pytest`): CI does not run them ([coding standards](coding.md#tests)).
- [ ] Transformations are pure functions with tests; pipeline files only wire them
  ([coding standards](coding.md#python)).
- [ ] No catalog, schema, path or secret name is written in code: they come from bundle variables
  per target ([coding standards](coding.md#python)).
- [ ] The bundle validates and conforms for every target:
  `uv run just validate bundles/<domain>/<product> prod` (and `dev`, `test`) passes
  ([check_bundle_conformance.py](../../ci/scripts/check_bundle_conformance.py)).
- [ ] The product is registered in [ci/bundle-paths.yml](../../ci/bundle-paths.yml) with all the
  paths it uses and `deploy: [test, prod]` ([change detection](../../ci/README.md#change-detection)).
- [ ] It ran end to end in dev on representative data, and in test after CD deployed it.

## Data quality

- [ ] Every silver table has expectations, from a rule set or an inline key check, each rule's
  action chosen as the standard says ([actions](data-quality.md#actions-warn-drop-or-fail)).
- [ ] The data owner agreed the `drop` and `fail` rules, in the pull request.
- [ ] Every rule has a test case that breaks it ([data quality tests](data-quality.md#tests)).
- [ ] The pipeline publishes its event log to the ops schema, and its results appear on the
  dashboard's Data quality page in test ([observability](../operations/observability.md#data-quality-results)).

## Operations and alerts

- [ ] Prod `notification_emails` is a distribution list the team reads; the job mails on failure
  and on its duration warning ([notifications](../operations/observability.md#job-and-pipeline-notifications)).
- [ ] The trigger or schedule, `timeout_seconds`, the `health` rule, `max_concurrent_runs` and
  queueing fit how the source delivers
  ([orders.job.yml](../../bundles/sales/orders/resources/orders.job.yml) is the generated shape).
- [ ] Every task that retries is safe to run twice (AUTO CDC, `replaceWhere`, MERGE, a watermark
  that moves only after success), and the team knows the [failed job run](../operations/runbooks.md#failed-job-run)
  and [failed pipeline update](../operations/runbooks.md#failed-pipeline-update) runbooks.
- [ ] The README names the tables a full refresh would lose data for (a source with a retention
  limit) and the tables to refresh after each kind of change
  ([pipeline full refresh](../operations/runbooks.md#pipeline-full-refresh)).
- [ ] A streaming table fed by Event Hubs or Kafka whose source retention is shorter than the
  table's history sets the table property `pipelines.reset.allowed = false`, so a full refresh
  cannot wipe data the source can no longer replay
  ([pipeline properties](https://learn.microsoft.com/en-us/azure/databricks/ldp/properties)). The
  reference s04 bronze does not set it: it holds sample events, so a full refresh stays allowed.
- [ ] The team knows how to reload a date range ([run a backfill](../how-to/run-backfill.md)).

## Security and access

- [ ] Prod runs as the run service principal and engineers only view prod resources, from the shared
  [targets.yml](../../bundles/_shared/targets.yml) and [permissions.yml](../../bundles/_shared/permissions.yml),
  not overridden in the product.
- [ ] Consumers read through Unity Catalog grants from layer 30 (`analysts_group`,
  `extra_catalog_grants`), not through workspace permissions ([access model](../governance/access-model.md)).
- [ ] Secrets are in the environment's Key Vault and read through the `keyvault` scope or a Unity
  Catalog connection; none in code, variables or job parameters
  ([secret rotation](../operations/runbooks.md#secret-rotation)).
- [ ] Sensitive columns are classified and protected (governed tags, column masks or row filters
  where needed), the quarantine table included
  ([tagging and classification](../governance/tagging-classification.md)).
- [ ] Every preview feature the product uses in prod is accepted for prod: pipeline environments
  (the `rest` and `metadata-driven` patterns) need their register row confirmed first
  ([feature status](../reference/feature-status.md)).

## Cost

- [ ] Jobs and pipelines are serverless; classic compute only with `classic_compute_reason`
  ([serverless by default](../operations/cost-controls.md#serverless-by-default)).
- [ ] The performance mode is a decision: the generated job runs in `STANDARD`
  (`performance_target: ${var.performance_target}`); set
  `targets.prod.variables.performance_target: PERFORMANCE_OPTIMIZED` where minutes of start-up
  break the product's freshness target ([cost controls](../operations/cost-controls.md)).
- [ ] Gold materialized views refresh incrementally: row tracking on their sources, no
  expectations that prevent it (none on a view they read, no `drop` expectation with `NOT NULL`
  columns), `planning_information` in the event log checked after a test run
  ([materialized views](../operations/cost-controls.md#materialized-views-incremental-refresh-on-serverless)).
- [ ] `budget_policy_id` is set per target where usage policies are enabled
  ([usage policies](../operations/cost-controls.md#usage-policies-and-budgets)).
- [ ] A week after the first prod run, the product's cost shows under its tags in `v_cost_daily`,
  and none of it in `v_untagged_cost` ([cost views](../operations/cost-controls.md#cost-views-and-alerts)).

## Documentation

- [ ] The product README says what the product delivers, its tables, how to run, recover and change
  it, and what is still to fill in, like [sales/orders](../../bundles/sales/orders/README.md).
- [ ] The README is a page of the site: listed in `extra.repository.pages` and the nav of
  `mkdocs.yml` ([add a page](documentation.md#add-a-page)).
- [ ] Preview features the product uses carry their flag, and the product's files are in the
  register's "Used in" ([status flags](documentation.md#status-flags-and-the-register)).
- [ ] `uv run just docs` passes.
