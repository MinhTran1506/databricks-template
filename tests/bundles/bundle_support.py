"""Helpers of the offline bundle tests: repo preparation, CLI calls, plan checks.

Kept out of conftest.py so test modules import them by a unique name (`bundle_support`): the
repository also has tests/conftest.py, and two modules named `conftest` cannot both be imported.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
MIN_CLI = (1, 30, 0)
TARGETS = ("dev", "test", "prod")

# Example hosts in bundles/_shared/targets.yml (https://adb-<id>.<n>.azuredatabricks.net) are
# replaced by the fake workspace; <<FILL_ME>> values become a syntactically valid dummy GUID.
HOST_RE = re.compile(r"https://adb-[0-9]+\.[0-9]+\.azuredatabricks\.net")
FILL_ME = "<<FILL_ME>>"
DUMMY_ID = "00000000-0000-0000-0000-000000000001"
# Distinct dummies per identity, so permissions never list one principal twice.
DUMMY_BY_KEY = {
    "deploy_service_principal": "00000000-0000-0000-0000-000000000002",
    "run_as_service_principal": "00000000-0000-0000-0000-000000000003",
}


def fill_placeholders(text: str) -> str:
    lines = []
    for line in text.splitlines(keepends=True):
        if FILL_ME in line:
            dummy = next((v for k, v in DUMMY_BY_KEY.items() if k in line), DUMMY_ID)
            lines.append(line.replace(FILL_ME, dummy))
        else:
            lines.append(line)
    return "".join(lines)


COPIED = ("bundles", "templates", "src", "ci", "migration")
# Folders holding bundles: products and platform bundles, and the migration toolkit's reconciliation.
BUNDLE_ROOTS = ("bundles", "migration")


def prepare(src_root: Path, dest: Path, host: str) -> None:
    """Copy the deployable folders, point hosts at the fake and fill placeholders."""
    for name in COPIED:
        if (src_root / name).exists():
            shutil.copytree(
                src_root / name,
                dest / name,
                ignore=shutil.ignore_patterns(".databricks", "__pycache__", ".pytest_cache", "*.pyc", ".venv", "dist"),
            )
    for path in dest.rglob("*"):
        if path.is_file() and path.suffix in {".yml", ".yaml", ".tmpl", ".json"}:
            text = path.read_text(encoding="utf-8")
            new = fill_placeholders(HOST_RE.sub(host, text))
            if new != text:
                path.write_bytes(new.encode("utf-8"))  # keep LF line endings on Windows
    # Bundles read Git metadata (branch, commit); a real repository on main mirrors CI.
    git = ["git", "-c", "user.email=ci@example.com", "-c", "user.name=ci", "-c", "core.autocrlf=false"]
    subprocess.run([*git, "init", "-q", "-b", "main", str(dest)], check=True)
    subprocess.run([*git, "-C", str(dest), "add", "-A"], check=True)
    subprocess.run([*git, "-C", str(dest), "commit", "-q", "-m", "test"], check=True)


def cli_env(tmp_dir: Path) -> dict:
    """Environment that cannot reach the user's real profiles or workspaces."""
    config = tmp_dir / "databrickscfg"
    config.write_text("", encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("DATABRICKS_", "ARM_", "AZURE_"))}
    env.update(
        DATABRICKS_CONFIG_FILE=str(config),
        DATABRICKS_AUTH_TYPE="pat",
        DATABRICKS_TOKEN="fake-token-for-offline-validation",
        CI="true",  # no interactive prompts, no agent-skill auto-install
    )
    return env


def _bundle_command(cli_path: str, bundle_dir: Path, args: list[str]) -> str:
    """`databricks bundle <args>` in bundle_dir; the CLI settings file lives in a throw-away folder."""
    with tempfile.TemporaryDirectory() as settings:
        result = subprocess.run(
            [cli_path, "bundle", *args],
            cwd=bundle_dir,
            env=cli_env(Path(settings)),
            capture_output=True,
            text=True,
            check=False,  # the output is reported below
        )
    if result.returncode != 0:
        pytest.fail(f"bundle {' '.join(args)} failed in {bundle_dir}:\n{result.stderr}\n{result.stdout[-2000:]}")
    return result.stdout


