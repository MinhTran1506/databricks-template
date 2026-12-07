# Decision guides

Each guide answers one design question that every data product meets, gives the option this
template recommends and implements, and says when an alternative is the better choice.

| Guide | Question it answers |
|---|---|
| [Pipeline, job or dbt](orchestration.md) | Where does the logic of a data flow live: a Lakeflow pipeline, job tasks, or dbt models? |
| [Dataset types](dataset-types.md) | Streaming table, materialized view, view, temporary view or a Delta table written by a job? |
| [Ingestion](ingestion.md) | Lakeflow Connect, Lakehouse Federation, Auto Loader, a JDBC job or ADF, and the SAP path? |
| [Change data and SCD](change-data.md) | AUTO CDC or `MERGE`, SCD type 1 or 2, change feed or snapshots? |
| [Compute](compute.md) | Serverless, classic job compute or all-purpose; which performance mode; which SQL warehouse? |
| [Triggers](triggers.md) | Triggered or continuous; schedule, file arrival or table update? |
| [Table layout](table-layout.md) | `CLUSTER BY AUTO`, explicit keys or partitioning; managed or external tables? |
| [Terraform or bundles](terraform-vs-bundles.md) | Which tool owns which resource? |
| [Metadata-driven or per source](metadata-driven.md) | One generic pipeline from YAML definitions, or code per source? |
| [Catalogs and schemas](catalog-strategy.md) | Catalogs per environment and domain, per layer, or per domain only? |

## How to read a guide

Every guide has the same parts, in this order:

1. **Question and recommendation**: the decision in one or two sentences and what this template
   does, so a reader who only needs the default can stop there.
2. **Decision tree**: questions in diamonds, answers as boxes; follow the arrows for your case.
3. **Options compared**: one row per option with *Use when*, *Avoid when* and *Status*. Status is
   GA, GA (no banner) when the documentation page carries no release label, or the preview flag the
   repository uses; every flag is listed with its source and check date in the
   [feature-status register](../reference/feature-status.md).
4. **In this template**: which option the repository implements, with links to the code, bundles
   and Terraform that do it, and the documented alternative or fallback.
5. **Costs and pitfalls**, then related pages: the [patterns](../patterns/index.md) that show each
   option working, the [how-to guides](../how-to/index.md) and the official documentation.

The guides follow the approved design (§4.3, §5, §6, §8.1) and the decisions recorded while building
the repository; where they differ, the repository wins.
