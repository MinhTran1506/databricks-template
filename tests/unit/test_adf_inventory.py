"""migration/adf/scripts/adf_inventory.py: an ADF factory (Git folder or ARM export) as inventory rows."""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
FACTORY = REPO_ROOT / "migration" / "adf" / "examples" / "factory"
TEMPLATE = REPO_ROOT / "migration" / "inventory" / "adf_pipelines.csv"
SQLSERVER = "Lakeflow Connect, else JDBC watermark job (s02)"

# Columns the script fills, per example pipeline (wave, owner, status, notes stay for people).
EXPECTED = {
    "pl_clean_orders": {
        "activities": "1",
        "activity_types": "ExecuteDataFlow",
        "max_depth": "1",
        "datasets": "ds_orders_clean;ds_orders_raw",  # read through the data flow
        "linked_services": "ls_adls_landing",
        "integration_runtimes": "AutoResolveIntegrationRuntime",
        "schedule": "",
        "uses_data_flow": "yes",
        "complexity": "complex",
        "suggested_target": "SDP pipeline (s06)",
    },
    "pl_copy_one_table": {
        "activities": "1",
        "parameters": "schema_name;table_name",
        "integration_runtimes": "AutoResolveIntegrationRuntime;ir_selfhosted",
        "schedule": "called by pl_metadata_driven_copy",
        "complexity": "simple",
        "suggested_target": SQLSERVER,
    },
    "pl_daily_orchestration": {
        "activities": "6",  # five top-level activities and the Web call inside the If Condition
        "activity_types": "ExecutePipeline;IfCondition;Lookup;Web",
        "max_depth": "2",
        "triggers": "tr_daily_0600",
        "schedule": "every 1 Day at 06:00 (W. Europe Standard Time)",
        "complexity": "medium",
        "suggested_target": "Lakeflow job (multi-task DAG)",
    },
    "pl_hybrid_run_databricks_job": {
        "activity_types": "DatabricksJob",
        "linked_services": "ls_databricks_jobs",
        "triggers": "tr_hybrid_0630",
        "schedule": "every 1 Day at 06:30 (W. Europe Standard Time)",
        "complexity": "simple",
        "suggested_target": "hybrid phase: ADF runs the Databricks job; retire the ADF pipeline at cutover",
    },
    "pl_landing_files": {
        "datasets": "ds_landing_csv;ds_staging_parquet",
        "triggers": "tr_landing_files",
        "schedule": "storage event BlobCreated on /landing/blobs/crm/outlets/",
        "suggested_target": "Auto Loader pipeline (s01); file arrival trigger",
    },
    "pl_metadata_driven_copy": {
        "activities": "3",
        "activity_types": "ExecutePipeline;ForEach;Lookup",
        "max_depth": "2",
        "schedule": "called by pl_daily_orchestration",
        "complexity": "medium",
        "suggested_target": "metadata-driven pipeline (s08) or for_each task",
    },
    "pl_sales_backfill": {
        "activity_types": "Script",
        "parameters": "window_end;window_start",
        "linked_services": "ls_synapse_dw",
        "triggers": "tr_sales_tumbling",
        "schedule": "tumbling window every 24 Hour",
        "suggested_target": "backfill job (s09) per window",
    },
    "pl_sqlserver_incremental": {
        "activities": "3",
        "activity_types": "Copy;Lookup;SqlServerStoredProcedure",
        "datasets": "ds_control_table;ds_sqlserver_table;ds_staging_parquet",
        "linked_services": "ls_adls_landing;ls_sqlserver_erp;ls_synapse_dw",
        "integration_runtimes": "AutoResolveIntegrationRuntime;ir_selfhosted",
        "triggers": "",
        "schedule": "called by pl_daily_orchestration",
        "uses_data_flow": "no",
        "complexity": "simple",
        "suggested_target": SQLSERVER,
    },
}


@pytest.fixture(scope="module")
def adf(script_module):
    return script_module("migration/adf/scripts/adf_inventory.py")


def _by_pipeline(rows: list[dict[str, str]]) -> dict[str, dict[str, str]]:
    return {row["pipeline"]: row for row in rows}


def test_inventory_of_the_example_factory(adf):
    rows = adf.inventory(adf.load_factory(FACTORY))
    assert [r["pipeline"] for r in rows] == sorted(EXPECTED)
    found = _by_pipeline(rows)
    for pipeline, expected in EXPECTED.items():
        assert {k: found[pipeline][k] for k in expected} == expected, pipeline
    assert {r["wave"] + r["owner"] + r["status"] + r["notes"] for r in rows} == {""}


CONCAT_NAME = "[concat(parameters('factoryName'), '/{}')]"  # "Export ARM template", adf_publish


def _arm_template(factory: Path, name: str = CONCAT_NAME, lower_types: bool = False) -> dict:
    """The factory as an ARM export (ARMTemplateForFactory.json): one resource per document."""
    kinds = {
        "pipeline": "pipelines",
        "dataset": "datasets",
        "linkedService": "linkedServices",
        "trigger": "triggers",
        "dataflow": "dataflows",
        "integrationRuntime": "integrationRuntimes",
    }
    resources = []
    for folder, kind in kinds.items():
        for path in sorted((factory / folder).glob("*.json")):
            document = json.loads(path.read_text(encoding="utf-8"))
            resource_type = f"Microsoft.DataFactory/factories/{kind}"
            resources.append(
                {
                    "name": name.format(document["name"]),
                    "type": resource_type.lower() if lower_types else resource_type,
                    "apiVersion": "2018-06-01",
                    "properties": document["properties"],
                }
            )
    return {"parameters": {"factoryName": {"type": "string"}}, "resources": resources}


