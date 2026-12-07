# sales / orders

Data product generated from `templates/data-product`.

| | |
|---|---|
| Owner | `grp-dbx-sales-owners` |
| Engineers | `grp-dbx-sales-engineers` |
| Consumers | `grp-dbx-sales-analysts` |
| Cost center | `CC-1234` |
| Classification | `confidential` |
| Source | `crm` (autoloader) |

## Data flow

| Layer | Table | Built by |
|---|---|---|
| landing | `/Volumes/<env>_sales/landing/crm/orders/` (json files) | ADF / the source system |
| bronze | `<env>_sales.bronze_crm.orders` | `src/pipeline/transformations/bronze.py` (Auto Loader, append-only) |
| silver | `<env>_sales.silver.orders` | `silver.py` (AUTO CDC, latest row per `order_id` by `updated_at`) |
| gold | `<env>_sales.gold.orders_by_day` | `gold.py` (materialized view) |

Business logic is in `src/orders_lib/transformations.py` (pure DataFrame functions); the
pipeline files only declare tables. In dev every table goes to your personal schemas
(`dev_<user>_orders_silver` etc.), created and removed by the bundle.

## Before the first deploy

- The domain `sales` exists in Terraform layer 30, with `crm` in its `sources`.
- Replace every `<<FILL_ME>>`: `grep -rn "<<FILL_ME>>" .`
- Optional: set `budget_policy_id` per target (layer 20 output `usage_policy_ids`).
- Variables that `bundles/_shared/variables.yml` gives a default (for example `timezone`,
  `performance_target`) are changed under `targets.<target>.variables`, not under the top-level
  `variables:` of this file (an included default wins there; see `bundles/README.md`).
- Add `CODEOWNERS.snippet` to `.github/CODEOWNERS` and `ci-paths.snippet` under `bundles:` in
  `ci/bundle-paths.yml` (the CI and CD bundle registry),
  then delete both snippet files.

## Develop

```bash
uv run --group dev pytest                 # unit tests on local Spark (Java 17 or 21)
databricks bundle validate --strict       # dev; -t test / -t prod check the other targets
databricks bundle deploy
databricks bundle run orders_job
databricks bundle destroy                 # removes your dev copy, including the personal schemas
```

Test and prod are deployed by CI only (see `bundles/README.md`).
