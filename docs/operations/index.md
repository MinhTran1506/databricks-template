# Operations

Running the platform day to day: what watches it, what keeps its cost down, and what to do when
something breaks. Nothing here is a manual setup: the monitoring is a bundle, the guardrails are
Terraform, and a fix reaches test and prod through a pull request and CD like any other change.

| Page | Covers |
|---|---|
| [Observability](observability.md) | the `platform-observability` bundle: system-table views, data quality results, data quality monitoring, the dashboard, SQL alerts; job and pipeline notifications; what is not covered yet |
| [Cost controls](cost-controls.md) | serverless and its performance mode, usage policies and budgets, mandatory tags, cluster policies, SQL warehouse sizing, materialized view refreshes, the cost views |
| [Runbooks](runbooks.md) | failed job run, failed pipeline update, full refresh, backfill, reconciliation failure, deployment rollback, approvals, Terraform state, secret rotation |

## Who operates what

| Area | Owner | Defined in | Changed through |
|---|---|---|---|
| Cost and reliability views, dashboard, alerts, DQ collector | platform team (`grp-dbx-platform-admins`) | [bundles/platform-observability](../../bundles/platform-observability/README.md) | pull request, CD |
| SQL warehouses, cluster policies, secret scopes, system schemas and their readers | platform team | [layer 30](../../infra/layers/30-databricks-workspace/main.tf), `infra/envs/<env>/30-databricks-workspace.tfvars` | pull request, Terraform pipeline |
| Usage policies and account budgets | platform team | [layer 20](../../infra/layers/20-databricks-account/main.tf), `infra/envs/<env>/20-databricks-account.tfvars` | pull request, Terraform pipeline |
| CI/CD pipelines, approvals, runners | platform team | [ci/README.md](../../ci/README.md) | pull request; settings in GitHub or Azure DevOps |
| A data product's jobs, pipelines, notifications, rule sets | the product team (its `owner_group`) | `bundles/<domain>/<product>` ([example](../../bundles/sales/orders/README.md)) | pull request, CD |
| Reconciliation jobs of the migration waves | migration team | [migration/reconciliation](../../migration/reconciliation/README.md) | pull request, CD |

Code owners follow the same split ([.github/CODEOWNERS](../../.github/CODEOWNERS), or required
reviewers per path on Azure DevOps): see [Pull requests](../standards/pull-requests.md).

## What each identity may do

Workspace permissions on deployed jobs, pipelines, dashboards and alerts come from
[bundles/_shared/permissions.yml](../../bundles/_shared/permissions.yml); data access comes from
Unity Catalog grants in Terraform layer 30 ([access model](../governance/access-model.md)).

| Target | Engineers | Platform admins | Runs as |
|---|---|---|---|
| `dev` | full control of what they deploy themselves; view others' copies | manage | the engineer who deployed |
| `test` | run and repair (integration runs), change only through Git | manage | the run service principal |
| `prod` | view only | manage: reruns and repairs go through the platform team or CI | the run service principal |

The runbooks say which steps need the platform team in prod.

## Signals

| Signal | Sent by | To |
|---|---|---|
| job failure, run over its duration warning | each job's `email_notifications` | the bundle's `notification_emails` (distribution lists) |
| pipeline update or flow failure | each pipeline's `notifications` | the bundle's `notification_emails` |
| failed job runs, daily cost, untagged cost | SQL alerts of `platform-observability` (prod; paused in dev and test) | the notification destination `alert_destination_id` (e-mail, Microsoft Teams or an ITSM webhook) |
| monthly spend of a workspace | account budget (layer 20) | `usage_policies.budget.alert_emails` |
| trends, failures, data quality | dashboard `platform_overview` | whoever opens it |

The values behind these signals (`notification_emails`, `alert_destination_id`, the cost
thresholds, `system_table_readers`, the budget's addresses) are `<<FILL_ME>>` until set: they are
listed in the [configuration reference](../reference/configuration.md#values-to-fill-in) and in the
bundle's [values to fill in](../../bundles/platform-observability/README.md#values-to-fill-in).
