#!/usr/bin/env python3
"""Check a validated bundle against the repository's bundle standard (design doc section 5.3).

Input is the JSON of `databricks bundle validate -t <target> -o json`, so the rules see the fully
resolved configuration (shared includes, target overrides, presets) rather than raw YAML.

Usage:
    databricks bundle validate -t prod -o json > validate.json
    python ci/scripts/check_bundle_conformance.py validate.json --target prod [--require-budget-policy]

Exit code 1 and one line per violation when the bundle breaks a rule. Stdlib only, so CI needs no
extra packages.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# Tags every job and pipeline carries: cost attribution (system.billing.usage custom_tags),
# ownership and classification. Set once in bundles/_shared/targets.yml (presets.tags).
MANDATORY_TAGS = ("cost_center", "domain", "product", "owner", "environment", "data_classification")

# Security boundaries and shared platform objects belong to Terraform (infra/), not to products.
TERRAFORM_OWNED = (
    "catalogs",
    "external_locations",
    "secret_scopes",
    "secrets",
    "cluster_policies",
    "sql_warehouses",
    "clusters",
    "instance_pools",
)

# Governed schemas are Terraform's; bundles may only create personal schemas in dev.
DEV_ONLY = ("schemas",)

SHARED_TARGETS = ("test", "prod")
CLASSIC_REASON_TAG = "classic_compute_reason"


def _task_is_classic(task: dict) -> bool:
    if task.get("new_cluster") or task.get("existing_cluster_id"):
        return True
    # A for-each task runs its inner task: that one may have its own cluster.
    inner = task.get("for_each_task", {}).get("task")
    return bool(inner) and _task_is_classic(inner)


# Tasks whose serverless compute follows the job's performance mode (Learn, "Choose a performance
# mode for serverless jobs and pipelines"). A pipeline task runs the pipeline on its own serverless
# compute in the job's mode, even when the job's other tasks run on classic clusters.
SERVERLESS_TASK_TYPES = ("notebook_task", "spark_python_task", "python_wheel_task", "spark_jar_task", "dbt_task")


def _runs_serverless(task: dict) -> bool:
    inner = task.get("for_each_task", {}).get("task")
    if inner:
        return _runs_serverless(inner)
    if "pipeline_task" in task:
        return True
    on_cluster = task.get("job_cluster_key") or task.get("new_cluster") or task.get("existing_cluster_id")
    return not on_cluster and any(kind in task for kind in SERVERLESS_TASK_TYPES)


def _job_is_classic(job: dict) -> bool:
    if job.get("job_clusters"):
        return True
    return any(_task_is_classic(t) for t in job.get("tasks", []))


def check(config: dict, target: str, require_budget_policy: bool = False) -> list[str]:
    """Return the list of violations (empty when the bundle conforms)."""
    violations: list[str] = []
    resources = config.get("resources", {}) or {}

    if target in SHARED_TARGETS and not (config.get("run_as") or {}).get("service_principal_name"):
        violations.append(f"run_as: target '{target}' must run as a service principal (bundles/_shared/targets.yml)")

    for kind in TERRAFORM_OWNED:
        for key in resources.get(kind, {}) or {}:
            violations.append(f"{kind}.{key}: {kind} are managed by Terraform (infra/), not by bundles")

    if target != "dev":
        for kind in DEV_ONLY:
            for key in resources.get(kind, {}) or {}:
                violations.append(
                    f"{kind}.{key}: bundles create {kind} only in dev (personal schemas); "
                    f"shared {kind} come from Terraform"
                )

    for key, job in (resources.get("jobs", {}) or {}).items():
        tags = job.get("tags") or {}
        for tag in MANDATORY_TAGS:
            if not tags.get(tag):
                violations.append(f"job {key}: missing mandatory tag '{tag}'")
        if _job_is_classic(job) and not tags.get(CLASSIC_REASON_TAG):
            violations.append(
                f"job {key}: classic compute needs tag '{CLASSIC_REASON_TAG}' (why serverless cannot run it)"
            )
        if not job.get("performance_target") and any(_runs_serverless(t) for t in job.get("tasks", [])):
            # Omitted, the job runs PERFORMANCE_OPTIMIZED: the costlier mode, chosen by accident.
            violations.append(
                f"job {key}: serverless tasks need performance_target (${{var.performance_target}}: "
                "STANDARD, or PERFORMANCE_OPTIMIZED where startup time matters)"
            )

    for key, pipeline in (resources.get("pipelines", {}) or {}).items():
        tags = pipeline.get("tags") or {}
        for tag in MANDATORY_TAGS:
            if not tags.get(tag):
                violations.append(f"pipeline {key}: missing mandatory tag '{tag}'")
        if pipeline.get("gateway_definition"):
            # Lakeflow Connect gateways always run on classic compute in the workspace VNet.
            continue
        if not pipeline.get("serverless") and not tags.get(CLASSIC_REASON_TAG):
            violations.append(
                f"pipeline {key}: serverless: true is the default; classic needs tag '{CLASSIC_REASON_TAG}'"
            )
        if not pipeline.get("event_log"):
            violations.append(f"pipeline {key}: publish the event log (event_log: <catalog>.ops.<name>)")

    if require_budget_policy:
        value = ((config.get("variables") or {}).get("budget_policy_id") or {}).get("value")
        if not value:
            violations.append("budget_policy_id: set the environment's usage policy (layer 20 output usage_policy_ids)")

    return violations


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("validate_json", type=Path, help="output of `databricks bundle validate -o json`")
    parser.add_argument("--target", required=True, help="bundle target the JSON was produced for")
    parser.add_argument(
        "--require-budget-policy",
        action="store_true",
        help="fail when budget_policy_id is empty (usage policies are PUBLIC PREVIEW, so this is opt-in)",
    )
    args = parser.parse_args(argv)

    config = json.loads(args.validate_json.read_text(encoding="utf-8"))
    violations = check(config, args.target, args.require_budget_policy)
    name = (config.get("bundle") or {}).get("name", "?")
    for v in violations:
        print(f"{name} [{args.target}]: {v}")
    if not violations:
        print(f"{name} [{args.target}]: conforms")
    return 1 if violations else 0


if __name__ == "__main__":
    sys.exit(main())