def validate(cli_path: str, bundle_dir: Path, target: str) -> dict:
    """`bundle validate --strict -o json`; fails the test with the CLI output on any warning or error."""
    return json.loads(_bundle_command(cli_path, bundle_dir, ["validate", "--strict", "-t", target, "-o", "json"]))


def plan(cli_path: str, bundle_dir: Path, target: str) -> dict:
    """`bundle plan -o json`: resources with every reference resolved, as deploy would send them."""
    return json.loads(_bundle_command(cli_path, bundle_dir, ["plan", "-t", target, "-o", "json"]))["plan"]


def personal_schemas(resolved_plan: dict) -> set[str]:
    """Names of the schemas a dev plan creates (development mode has already prefixed them)."""
    return {
        entry["new_state"]["value"]["name"]
        for key, entry in resolved_plan.items()
        if key.startswith("resources.schemas.") and key.count(".") == 2
    }


# References to IDs of resources created in the same deploy stay unresolved until they exist.
ID_REFERENCE = re.compile(r"\$\{resources\.[a-z_]+\.[A-Za-z0-9_]+\.id\}")
# Fields naming a schema the bundle writes to (pipeline configuration keys like gold_schema too);
# source_schema is a schema of the source database, not of Unity Catalog.
NOT_WRITTEN = {"source_schema"}
# Script arguments that name schemas to search, per job: the DQ collector looks for event logs in
# every schema named ops or ending in _ops (personal dev schemas), and writes only to --schema.
SEARCHED = {("dq_collector", "ops_schema")}
SCHEMA_ARGUMENT = re.compile(r"--(?P<name>(?:[a-z]+-)*schema)=(?P<value>.*)")
DEV_PREFIX = "dev_dev_user_"  # development mode prefix for the fake workspace's current user


def _leaves(value, path):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _leaves(item, f"{path}.{key}")
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from _leaves(item, f"{path}[{i}]")
    else:
        yield path, value


def personal_schema_violations(resolved_plan: dict) -> list[str]:
    """Problems in a dev `bundle plan`: unresolved references, or writes outside the personal schemas.

    Personal schemas are referenced as ${resources.schemas.<key>.name}; `bundle validate` leaves such
    references as text, `bundle plan` resolves them the way `bundle deploy` does.
    """
    problems = []
    personal = personal_schemas(resolved_plan)
    problems += [f"schema {name} lacks the dev prefix" for name in personal if not name.startswith(DEV_PREFIX)]
    for key, entry in resolved_plan.items():
        for path, value in _leaves(entry.get("new_state", {}).get("value", {}), key):
            if isinstance(value, str) and "${" in value and not ID_REFERENCE.fullmatch(value):
                problems.append(f"unresolved reference at {path}: {value}")
            leaf, schema = path.rsplit(".", 1)[-1], value
            # Jobs hand schemas to scripts as `--<x>-schema=<name>` strings (spark_python_task).
            argument = SCHEMA_ARGUMENT.fullmatch(value) if isinstance(value, str) else None
            if argument:
                leaf, schema = argument["name"].replace("-", "_"), argument["value"]
                if (key.removeprefix("resources.jobs."), leaf) in SEARCHED:
                    continue
            names_schema = leaf in ("schema", "schema_name") or leaf.endswith("_schema")
            if names_schema and leaf not in NOT_WRITTEN and schema not in personal:
                problems.append(f"{path} = {value} is not a personal dev schema")
    return problems


def bundle_dirs(root: Path) -> list[Path]:
    """Every bundle (folder with databricks.yml) under the BUNDLE_ROOTS, relative to root."""
    return sorted(
        p.parent.relative_to(root) for folder in BUNDLE_ROOTS for p in (root / folder).rglob("databricks.yml")
    )
