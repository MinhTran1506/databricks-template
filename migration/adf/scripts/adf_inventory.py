#!/usr/bin/env python3
"""Inventory of an Azure Data Factory: one row per pipeline, in the columns of
migration/inventory/adf_pipelines.csv.

Input is the factory as exported JSON, so the script needs no access to Azure:
- an ADF Git folder (collaboration branch): pipeline/, dataset/, linkedService/, trigger/,
  dataflow/, integrationRuntime/, one JSON document per object; or
- an ARM export (ARMTemplateForFactory.json, from "Export ARM template" or the adf_publish branch).

Usage:
    python migration/adf/scripts/adf_inventory.py <factory folder | ARMTemplateForFactory.json> \
        --output adf_pipelines.csv

Each row lists what the pipeline runs (activities, also those nested in ForEach, If Condition,
Switch and Until), what it touches (datasets, linked services, integration runtimes), when it runs
(triggers, or the pipelines that call it), a complexity class and a suggested Databricks target.
The columns wave, owner, status and notes are left empty for the migration team.
Stdlib only (Python 3.10+).
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

COLUMNS = (
    "pipeline",
    "folder",
    "activities",
    "activity_types",
    "max_depth",
    "parameters",
    "datasets",
    "linked_services",
    "triggers",
    "schedule",
    "integration_runtimes",
    "uses_data_flow",
    "complexity",
    "suggested_target",
    "wave",
    "owner",
    "status",
    "notes",
)

# ADF activity type -> Databricks equivalent. The same wording is used in the mapping guide
# (docs/migration/adf-mapping.md); a contract test keeps the two in step.
ACTIVITY_TARGETS = {
    "Copy": "by source: Lakeflow Connect, Auto Loader (s01), JDBC watermark job (s02), rest_api data source (s03)",
    "ExecuteDataFlow": "SDP pipeline (s06)",
    "ExecuteWranglingDataflow": "SDP pipeline or SQL (Power Query has no equivalent)",
    "ExecutePipeline": "run_job task",
    "ForEach": "metadata-driven pipeline (s08) or for_each task",
    "IfCondition": "condition task",
    "Switch": "chained condition tasks",
    "Until": "loop inside a Python task (jobs have no loop)",
    "Wait": "not needed: triggers and task dependencies do the waiting",
    "Lookup": "SQL or Python task that sets task values",
    "GetMetadata": "Python task (volume listing) or file arrival trigger",
    "Validation": "file arrival trigger",
    "SetVariable": "task values",
    "AppendVariable": "task values (JSON list)",
    "Filter": "for_each input built by a Python task",
    "Delete": "Python task (volume file operations) or a retention job",
    "Fail": "raise_error() in SQL, an exception in Python",
    "SqlServerStoredProcedure": "SQL file task (procedure converted to a SQL script)",
    "Script": "SQL file task",
    "Web": "Python task (HTTP call) or a job notification webhook",
    "WebHook": "Python task with a callback, or a job started through the Jobs API",
    "AzureFunctionActivity": "Python task (port the function or call it over HTTP)",
    "Custom": "Python wheel task",
    "DatabricksNotebook": "notebook task in the job (the orchestration moves into the job)",
    "DatabricksSparkPython": "Python script task",
    "DatabricksSparkJar": "JAR task",
    "DatabricksJob": "hybrid phase: ADF runs the Databricks job; retire the ADF pipeline at cutover",
    "ExecuteSSISPackage": "rewrite as a pipeline or job (Lakebridge Analyzer reads SSIS)",
}

# Copy activities by source family (the Copy source `type`).
COPY_TARGETS = {
    "database": "Lakeflow Connect, else JDBC watermark job (s02)",
    "files": "Auto Loader pipeline (s01)",
    "api": "Lakeflow Connect connector, else rest_api data source (s03)",
    "sap": "SAP Business Data Cloud connector, else ADF/SHIR landing files + Auto Loader (s01)",
}
_COPY_SOURCES = {
    "database": {
        "SqlServerSource",
        "AzureSqlSource",
        "SqlMISource",
        "SqlSource",
        "SqlDWSource",
        "OracleSource",
        "PostgreSqlSource",
        "AzurePostgreSqlSource",
        "MySqlSource",
        "AzureMySqlSource",
        "Db2Source",
        "TeradataSource",
        "OdbcSource",
    },
    "files": {
        "DelimitedTextSource",
        "ParquetSource",
        "JsonSource",
        "AvroSource",
        "OrcSource",
        "ExcelSource",
        "XmlSource",
        "BinarySource",
    },
    "api": {
        "RestSource",
        "HttpSource",
        "ODataSource",
        "SalesforceSource",
        "SalesforceV2Source",
        "DynamicsSource",
        "DynamicsCrmSource",
        "ServiceNowSource",
        "ServiceNowV2Source",
        "SharePointOnlineListSource",
    },
    "sap": {"SapTableSource", "SapOdpSource", "SapBwSource", "SapHanaSource", "SapOpenHubSource"},
}

# Trigger types -> Databricks equivalent (guide wording). A schedule is shown in `schedule`, so it
# adds nothing to the suggested target.
TRIGGER_TARGETS = {
    "ScheduleTrigger": "job schedule (quartz cron, time zone)",
    "TumblingWindowTrigger": "backfill job (s09) per window",
    "BlobEventsTrigger": "file arrival trigger",
    "CustomEventsTrigger": "table update or file arrival trigger, or Jobs API run-now",
}
REVIEW = "review manually"
ORCHESTRATION = "Lakeflow job (multi-task DAG)"
DEFAULT_IR = "AutoResolveIntegrationRuntime"  # linked services without connectVia use the Azure IR

# Activities that need a rewrite rather than a mapping, and the ones that make control flow harder.
_REWRITE = {"Custom", "AzureFunctionActivity", "WebHook", "ExecuteSSISPackage"}
_BRANCHING = {"Web", "Until", "Switch", "SetVariable", "AppendVariable"}
_DATA_FLOWS = ("ExecuteDataFlow", "ExecuteWranglingDataflow")  # mapping data flows and Power Query
_NESTED = {
    "ForEach": ("activities",),
    "Until": ("activities",),
    "IfCondition": ("ifTrueActivities", "ifFalseActivities"),
}

# Git folders and ARM resource types -> Factory fields, compared in lower case: Learn documents
# neither the folder names nor one spelling of the types (exports write linkedServices, the
# quickstart templates linkedservices).
_FOLDERS = {
    "pipeline": "pipelines",
    "dataset": "datasets",
    "linkedservice": "linked_services",
    "trigger": "triggers",
    "dataflow": "data_flows",
    "integrationruntime": "integration_runtimes",
}
_ARM_TYPES = {
    "pipelines": "pipelines",
    "datasets": "datasets",
    "linkedservices": "linked_services",
    "triggers": "triggers",
    "dataflows": "data_flows",
    "integrationruntimes": "integration_runtimes",
}
_ARM_PREFIX = "microsoft.datafactory/factories/"
# Last string literal of an ARM name expression: [concat(parameters('factoryName'), '/<name>')]
# (exports) or [format('{0}/{1}', parameters('dataFactoryName'), '<name>')] (hand-written templates).
_ARM_NAME = re.compile(r"'([^']*)'\s*\)\]$")


@dataclass
class Factory:
    """The `properties` of every factory object, by kind and name."""

    pipelines: dict[str, dict] = field(default_factory=dict)
    datasets: dict[str, dict] = field(default_factory=dict)
    linked_services: dict[str, dict] = field(default_factory=dict)
    triggers: dict[str, dict] = field(default_factory=dict)
    data_flows: dict[str, dict] = field(default_factory=dict)
    integration_runtimes: dict[str, dict] = field(default_factory=dict)


def _arm_name(name: str) -> str:
    """Object name of an ARM resource name: `<factory>/<name>`, as a literal or an expression."""
    match = _ARM_NAME.search(name) if name.startswith("[") else None
    return (match.group(1) if match else name).rsplit("/", 1)[-1]


def load_factory(path: Path | str) -> Factory:
    """Read a factory from an ADF Git folder or from an ARM export file."""
    path = Path(path)
    factory = Factory()
    if path.is_file():
        template = json.loads(path.read_text(encoding="utf-8-sig"))
        for resource in template.get("resources", []):
            resource_type = resource.get("type", "").lower()
            kind = resource_type.removeprefix(_ARM_PREFIX)
            if resource_type.startswith(_ARM_PREFIX) and kind in _ARM_TYPES:
                getattr(factory, _ARM_TYPES[kind])[_arm_name(resource["name"])] = resource.get("properties", {})
        return factory
    for folder in sorted(p for p in path.iterdir() if p.is_dir() and p.name.lower() in _FOLDERS):
        for document_path in sorted(folder.glob("*.json")):
            document = json.loads(document_path.read_text(encoding="utf-8-sig"))
            getattr(factory, _FOLDERS[folder.name.lower()])[document["name"]] = document.get("properties", {})
    return factory


def _walk(activities: list[dict], depth: int = 1) -> Iterator[tuple[dict, int]]:
    """Every activity with its nesting depth (1 = top level of the pipeline)."""
    for activity in activities:
        yield activity, depth
        properties = activity.get("typeProperties", {})
        for key in _NESTED.get(activity.get("type", ""), ()):
            yield from _walk(properties.get(key, []), depth + 1)
        if activity.get("type") == "Switch":
            for case in properties.get("cases", []):
                yield from _walk(case.get("activities", []), depth + 1)
            yield from _walk(properties.get("defaultActivities", []), depth + 1)


def _reference(value: object) -> str | None:
    return value.get("referenceName") if isinstance(value, dict) else None


def _data_flow_endpoints(activity: dict, factory: Factory) -> list[dict]:
    """Sources and sinks of the data flow an Execute Data Flow activity runs (empty otherwise)."""
    name = _reference(activity.get("typeProperties", {}).get("dataflow"))
    flow = factory.data_flows.get(name or "", {}).get("typeProperties", {})
    return flow.get("sources", []) + flow.get("sinks", [])


def _datasets_of(activity: dict, factory: Factory) -> set[str]:
    properties = activity.get("typeProperties", {})
    names = {_reference(item) for item in activity.get("inputs", []) + activity.get("outputs", [])}
    names.add(_reference(properties.get("dataset")))  # Lookup, GetMetadata, Delete
    names |= {_reference(item) for item in properties.get("datasets", [])}  # Web: passed to the endpoint
    names |= {_reference(endpoint.get("dataset")) for endpoint in _data_flow_endpoints(activity, factory)}
    return {n for n in names if n}


def _linked_services_of(activity: dict, datasets: set[str], factory: Factory) -> set[str]:
    names = {_reference(activity.get("linkedServiceName"))}
    names |= {_reference(item) for item in activity.get("typeProperties", {}).get("linkedServices", [])}  # Web
    names |= {_reference(factory.datasets.get(d, {}).get("linkedServiceName")) for d in datasets}
    # Data flows may use inline datasets, which name their linked service directly.
    names |= {_reference(endpoint.get("linkedService")) for endpoint in _data_flow_endpoints(activity, factory)}
    return {n for n in names if n}


def _runtimes_of(activity: dict) -> set[str]:
    """Integration runtimes an activity names itself rather than through a linked service:
    Execute SSIS Package (connectVia, the Azure-SSIS IR) and Execute Data Flow (the data flow's
    Spark compute)."""
    names = {
        _reference(activity.get("connectVia")),
        _reference(activity.get("typeProperties", {}).get("integrationRuntime")),
    }
    return {n for n in names if n}


def _pipelines_of(trigger: dict) -> list[str]:
    references = [entry.get("pipelineReference") for entry in trigger.get("pipelines", [])]
    if "pipeline" in trigger:  # tumbling window triggers run exactly one pipeline
        references.append(trigger["pipeline"].get("pipelineReference"))
    return [name for name in map(_reference, references) if name]


def _describe(trigger: dict) -> str:
    kind, properties = trigger.get("type", ""), trigger.get("typeProperties", {})
    if kind == "ScheduleTrigger":
        recurrence = properties.get("recurrence", {})
        text = f"every {recurrence.get('interval', 1)} {recurrence.get('frequency', '?')}"
        schedule = recurrence.get("schedule") or {}
        times = [f"{h:02d}:{m:02d}" for h in schedule.get("hours", []) for m in schedule.get("minutes", [0])]
        if times:
            text += " at " + ", ".join(times)
        elif schedule.get("minutes"):  # every hour (or every n hours) at these minutes
            text += " at minute " + ", ".join(map(str, schedule["minutes"]))
        if schedule.get("weekDays"):
            text += " on " + ", ".join(schedule["weekDays"])
        if schedule.get("monthDays"):
            text += " on day " + ", ".join(map(str, schedule["monthDays"]))
        if recurrence.get("timeZone"):
            text += f" ({recurrence['timeZone']})"
        return text
    if kind == "TumblingWindowTrigger":
        return f"tumbling window every {properties.get('interval', 1)} {properties.get('frequency', '?')}"
    if kind == "BlobEventsTrigger":
        events = ",".join(event.rsplit(".", 1)[-1] for event in properties.get("events", []))
        return f"storage event {events} on {properties.get('blobPathBeginsWith', '')}".rstrip()
    if kind == "CustomEventsTrigger":
        return "custom event (Event Grid)"
    return kind or "trigger"


def _copy_target(activity: dict) -> str:
    source = activity.get("typeProperties", {}).get("source", {}).get("type", "")
    family = next((f for f, types in _COPY_SOURCES.items() if source in types), None)
    return COPY_TARGETS[family] if family else REVIEW


def _complexity(types: set[str], count: int, depth: int, uses_data_flow: bool) -> str:
    """complex: a data flow, an activity to rewrite or unknown, nesting depth 3+, or more than 15
    activities; medium: nesting depth 2, more than 5 activities, or branching activities (Web,
    Until, Switch, variables); simple otherwise."""
    unknown = bool(types - ACTIVITY_TARGETS.keys())
    if uses_data_flow or unknown or types & _REWRITE or depth >= 3 or count > 15:
        return "complex"
    if depth == 2 or count > 5 or types & _BRANCHING:
        return "medium"
    return "simple"


def _suggestion(walked: list[tuple[dict, int]], trigger_types: list[str]) -> str:
    """Most specific first: hybrid Databricks job, data flow, copies by source, ForEach, triggers."""
    targets: list[str] = []
    types = [activity.get("type", "") for activity, _ in walked]
    for kind in ("DatabricksJob", *_DATA_FLOWS):
        if kind in types:
            targets.append(ACTIVITY_TARGETS[kind])
    targets += [_copy_target(activity) for activity, _ in walked if activity.get("type") == "Copy"]
    if "ForEach" in types:
        targets.append(ACTIVITY_TARGETS["ForEach"])
    targets += [TRIGGER_TARGETS[t] for t in trigger_types if t in TRIGGER_TARGETS and t != "ScheduleTrigger"]
    if any(t not in ACTIVITY_TARGETS for t in types):
        targets.append(REVIEW)
    return "; ".join(dict.fromkeys(targets)) or ORCHESTRATION


def inventory(factory: Factory) -> list[dict[str, str]]:
    """One row per pipeline (sorted by name), in COLUMNS order."""
    walked_by = {name: list(_walk(p.get("activities", []))) for name, p in factory.pipelines.items()}
    callers: dict[str, set[str]] = {}
    for name, walked in walked_by.items():
        for activity, _ in walked:
            if activity.get("type") == "ExecutePipeline":
                child = _reference(activity.get("typeProperties", {}).get("pipeline"))
                callers.setdefault(child or "", set()).add(name)
    rows = []
    for name in sorted(factory.pipelines):
        pipeline, walked = factory.pipelines[name], walked_by[name]
        types = {activity.get("type", "") for activity, _ in walked}
        datasets: set[str] = set()
        linked_services: set[str] = set()
        runtimes: set[str] = set()
        for activity, _ in walked:
            used = _datasets_of(activity, factory)
            datasets |= used
            linked_services |= _linked_services_of(activity, used, factory)
            runtimes |= _runtimes_of(activity)
        runtimes |= {
            _reference(factory.linked_services[ls].get("connectVia")) or DEFAULT_IR
            for ls in linked_services
            if ls in factory.linked_services
        }
        triggers = sorted(t for t, trigger in factory.triggers.items() if name in _pipelines_of(trigger))
        # A stopped trigger is still in the factory but runs nothing: the pipeline may be unused.
        schedule = [
            _describe(factory.triggers[t])
            + (" (stopped)" if factory.triggers[t].get("runtimeState") == "Stopped" else "")
            for t in triggers
        ]
        schedule += [f"called by {caller}" for caller in sorted(callers.get(name, ()))]
        depth = max((d for _, d in walked), default=0)
        uses_data_flow = bool(types & set(_DATA_FLOWS))
        row = {
            "pipeline": name,
            "folder": pipeline.get("folder", {}).get("name", ""),
            "activities": str(len(walked)),
            "activity_types": ";".join(sorted(types)),
            "max_depth": str(depth),
            "parameters": ";".join(sorted(pipeline.get("parameters", {}))),
            "datasets": ";".join(sorted(datasets)),
            "linked_services": ";".join(sorted(linked_services)),
            "triggers": ";".join(triggers),
            "schedule": "; ".join(schedule),
            "integration_runtimes": ";".join(sorted(runtimes)),
            "uses_data_flow": "yes" if uses_data_flow else "no",
            "complexity": _complexity(types, len(walked), depth, uses_data_flow),
            "suggested_target": _suggestion(walked, [factory.triggers[t].get("type", "") for t in triggers]),
        }
        rows.append({column: row.get(column, "") for column in COLUMNS})
    return rows


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("factory", type=Path, help="ADF Git folder or ARMTemplateForFactory.json")
    parser.add_argument("--output", type=Path, default=Path("adf_pipelines.csv"), help="CSV file to write")
    args = parser.parse_args(argv)
    if not args.factory.exists():
        parser.error(f"{args.factory} does not exist")
    factory = load_factory(args.factory)
    if not factory.pipelines:  # a wrong folder must not produce an empty inventory that looks done
        parser.error(
            f"no pipelines in {args.factory}: expected an ADF Git folder (pipeline/, dataset/, ...) "
            "or ARMTemplateForFactory.json"
        )
    rows = inventory(factory)
    with args.output.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} pipelines written to {args.output}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
