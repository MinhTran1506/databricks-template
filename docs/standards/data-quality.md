# Data quality standard

Data quality is declared, not coded: a rule is a SQL constraint with an action, kept in a YAML
rule set next to the other configuration, applied by the pipeline as an expectation, and counted
from the pipeline's event log. Rows that fail are kept aside in a quarantine table where someone
can fix them at the source. The same rule set drives the expectations and the quarantine, so the
two never disagree.

```mermaid
flowchart LR
  RS["Rule set (src/config/quality)"] --> EX["Expectations on the streaming table"]
  RS --> Q["Quarantine split"]
  EX --> T["Silver table"]
  Q --> QT["Quarantine table"]
  EX --> EL["Pipeline event log"] --> C["dq_collector"] --> D["Dashboard: Data quality page"]
```

## Actions: warn, drop or fail

| Action | What happens | Use when | Example in [orders.yml](../../src/config/quality/orders.yml) |
|---|---|---|---|
| `warn` | the row is kept, the violation counted | the value is suspicious but usable, or downstream can handle it | `known_currency`: other currencies are valid, not yet converted in gold |
| `drop` | the row is removed from the table (and written to the quarantine where the pipeline has one) | the row cannot be used: a missing key, an impossible value | `has_order_key`, `has_outlet`, `positive_quantity` |
| `fail` | the flow fails and the update stops, until someone fixes the data or the rule | the batch as a whole is broken and would be wrong for everyone downstream | `plausible_order_date`: a date outside the range means a broken extract (format, time zone), not a bad row |

Start with `drop` for row-level problems. `fail` is for rules that detect a broken load, never for
single bad rows: one such row stops the whole pipeline until someone acts. Changing a rule's
action (`fail` to `drop`, `drop` to `warn`) changes what consumers receive, so it needs the data
owner's agreement in the pull request.

Write constraints NULL-explicitly (`quantity_cases IS NOT NULL AND quantity_cases > 0`): a
constraint that evaluates to NULL is then never ambiguous, in the pipeline or in the quarantine
split.

## Rule sets

A rule set is a YAML file in `src/config/quality/` (shared and reference rule sets) or in a data
product's `config/quality/` (the template's metadata-driven pattern). Its shape is fixed by
[rule_set.schema.json](../../src/config/schemas/rule_set.schema.json):

| Field | Required | Content |
|---|---|---|
| `name` | yes | snake_case; the file name without `.yml` |
| `description` | no | what the rows are |
| `rules[].name` | yes | snake_case; the name shown in the event log, the quarantine and the dashboard |
| `rules[].constraint` | yes | a SQL boolean expression over the row |
| `rules[].action` | yes | `warn`, `drop` or `fail` |
| `rules[].description` | no | why the rule exists: write it, reviewers and the data owner read it |

How a pipeline uses one ([`dataplatform.quality.rules`](../../src/dataplatform/src/dataplatform/quality/rules.py)):

- `load_rule_set(path)` reads and validates the file; the path comes from the pipeline setting
  `config_root`, never a literal.
- `streaming_table_expectations(rule_set)` gives the keyword arguments of
  `dp.create_streaming_table(...)`, for AUTO CDC targets
  ([s06 order_lines.py](../../src/pipelines/s06_silver/transformations/order_lines.py)).
- `apply(dp, rule_set)` decorates a `@dp.table` function.
- A metadata-driven source names its rule set (`rule_set: outlets` in
  [outlets.yml](../../src/config/sources/outlets.yml)); `register` applies it to the source's silver
  table.

Expectations belong on streaming tables, at silver, where the rows a `drop` rule rejects reach the
quarantine. A materialized view with expectations still refreshes incrementally, except when it
reads a view that has expectations, or has a `drop` expectation and `NOT NULL` columns
([cost controls](../operations/cost-controls.md#materialized-views-incremental-refresh-on-serverless)).
A single key check can be an inline expectation (`expect_all_or_drop` in
[sales/orders silver](../../bundles/sales/orders/src/pipeline/transformations/silver.py)); as soon as
there are several rules, or the data owner reviews them, use a rule set.

## Quarantine tables

[`dataplatform.quality.quarantine.split`](../../src/dataplatform/src/dataplatform/quality/quarantine.py)
evaluates the same rule set and returns two DataFrames: the valid rows, and the rows that broke a
`drop` or `fail` rule with `_failed_rules` (the names of the rules) and `_quarantined_at`. The
reference writes the rejected side to `<table>_quarantine` in the same schema
(`s06_order_lines_quarantine`, a streaming table).

- One quarantine table per validated table, named `<table>_quarantine`.
- The quarantine is for fixing data at the source, not for loading it later: the fix arrives as a
  corrected record through the normal path.
- It keeps its history until it is refreshed: a full refresh of the validated table does not
  empty it ([s06 README](../../src/pipelines/s06_silver/README.md)).
- It holds every column of the input, sensitive ones included: classify it like the table it
  guards.

## Results and alerts

Each pipeline publishes its event log to its domain's ops schema (the conformance check fails a
pipeline without one). The `dq_collector` job of
[platform-observability](../../bundles/platform-observability/README.md) collects the expectation
results hourly into `dq_expectation_results`, behind the views `v_dq_update_results` and
`v_dq_failing_expectations` and the dashboard's Data quality page
([observability](../operations/observability.md#data-quality-results)).

- `warn` and `drop` violations are counted there; a `fail` shows as a failed update, in
  `v_pipeline_updates` and in the pipeline's failure mail.
- There is no SQL alert on data quality yet: the page is reviewed, failures of `fail` rules arrive by
  mail. Table-level monitoring (`system.data_quality_monitoring`) is not read yet either.

## Tests

[test_rule_sets.py](../../tests/data_quality/test_rule_sets.py) holds, for every rule set in
`src/config/quality`, a schema and sample rows, each with the rules it must break:

| Test | Fails when |
|---|---|
| `test_every_rule_set_has_cases` | a rule set has no cases (or cases name a rule set that does not exist) |
| `test_rule_set_verdicts` | a row breaks other rules than its case says: a rule stopped catching a known-bad row, or rejects a good one |
| `test_every_rule_is_exercised` | a rule has no case that breaks it |

The contract tests ([test_config_schemas.py](../../tests/contract/test_config_schemas.py)) check every
rule set against the JSON schema and that its `name` equals its file name. A new or changed rule
therefore comes with a case: a good row, and a row that breaks only that rule.

A data product's rule set is outside these folders: the template tests validate the generated one
against the schema, and the pipeline validates it when it loads. Add cases for a product's rules to
the product's own tests.