@pytest.mark.parametrize(
    ("name", "lower_types"),
    [
        (CONCAT_NAME, False),
        # Hand-written and quickstart templates: format() names, lowercase resource types.
        ("[format('{{0}}/{{1}}', parameters('dataFactoryName'), '{}')]", True),
        ("my-factory/{}", False),
    ],
)
def test_an_arm_export_gives_the_same_inventory(adf, tmp_path, name, lower_types):
    arm = tmp_path / "ARMTemplateForFactory.json"
    arm.write_text(json.dumps(_arm_template(FACTORY, name, lower_types)), encoding="utf-8")
    assert adf.inventory(adf.load_factory(arm)) == adf.inventory(adf.load_factory(FACTORY))


def test_git_folders_are_matched_without_case(adf, tmp_path):
    """Learn does not document the folder names; repositories differ in case (linkedService, linkedservice)."""
    for folder in ("pipeline", "linkedService", "dataset"):
        target = tmp_path / folder.lower()
        target.mkdir()
        for path in (FACTORY / folder).glob("*.json"):
            (target / path.name).write_bytes(path.read_bytes())
    factory = adf.load_factory(tmp_path)
    assert factory.pipelines.keys() == adf.load_factory(FACTORY).pipelines.keys()
    assert "ls_sqlserver_erp" in factory.linked_services


def test_main_writes_the_template_columns(adf, tmp_path):
    output = tmp_path / "adf_pipelines.csv"
    assert adf.main([str(FACTORY), "--output", str(output)]) == 0
    with output.open(encoding="utf-8", newline="") as written, TEMPLATE.open(encoding="utf-8", newline="") as template:
        header = next(csv.reader(written))
        assert tuple(header) == adf.COLUMNS == tuple(next(csv.reader(template)))
        assert sum(1 for _ in written) == len(EXPECTED)


def test_unknown_activities_and_sources_are_flagged_for_review(adf):
    pipeline = {
        "activities": [
            {"name": "Odd", "type": "SomethingNew"},
            {"name": "Copy", "type": "Copy", "typeProperties": {"source": {"type": "VendorSpecificSource"}}},
        ]
    }
    factory = adf.Factory(pipelines={"pl_odd": pipeline})
    (row,) = adf.inventory(factory)
    assert row["suggested_target"] == "review manually"
    assert row["complexity"] == "complex"  # unknown activities need a person's look first


def _reference(name: str, kind: str) -> dict:
    return {"referenceName": name, "type": kind}


def test_schedules_show_minutes_and_stopped_triggers(adf):
    hourly = {
        "type": "ScheduleTrigger",
        "runtimeState": "Stopped",  # a stopped trigger does not run the pipeline
        "pipelines": [{"pipelineReference": _reference("pl_x", "PipelineReference")}],
        "typeProperties": {"recurrence": {"frequency": "Hour", "interval": 1, "schedule": {"minutes": [15, 45]}}},
    }
    factory = adf.Factory(
        pipelines={"pl_x": {"activities": [{"name": "Wait", "type": "Wait"}]}}, triggers={"tr": hourly}
    )
    (row,) = adf.inventory(factory)
    assert row["schedule"] == "every 1 Hour at minute 15, 45 (stopped)"


def test_runtimes_and_linked_services_named_by_activities_are_listed(adf):
    pipeline = {
        "activities": [
            {
                "name": "Flow",
                "type": "ExecuteDataFlow",
                "typeProperties": {
                    "dataflow": _reference("df_x", "DataFlowReference"),
                    "integrationRuntime": _reference("ir_dataflows", "IntegrationRuntimeReference"),
                },
            },
            {
                "name": "Package",
                "type": "ExecuteSSISPackage",
                "connectVia": _reference("ir_ssis", "IntegrationRuntimeReference"),
                "typeProperties": {},
            },
            {
                "name": "Call",
                "type": "Web",
                "typeProperties": {
                    "url": "https://example.com/api",
                    "method": "POST",
                    "linkedServices": [_reference("ls_api", "LinkedServiceReference")],
                    "datasets": [_reference("ds_api", "DatasetReference")],
                },
            },
        ]
    }
    factory = adf.Factory(
        pipelines={"pl_x": pipeline},
        datasets={"ds_api": {"linkedServiceName": _reference("ls_api", "LinkedServiceReference")}},
        linked_services={"ls_api": {"type": "RestService", "typeProperties": {}}},
    )
    (row,) = adf.inventory(factory)
    assert row["integration_runtimes"] == "AutoResolveIntegrationRuntime;ir_dataflows;ir_ssis"
    assert (row["datasets"], row["linked_services"]) == ("ds_api", "ls_api")


def test_power_query_counts_as_a_data_flow(adf):
    activity = {"name": "PowerQuery", "type": "ExecuteWranglingDataflow", "typeProperties": {}}
    (row,) = adf.inventory(adf.Factory(pipelines={"pl_pq": {"activities": [activity]}}))
    assert (row["uses_data_flow"], row["complexity"]) == ("yes", "complex")
    assert row["suggested_target"] == adf.ACTIVITY_TARGETS["ExecuteWranglingDataflow"]


def test_main_refuses_a_folder_without_pipelines(adf, tmp_path):
    # A wrong folder (the repository root instead of the factory folder) must not write an empty inventory.
    output = tmp_path / "adf_pipelines.csv"
    with pytest.raises(SystemExit):
        adf.main([str(tmp_path), "--output", str(output)])
    assert not output.exists()
