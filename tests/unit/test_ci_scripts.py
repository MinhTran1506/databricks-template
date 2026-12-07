"""ci/scripts/*.sh: the commands each script runs, checked against stub tools on PATH.

The stubs (`databricks`, `terraform`, `tflint`, `uv`, `uvx`) record every call (working directory
and arguments) and answer as `STUB_<TOOL>[_<WORD>[_<WORD>[_<WORD>]]]_{STDOUT,EXIT}` say, where the
words are the call's first non-option arguments (`STUB_TERRAFORM_PLAN_EXIT=2`). Python runs for real
(`PYTHON`), so the conformance check and the change detection are the repository's own.
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = REPO_ROOT / "ci" / "scripts"
BASH = shutil.which("bash")
STUBBED = ("databricks", "terraform", "tflint", "uv", "uvx")
# CI variables a developer's shell or the CI job itself may have set: the tests set their own.
CI_VARIABLES = ("GITHUB_ENV", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY", "TF_BUILD", "TF_OUT_DIR", "ALLOW_DESTRUCTIVE")
CI_PREFIXES = (
    "INTEGRATION_",
    "REQUIRE_",
    "DATABRICKS_",
    "GITHUB_",
    "SYSTEM_",
    "BUILD_",
    "ARM_",
    "AZURESUBSCRIPTION_",
    "TOOLS_",
)
REFERENCE_HOST = "https://adb-1111111111111111.11.azuredatabricks.net"

pytestmark = pytest.mark.skipif(BASH is None, reason="bash not found (Git Bash on Windows)")

STUB = r"""#!/usr/bin/env bash
name=$(basename "$0")
{ printf '%s\t%s' "$PWD" "$name"; printf ' %s' "$@"; printf '\n'; } >> "$STUB_LOG"
# The settings the call received (suite and Terraform identity), one line per call:
# `<tool>\t<NAME=value> ...`.
{ printf '%s\t' "$name"; env | grep -E '^(INTEGRATION_|REQUIRE_|DATABRICKS_HOST=|ARM_)' | sort | tr '\n' ' '; printf '\n'; } >> "$STUB_ENV_LOG"
words=()
for arg in "$@"; do [[ $arg == -* ]] || words+=("$arg"); done
key=${name^^}
candidates=("$key")
for i in 0 1 2; do
  [[ $i -lt ${#words[@]} ]] || break
  key="${key}_${words[$i]^^}"
  candidates=("$key" "${candidates[@]}")
done
for candidate in "${candidates[@]}"; do
  candidate=${candidate//[^A-Z0-9_]/_}
  out="STUB_${candidate}_STDOUT"
  code="STUB_${candidate}_EXIT"
  if [[ -n ${!out:-} || -n ${!code:-} ]]; then
    if [[ -n ${!out:-} ]]; then cat "${!out}"; fi
    exit "${!code:-0}"
  fi
done
exit 0
"""

CONFORMING = {"bundle": {"name": "reference"}, "run_as": {"service_principal_name": "app-id"}, "resources": {}}
NOT_CONFORMING = {"bundle": {"name": "reference"}, "resources": {}}  # no run_as in test


@dataclass
class Call:
    cwd: str
    command: str


class Harness:
    def __init__(self, tmp_path: Path):
        self.tmp = tmp_path
        self.bin = tmp_path / "bin"
        self.bin.mkdir()
        for name in STUBBED:
            stub = self.bin / name
            stub.write_text(STUB, encoding="utf-8", newline="\n")
            stub.chmod(0o755)
        self.log = tmp_path / "calls.log"
        self.log.touch()
        self.env_log = tmp_path / "env.log"
        self.env_log.touch()
        self.out_dir = tmp_path / "tf"
        self.env: dict[str, str] = {}

    def stdout(self, key: str, text: str) -> None:
        """The stub call `key` (`TERRAFORM_SHOW`) prints `text`."""
        path = self.tmp / f"{key}.out"
        path.write_text(text, encoding="utf-8", newline="\n")
        self.env[f"STUB_{key}_STDOUT"] = path.as_posix()

    def exit(self, key: str, code: int) -> None:
        self.env[f"STUB_{key}_EXIT"] = str(code)

    def run(self, script: str, *args: str, **env: str) -> subprocess.CompletedProcess:
        full_env = {k: v for k, v in os.environ.items() if k not in CI_VARIABLES and not k.startswith(CI_PREFIXES)}
        full_env.update(
            PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            STUB_LOG=self.log.as_posix(),
            STUB_ENV_LOG=self.env_log.as_posix(),
            PYTHON=Path(sys.executable).as_posix(),
            TF_OUT_DIR=self.out_dir.as_posix(),
        )
        full_env.update(self.env)
        full_env.update(env)
        return subprocess.run(
            [BASH, (SCRIPTS / script).as_posix(), *args],
            capture_output=True,
            text=True,
            env=full_env,
            cwd=REPO_ROOT,
            check=False,
        )

    def calls(self, tool: str | None = None) -> list[Call]:
        calls = []
        for line in self.log.read_text(encoding="utf-8").splitlines():
            cwd, command = line.split("\t", 1)
            if tool is None or command.split(" ", 1)[0] == tool:
                calls.append(Call(cwd.replace("\\", "/"), command))
        return calls

    def commands(self, tool: str | None = None) -> list[str]:
        return [c.command for c in self.calls(tool)]

    def variables(self, tool: str) -> list[dict[str, str]]:
        """The INTEGRATION_*, REQUIRE_*, DATABRICKS_HOST and ARM_* variables of each call of `tool`."""
        found = []
        for line in self.env_log.read_text(encoding="utf-8").splitlines():
            name, _, pairs = line.partition("\t")
            if name == tool:
                found.append(dict(pair.split("=", 1) for pair in pairs.split()))
        return found


@pytest.fixture
def ci(tmp_path):
    return Harness(tmp_path)


def validate_json(ci: Harness, config: dict) -> None:
    ci.stdout("DATABRICKS_BUNDLE_VALIDATE", json.dumps(config))


# --- usage -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "script, args",
    [
        ("bundle-validate.sh", ()),
        ("bundle-validate.sh", ("bundles/reference",)),
        ("bundle-deploy.sh", ("bundles/reference",)),
        ("bundle-deploy.sh", ("bundles/reference", "test", "--force")),
        ("bundle-run.sh", ("bundles/reference", "test")),
        ("bundle-run.sh", ("bundles/reference", "test", "reference_e2e", "no-equals-sign")),
        ("tf-plan.sh", ()),
        ("tf-plan.sh", ("dev",)),
        ("tf-plan.sh", ("dev", "00-bootstrap")),  # applied by a platform admin, never by CI
        ("tf-plan.sh", ("uat", "10-azure-foundation")),  # no infra/envs/uat
        ("tf-plan.sh", ("_global", "10-azure-foundation")),
        ("tf-plan.sh", ("dev", "15-account-global")),
        ("tf-apply.sh", ("prod",)),
        ("test.sh", ()),
        ("test.sh", ("everything",)),
        ("test.sh", ("integration",)),
        ("test.sh", ("integration", "e2e-3")),
        ("tf-plan.sh", ("dev", "--base=")),
        ("changes.sh", ()),
        ("changes.sh", ("--base",)),
        ("changes.sh", ("--all", "--base", "HEAD")),
        ("changes.sh", ("--since-last-success", "--branch")),
        ("changes.sh", ("--everything",)),
        ("bundle-deploy-each.sh", ("test",)),
        ("bundle-deploy-each.sh", ("test", "bundles/reference")),  # not a JSON list
        ("bundle-bind.sh", ("bundles/reference", "prod", "reference_e2e")),  # no ID
        ("bundle-bind.sh", ("bundles/reference", "dev", "reference_e2e", "123")),  # dev deploys copies
        ("bundle-bind.sh", ("bundles/reference", "prod", "a b", "123")),
        ("bundle-bind.sh", ("bundles/reference", "prod", "reference_e2e", "12;id")),
        ("bundle-bind.sh", ("bundles/reference", "prod", "reference_e2e", "-t")),
        ("bundle-bind.sh", ("bundles/reference", "prod", "--force-lock", "123")),  # a key is not an option
        ("install-tools.sh", ()),
        ("install-tools.sh", ("uv", "java")),
        ("install-tools.sh", ("--update-checksums", "uv")),
        ("install-tools.sh", ("uv", "--check-checksums")),
        ("report-incomplete.sh", ("test",)),
        ("docs.sh", ("--publish",)),
        ("docs.sh", ("--serve", "extra")),
    ],
)
def test_usage_errors_exit_2_before_running_anything(ci, script, args):
    result = ci.run(script, *args)
    assert result.returncode == 2, result.stderr
    assert "usage" in result.stderr.lower() or "unknown" in result.stderr.lower()
    assert ci.calls() == []


# --- bundles ---------------------------------------------------------------------------------------


def test_validate_checks_every_target_in_the_bundle_folder(ci):
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-validate.sh", "bundles/reference", "dev", "test")
    assert result.returncode == 0, result.stderr
    calls = ci.calls("databricks")
    assert [c.command for c in calls] == [
        "databricks bundle validate --strict -t dev -o json",
        "databricks bundle validate --strict -t test -o json",
    ]
    assert all(c.cwd.endswith("/bundles/reference") for c in calls)
    assert result.stdout.count("reference [dev]: conforms") == 1
    assert result.stdout.count("reference [test]: conforms") == 1


def test_validate_fails_on_a_conformance_violation(ci):
    validate_json(ci, NOT_CONFORMING)
    result = ci.run("bundle-validate.sh", "bundles/reference", "test", "prod")
    assert result.returncode == 1
    assert "must run as a service principal" in result.stdout
    assert len(ci.calls("databricks")) == 1  # stops at the first failing target


def test_validate_fails_when_the_cli_does(ci):
    ci.exit("DATABRICKS_BUNDLE_VALIDATE", 1)
    result = ci.run("bundle-validate.sh", "bundles/reference", "dev")
    assert result.returncode != 0


def test_deploy_validates_first_and_stops_on_a_violation(ci):
    validate_json(ci, NOT_CONFORMING)
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test")
    assert result.returncode == 1
    assert ci.commands("databricks") == ["databricks bundle validate --strict -t test -o json"]


def test_deploy_never_approves_destructive_changes_on_its_own(ci):
    # Without --auto-approve the CLI refuses deletions and recreations (a pipeline's tables) in a
    # non-interactive run: an operator re-runs the deployment with --auto-approve after reading them.
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test")
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks") == [
        "databricks bundle validate --strict -t test -o json",
        "databricks bundle deploy -t test",
    ]
    assert ci.calls("databricks")[-1].cwd.endswith("/bundles/reference")


def test_deploy_passes_auto_approve_when_asked(ci):
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test", "--auto-approve")
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks")[-1] == "databricks bundle deploy -t test --auto-approve"


@pytest.mark.parametrize(
    ("value", "approved"),
    [("true", True), ("false", False), ("", False), ("True", True), ("False", False)],  # Azure: True/False
)
def test_deploy_reads_the_pipelines_allow_destructive_input(ci, value, approved):
    """The CD input arrives as ALLOW_DESTRUCTIVE (true/false, empty on push), so the YAML passes no flags.
    Azure Pipelines renders a boolean parameter as True/False."""
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test", ALLOW_DESTRUCTIVE=value)
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks")[-1] == "databricks bundle deploy -t test" + (" --auto-approve" if approved else "")


def test_deploy_refuses_an_unclear_allow_destructive(ci):
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test", ALLOW_DESTRUCTIVE="yes")
    assert result.returncode == 2
    assert ci.calls() == []


def test_deploy_each_deploys_every_bundle_and_then_reports_the_failed_ones(ci):
    """Azure Pipelines deployment jobs have no matrix: one job deploys the list, a failure does not
    stop the other bundles (like fail-fast: false on GitHub), and the job fails at the end."""
    validate_json(ci, CONFORMING)
    bundles = json.dumps(["bundles/does-not-exist", "bundles/reference"])
    result = ci.run("bundle-deploy-each.sh", "test", bundles, ALLOW_DESTRUCTIVE="True")
    assert result.returncode == 1
    assert ci.commands("databricks") == [
        "databricks bundle validate --strict -t test -o json",
        "databricks bundle deploy -t test --auto-approve",
    ]
    assert ci.calls("databricks")[-1].cwd.endswith("/bundles/reference")
    assert "failed: bundles/does-not-exist" in result.stderr


def test_deploy_each_of_an_empty_list_deploys_nothing(ci):
    result = ci.run("bundle-deploy-each.sh", "prod", "[]")
    assert result.returncode == 0, result.stderr
    assert ci.calls() == []


# Binds run as the target's deploy SP, so the binding lands in the deployment state CI deploys from
# (docs/how-to/adopt-existing-job.md); the plan shows what the pending deployment will do.


def test_bind_validates_binds_then_shows_the_plan_of_the_next_deployment(ci):
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-bind.sh", "bundles/reference", "prod", "reference_e2e", "123456789")
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks") == [
        "databricks bundle validate --strict -t prod -o json",
        "databricks bundle deployment bind reference_e2e 123456789 -t prod --auto-approve",
        "databricks bundle plan -t prod",
    ]
    assert all(c.cwd.endswith("/bundles/reference") for c in ci.calls("databricks"))


def test_bind_takes_a_pipeline_id(ci):
    validate_json(ci, CONFORMING)
    pipeline = "0123abcd-4567-89ef-0123-456789abcdef"
    result = ci.run("bundle-bind.sh", "bundles/reference", "test", "s06_silver", pipeline)
    assert result.returncode == 0, result.stderr
    assert f"databricks bundle deployment bind s06_silver {pipeline} -t test --auto-approve" in ci.commands()


def test_unbind_releases_the_key_and_keeps_the_object(ci):
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-bind.sh", "bundles/reference", "prod", "reference_e2e", "unbind")
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks")[1:] == [
        "databricks bundle deployment unbind reference_e2e -t prod",
        "databricks bundle plan -t prod",
    ]


@pytest.mark.parametrize(
    "branch",
    [
        {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/feature"},
        {"TF_BUILD": "True", "BUILD_SOURCEBRANCH": "refs/heads/feature"},
    ],
)
def test_bind_fails_loudly_outside_main(ci, branch):
    """A skipped job would end green with nothing bound; the script refuses instead, before any call."""
    result = ci.run("bundle-bind.sh", "bundles/reference", "prod", "reference_e2e", "123", **branch)
    assert result.returncode == 1
    assert "main" in result.stderr
    assert ci.calls() == []


@pytest.mark.parametrize("branch", [{"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main"}, {}])
def test_bind_runs_from_main_and_locally(ci, branch):
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-bind.sh", "bundles/reference", "test", "reference_e2e", "123", **branch)
    assert result.returncode == 0, result.stderr


def test_bind_stops_on_a_conformance_violation(ci):
    validate_json(ci, NOT_CONFORMING)
    result = ci.run("bundle-bind.sh", "bundles/reference", "test", "reference_e2e", "123")
    assert result.returncode == 1
    assert ci.commands("databricks") == ["databricks bundle validate --strict -t test -o json"]


# --- re-runs of main -------------------------------------------------------------------------------

GITHUB_MAIN = {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/main"}
AZURE_MAIN = {"TF_BUILD": "True", "BUILD_SOURCEBRANCH": "refs/heads/main"}


@pytest.mark.parametrize(
    "rerun",
    [
        {**GITHUB_MAIN, "GITHUB_RUN_ATTEMPT": "2"},  # "Re-run jobs" / "Re-run failed jobs"
        {**AZURE_MAIN, "SYSTEM_STAGEATTEMPT": "2", "SYSTEM_JOBATTEMPT": "1"},  # "Retry stage"
        {**AZURE_MAIN, "SYSTEM_STAGEATTEMPT": "1", "SYSTEM_JOBATTEMPT": "3"},  # "Rerun failed jobs"
    ],
)
@pytest.mark.parametrize(
    ("script", "args"),
    [
        ("bundle-deploy.sh", ("bundles/reference", "test")),
        ("bundle-deploy-each.sh", ("test", '["bundles/reference"]')),
        ("tf-plan.sh", ("test", "--all")),
        ("tf-apply.sh", ("test", "--all")),
    ],
)
def test_a_rerun_of_main_deploys_and_applies_nothing(ci, script, args, rerun):
    """A re-run keeps its run's commit and change detection (GitHub reuses the outputs of the jobs it
    does not re-run): after a newer successful run it would deploy or apply older code over newer."""
    result = ci.run(script, *args, **rerun)
    assert result.returncode == 1
    assert "start a new run of main" in result.stderr
    assert ci.calls() == []


@pytest.mark.parametrize(
    "run",
    [
        {**GITHUB_MAIN, "GITHUB_RUN_ATTEMPT": "1"},
        {**AZURE_MAIN, "SYSTEM_STAGEATTEMPT": "1", "SYSTEM_JOBATTEMPT": "1"},
        # The shared-dev run of a branch and pull request runs may be re-run: dev only, no promotion.
        {"GITHUB_ACTIONS": "true", "GITHUB_REF": "refs/heads/feature/x", "GITHUB_RUN_ATTEMPT": "3"},
        {"TF_BUILD": "True", "BUILD_SOURCEBRANCH": "refs/pull/7/merge", "SYSTEM_JOBATTEMPT": "2"},
        {},  # a developer's shell
    ],
)
def test_first_runs_of_main_and_reruns_elsewhere_deploy(ci, run):
    validate_json(ci, CONFORMING)
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test", **run)
    assert result.returncode == 0, result.stderr
    assert "databricks bundle deploy -t test" in ci.commands("databricks")


def test_an_unreadable_attempt_number_deploys_nothing(ci):
    result = ci.run("bundle-deploy.sh", "bundles/reference", "test", **GITHUB_MAIN, GITHUB_RUN_ATTEMPT="two")
    assert result.returncode == 1
    assert "attempt" in result.stderr
    assert ci.calls() == []


def test_run_joins_job_parameters(ci):
    result = ci.run("bundle-run.sh", "bundles/reference", "test", "reference_e2e", "seed_batches=1", "mode=full")
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks") == [
        "databricks bundle run -t test reference_e2e --params seed_batches=1,mode=full"
    ]
    assert ci.calls("databricks")[0].cwd.endswith("/bundles/reference")


def test_run_without_parameters(ci):
    assert ci.run("bundle-run.sh", "bundles/reference", "test", "reference_reset").returncode == 0
    assert ci.commands("databricks") == ["databricks bundle run -t test reference_reset"]


def test_run_fails_when_the_run_fails(ci):
    ci.exit("DATABRICKS_BUNDLE_RUN", 1)
    assert ci.run("bundle-run.sh", "bundles/reference", "test", "reference_e2e").returncode == 1


# --- terraform -------------------------------------------------------------------------------------

LAYER10 = "-chdir=infra/layers/10-azure-foundation"


def test_plan_initialises_the_environment_backend_and_plans_with_its_variables(ci, tmp_path):
    ci.exit("TERRAFORM_PLAN", 2)
    ci.stdout(
        "TERRAFORM_SHOW", "Terraform will perform the following actions:\nPlan: 1 to add, 0 to change, 0 to destroy.\n"
    )
    outputs, summary = tmp_path / "outputs", tmp_path / "summary.md"
    result = ci.run(
        "tf-plan.sh",
        "dev",
        "10-azure-foundation",
        GITHUB_OUTPUT=outputs.as_posix(),
        GITHUB_STEP_SUMMARY=summary.as_posix(),
    )
    assert result.returncode == 0, result.stderr
    init, plan, show = ci.commands("terraform")
    assert init == (
        f"terraform {LAYER10} init -input=false -reconfigure -backend-config=../../envs/dev/backend.hcl"
        " -backend-config=key=dev/10-azure-foundation.tfstate"
    )
    assert plan.startswith(f"terraform {LAYER10} plan -input=false -lock-timeout=10m -detailed-exitcode -out=")
    assert plan.endswith(
        "/dev/10-azure-foundation.tfplan -var-file=../../envs/dev/common.tfvars"
        " -var-file=../../envs/dev/10-azure-foundation.tfvars"
    )
    assert show.startswith(f"terraform {LAYER10} show -no-color ")
    assert "changes=true" in outputs.read_text(encoding="utf-8").splitlines()
    text = summary.read_text(encoding="utf-8")
    assert "10-azure-foundation" in text and "Plan: 1 to add, 0 to change, 0 to destroy." in text
    assert (ci.out_dir / "dev" / "10-azure-foundation.txt").is_file()
    assert not list(ci.out_dir.rglob("*.tfplan")), "plan files hold state values: never left on a runner"


def test_plan_of_the_global_layer_uses_its_own_state_and_variables(ci):
    assert ci.run("tf-plan.sh", "_global", "15-account-global").returncode == 0
    init, plan, _ = ci.commands("terraform")
    assert init.endswith(
        "-backend-config=../../envs/_global/backend.hcl -backend-config=key=_global/15-account-global.tfstate"
    )
    assert plan.endswith("/_global/15-account-global.tfplan -var-file=../../envs/_global/15-account-global.tfvars")


def test_plan_all_runs_the_layers_in_apply_order(ci):
    result = ci.run("tf-plan.sh", "test", "--all")
    assert result.returncode == 0, result.stderr
    plans = [c for c in ci.commands("terraform") if " plan " in c]
    assert [p.split()[1] for p in plans] == [
        "-chdir=infra/layers/10-azure-foundation",
        "-chdir=infra/layers/20-databricks-account",
        "-chdir=infra/layers/30-databricks-workspace",
    ]
    assert all("/envs/test/" in p for p in plans)


@pytest.mark.parametrize("selection", [("--base", "HEAD"), ("--base=HEAD",)])  # the second: changes.sh `range`
def test_plan_without_changed_layers_does_nothing(ci, tmp_path, selection):
    outputs = tmp_path / "outputs"
    result = ci.run("tf-plan.sh", "dev", *selection, GITHUB_OUTPUT=outputs.as_posix())
    assert result.returncode == 0, result.stderr
    assert ci.calls("terraform") == []
    assert "changes=false" in outputs.read_text(encoding="utf-8").splitlines()


def test_no_changes_is_reported(ci, tmp_path):
    outputs = tmp_path / "outputs"
    ci.exit("TERRAFORM_PLAN", 0)
    assert ci.run("tf-plan.sh", "dev", "30-databricks-workspace", GITHUB_OUTPUT=outputs.as_posix()).returncode == 0
    assert "changes=false" in outputs.read_text(encoding="utf-8").splitlines()


def test_azure_devops_gets_an_output_variable(ci):
    ci.exit("TERRAFORM_PLAN", 2)
    result = ci.run("tf-plan.sh", "dev", "10-azure-foundation", TF_BUILD="True")
    assert "##vso[task.setvariable variable=changes;isOutput=true]true" in result.stdout


def uploaded_summaries(stdout: str) -> list[Path]:
    prefix = "##vso[task.uploadsummary]"
    return [Path(line.removeprefix(prefix)) for line in stdout.splitlines() if line.startswith(prefix)]


def test_plan_summary_is_attached_to_the_azure_devops_run(ci):
    ci.exit("TERRAFORM_PLAN", 2)
    ci.stdout("TERRAFORM_SHOW", "Plan: 1 to add, 0 to change, 0 to destroy.\n")
    result = ci.run("tf-plan.sh", "dev", "10-azure-foundation", TF_BUILD="True")
    assert result.returncode == 0, result.stderr
    (summary,) = uploaded_summaries(result.stdout)
    assert summary.is_absolute()
    assert "Plan: 1 to add" in summary.read_text(encoding="utf-8")


def test_apply_attaches_each_layers_plan_before_applying_it(ci):
    """One file per layer: the agent may upload a summary after the step, when a shared file would
    hold only the last layer."""
    ci.exit("TERRAFORM_PLAN", 2)
    result = ci.run("tf-apply.sh", "test", "10-azure-foundation", "20-databricks-account", TF_BUILD="True")
    assert result.returncode == 0, result.stderr
    summaries = uploaded_summaries(result.stdout)
    assert [s.name for s in summaries] == ["10-azure-foundation.md", "20-databricks-account.md"]
    assert all(s.stem in s.read_text(encoding="utf-8") for s in summaries)


AZURE_CLI_TASK = {  # what AzureCLI@2 exports to its script (azure-pipelines-tasks, AzureCLIV2)
    "TF_BUILD": "True",
    "AZURESUBSCRIPTION_SERVICE_CONNECTION_ID": "00000000-0000-0000-0000-00000000000a",
    "AZURESUBSCRIPTION_CLIENT_ID": "00000000-0000-0000-0000-00000000000b",
    "AZURESUBSCRIPTION_TENANT_ID": "00000000-0000-0000-0000-00000000000c",
}


def test_terraform_on_azure_devops_authenticates_through_the_service_connection(ci):
    """The provider and the backend request fresh OIDC tokens from Azure Pipelines (SYSTEM_ACCESSTOKEN,
    SYSTEM_OIDCREQUESTURI mapped by the step) for the service connection the task runs with: a long
    apply outlives a single idToken."""
    result = ci.run("tf-plan.sh", "dev", "10-azure-foundation", **AZURE_CLI_TASK)
    assert result.returncode == 0, result.stderr
    for variables in ci.variables("terraform"):
        assert variables["ARM_USE_OIDC"] == "true"
        assert variables["ARM_CLIENT_ID"] == AZURE_CLI_TASK["AZURESUBSCRIPTION_CLIENT_ID"]
        assert variables["ARM_TENANT_ID"] == AZURE_CLI_TASK["AZURESUBSCRIPTION_TENANT_ID"]
        assert (
            variables["ARM_ADO_PIPELINE_SERVICE_CONNECTION_ID"]
            == AZURE_CLI_TASK["AZURESUBSCRIPTION_SERVICE_CONNECTION_ID"]
        )


def test_terraform_keeps_the_identity_the_caller_set(ci):
    result = ci.run("tf-plan.sh", "dev", "10-azure-foundation", ARM_CLIENT_ID="github-client", ARM_USE_OIDC="true")
    assert result.returncode == 0, result.stderr
    (init, *_rest) = ci.variables("terraform")
    assert init == {"ARM_CLIENT_ID": "github-client", "ARM_USE_OIDC": "true"}


def test_a_failed_plan_stops_at_that_layer(ci):
    ci.exit("TERRAFORM_PLAN", 1)
    result = ci.run("tf-plan.sh", "dev", "10-azure-foundation", "20-databricks-account")
    assert result.returncode == 1
    assert [c for c in ci.commands("terraform") if " plan " in c] == [
        c for c in ci.commands("terraform") if " plan " in c and LAYER10 in c
    ]
    assert len([c for c in ci.commands("terraform") if " plan " in c]) == 1


def test_apply_applies_the_saved_plan_of_a_changed_layer(ci):
    ci.exit("TERRAFORM_PLAN", 2)
    result = ci.run("tf-apply.sh", "prod", "30-databricks-workspace")
    assert result.returncode == 0, result.stderr
    commands = ci.commands("terraform")
    assert [c.split()[2] for c in commands] == ["init", "plan", "show", "apply"]
    plan_file = commands[1].split("-out=")[1].split()[0]
    assert (
        commands[3]
        == f"terraform -chdir=infra/layers/30-databricks-workspace apply -input=false -lock-timeout=10m {plan_file}"
    )


def test_apply_skips_a_layer_without_changes(ci):
    ci.exit("TERRAFORM_PLAN", 0)
    result = ci.run("tf-apply.sh", "prod", "30-databricks-workspace")
    assert result.returncode == 0, result.stderr
    assert [c.split()[2] for c in ci.commands("terraform")] == ["init", "plan", "show"]


def test_apply_stops_when_an_apply_fails(ci):
    ci.exit("TERRAFORM_PLAN", 2)
    ci.exit("TERRAFORM_APPLY", 1)
    result = ci.run("tf-apply.sh", "test", "10-azure-foundation", "20-databricks-account")
    assert result.returncode == 1
    assert len([c for c in ci.commands("terraform") if " apply " in c]) == 1


def tf_roots() -> list[str]:
    return sorted(
        {
            p.parent.relative_to(REPO_ROOT).as_posix()
            for d in ("infra/modules", "infra/layers")
            for p in (REPO_ROOT / d).rglob("*.tf")
            if ".terraform" not in p.parts and "tests" not in p.parts
        }
    )


def test_check_runs_every_offline_terraform_check(ci):
    result = ci.run("tf-check.sh")
    assert result.returncode == 0, result.stderr
    commands = ci.commands()
    assert commands[0] == "terraform fmt -check -recursive infra"
    roots = tf_roots()
    validated = [c.split()[1].removeprefix("-chdir=") for c in commands if c.endswith(" validate -no-color")]
    assert validated == roots
    tested = [c.split()[1].removeprefix("-chdir=") for c in commands if c.endswith(" test")]
    assert tested == sorted(
        p.parent.parent.relative_to(REPO_ROOT).as_posix() for p in (REPO_ROOT / "infra").rglob("tests/*.tftest.hcl")
    )
    tflint = [c for c in commands if c.startswith("tflint ")]
    assert tflint[0].startswith("tflint --init --config ") and tflint[0].endswith("/.tflint.hcl")
    assert tflint[1].startswith("tflint --recursive --config ")
    assert commands[-1] == "uvx --from checkov==3.4.14 checkov -d infra --config-file .checkov.yaml"


def test_check_stops_at_the_first_failure(ci):
    ci.exit("TERRAFORM_FMT", 3)
    assert ci.run("tf-check.sh").returncode != 0
    assert ci.commands() == ["terraform fmt -check -recursive infra"]


# --- lint and tests --------------------------------------------------------------------------------


def test_lint_runs_every_check_and_lists_the_failures(ci):
    ci.exit("UV_RUN_RUFF_FORMAT", 1)
    ci.exit("UV_RUN_YAMLLINT", 1)
    result = ci.run("lint.sh")
    assert result.returncode == 1
    commands = ci.commands("uv")
    expected_tools = ["ruff check", "ruff format", "sqlfluff lint", "sqlfluff lint", "yamllint", "shellcheck"]
    assert [" ".join(c.split()[3:5]) if c.split()[3] in ("ruff", "sqlfluff") else c.split()[3] for c in commands][
        : len(expected_tools)
    ] == expected_tools
    dbt = [c for c in ci.calls("uv") if "sqlfluff" in c.command][1]
    assert dbt.cwd.endswith("/src/dbt")
    assert "failed: ruff format, yamllint" in result.stderr


def test_lint_fails_when_a_tool_release_has_no_pinned_checksum(ci, tmp_path):
    # A version bump in ci/versions.env without --update-checksums fails here, before any CI run.
    empty = tmp_path / "tool-checksums.txt"
    empty.write_text("", encoding="utf-8")
    result = ci.run("lint.sh", TOOL_CHECKSUMS=empty.as_posix())
    assert result.returncode == 1
    assert "failed: tool checksums" in result.stderr


def test_lint_fails_when_the_configuration_reference_is_stale(ci):
    ci.exit("UV_RUN_PYTHON_CI_SCRIPTS_CONFIG_REFERENCE_PY", 1)
    result = ci.run("lint.sh")
    assert result.returncode == 1
    assert "uv run --frozen python ci/scripts/config_reference.py --check" in ci.commands("uv")
    assert "failed: configuration reference" in result.stderr


def test_lint_passes_when_every_check_passes(ci):
    result = ci.run("lint.sh")
    assert result.returncode == 0, result.stderr
    shellcheck = next(c for c in ci.commands("uv") if " shellcheck " in c)
    assert "ci/scripts/lib.sh" in shellcheck and "ci/scripts/lint.sh" in shellcheck


@pytest.mark.parametrize(
    "mode, expected",
    [
        ("unit", "uv run --frozen pytest -m not delta tests/unit tests/contract tests/data_quality"),
        ("bundles", "uv run --frozen pytest tests/bundles"),
        (
            "delta",
            (
                "uv run --frozen --with pyspark==4.2.0 --with delta-spark==4.4.1 pytest -m delta"
                " tests/unit tests/contract tests/data_quality"
            ),
        ),
    ],
)
def test_test_modes(ci, mode, expected):
    result = ci.run("test.sh", mode, "-q")
    assert result.returncode == 0, result.stderr
    commands = ci.commands("uv")
    assert commands[0] == f"{expected} -q"
    # Only the unit suite also runs the data products' own tests (see the test below).
    assert len(commands) == (1 + len(PRODUCTS) if mode == "unit" else 1)


PRODUCTS = sorted(p.parent.relative_to(REPO_ROOT).as_posix() for p in REPO_ROOT.glob("bundles/*/*/pyproject.toml"))


def test_unit_tests_run_each_products_own_tests_with_its_settings(ci):
    """bundles/<domain>/<product>/tests have their own pytest settings (-c: pythonpath src); without
    this step CI never runs them. They run from the repository root, in its environment."""
    assert PRODUCTS, "the example product has a pyproject.toml"
    result = ci.run("test.sh", "unit")
    assert result.returncode == 0, result.stderr
    for product in PRODUCTS:
        expected = f"uv run --frozen pytest -c {product}/pyproject.toml --rootdir {product} {product}/tests"
        assert expected in ci.commands("uv")


def test_a_product_run_that_collects_nothing_is_not_a_failure(ci):
    """`test.sh unit -k <expression>` selects tests across the suites: pytest exits 5 for a suite
    without a match, which is no failure of the product's tests."""
    ci.exit("UV_RUN_PYTEST_BUNDLES_SALES_ORDERS_PYPROJECT_TOML", 5)
    result = ci.run("test.sh", "unit", "-k", "nothing_matches")
    assert result.returncode == 0, result.stderr


def test_a_selection_that_matches_only_a_products_tests_still_runs_them(ci):
    """`-k` matching nothing in the repository's own suites (exit 5) must not stop the product run."""
    ci.exit("UV_RUN_PYTEST_NOT_DELTA", 5)
    result = ci.run("test.sh", "unit", "-k", "only_in_a_product")
    assert result.returncode == 0, result.stderr
    assert any("-c bundles/sales/orders/pyproject.toml" in c for c in ci.commands("uv"))


def test_a_selection_that_matches_nothing_anywhere_fails(ci):
    """A typo in `-k` must not pass for a green run: pytest's exit 5 survives when no suite ran a test."""
    ci.exit("UV_RUN_PYTEST", 5)
    result = ci.run("test.sh", "unit", "-k", "nothing_matches")
    assert result.returncode == 5


def test_explicit_test_paths_do_not_run_the_products_tests(ci):
    """`just test tests/unit/test_x.py` picks tests: the product suites are not run with that path too."""
    result = ci.run("test.sh", "unit", "tests/unit/test_changed_layers.py", "-x")
    assert result.returncode == 0, result.stderr
    main_suites = "uv run --frozen pytest -m not delta tests/unit tests/contract tests/data_quality"
    assert ci.commands("uv") == [f"{main_suites} tests/unit/test_changed_layers.py -x"]


def test_a_failing_product_test_fails_the_run(ci):
    ci.exit("UV_RUN_PYTEST_BUNDLES_SALES_ORDERS_PYPROJECT_TOML", 1)
    assert ci.run("test.sh", "unit").returncode == 1


@pytest.mark.parametrize(
    "stage, job_run, module, seed_batches",
    [
        ("reset", "databricks bundle run -t test reference_reset", None, None),
        (
            "e2e-1",
            "databricks bundle run -t test reference_e2e --params seed_batches=1",
            "tests/integration/test_reference_e2e.py",
            "1",
        ),
        (
            "e2e-2",
            "databricks bundle run -t test reference_e2e --params seed_batches=2",
            "tests/integration/test_reference_e2e.py",
            "2",
        ),
        (
            "sql-examples",
            "databricks bundle run -t test reference_sql_examples",
            "tests/integration/test_sql_examples.py",
            None,
        ),
    ],
)
def test_integration_stages_run_their_job_then_check_its_tables(ci, stage, job_run, module, seed_batches):
    validate_json(ci, {"workspace": {"host": REFERENCE_HOST}})
    result = ci.run("test.sh", "integration", stage)
    assert result.returncode == 0, result.stderr
    # bundle run waits for the run and fails with it; the checks then read the target's host.
    assert ci.commands("databricks") == [
        job_run,
        *([] if module is None else ["databricks bundle validate -t test -o json"]),
    ]
    assert all(c.cwd.endswith("/bundles/reference") for c in ci.calls("databricks"))
    if module is None:
        assert ci.commands("uv") == []
        return
    assert ci.commands("uv") == [f"uv run --frozen pytest -m integration {module}"]
    (variables,) = ci.variables("uv")
    assert variables.pop("INTEGRATION_STAGE", None) == seed_batches
    assert variables == {"INTEGRATION_TARGET": "test", "REQUIRE_INTEGRATION": "1", "DATABRICKS_HOST": REFERENCE_HOST}


def test_integration_passes_pytest_arguments_and_the_chosen_target(ci):
    validate_json(ci, {"workspace": {"host": REFERENCE_HOST}})
    result = ci.run("test.sh", "integration", "e2e-1", "-x", INTEGRATION_TARGET="dev")
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks") == [
        "databricks bundle run -t dev reference_e2e --params seed_batches=1",
        "databricks bundle validate -t dev -o json",
    ]
    assert ci.commands("uv") == ["uv run --frozen pytest -m integration tests/integration/test_reference_e2e.py -x"]
    assert ci.variables("uv")[0]["INTEGRATION_TARGET"] == "dev"


@pytest.mark.parametrize("variable", ["DATABRICKS_HOST", "DATABRICKS_CONFIG_PROFILE"])
def test_integration_keeps_a_workspace_the_caller_chose(ci, variable):
    result = ci.run("test.sh", "integration", "sql-examples", **{variable: "chosen"})
    assert result.returncode == 0, result.stderr
    assert ci.commands("databricks") == ["databricks bundle run -t test reference_sql_examples"]


def test_integration_never_targets_prod(ci):
    """The reference bundle is deployed to dev and test only (Terraform creates no prod_reference)."""
    result = ci.run("test.sh", "integration", "reset", INTEGRATION_TARGET="prod")
    assert result.returncode == 2
    assert ci.calls() == []


def test_integration_checks_nothing_when_the_job_fails(ci):
    ci.exit("DATABRICKS_BUNDLE_RUN", 1)
    result = ci.run("test.sh", "integration", "e2e-2")
    assert result.returncode != 0
    assert ci.commands("uv") == []


def test_suites_that_must_run_in_ci_fail_instead_of_skipping(ci):
    for mode, variable in (("bundles", "REQUIRE_DATABRICKS_CLI"), ("delta", "REQUIRE_DELTA")):
        result = ci.run("test.sh", mode)
        assert f"{variable}=1" in result.stderr, mode


# --- docs ------------------------------------------------------------------------------------------


def test_docs_builds_the_site_strictly_with_only_the_docs_dependencies(ci, tmp_path):
    site = tmp_path / "site"
    result = ci.run("docs.sh", SITE_DIR=site.as_posix())
    assert result.returncode == 0, result.stderr
    assert ci.commands("uv") == [
        f"uv run --frozen --only-group docs mkdocs build --strict --site-dir {site.as_posix()}"
    ]


def test_docs_without_a_site_folder_only_checks_the_build(ci):
    result = ci.run("docs.sh")
    assert result.returncode == 0, result.stderr
    (command,) = ci.commands("uv")
    assert command.startswith("uv run --frozen --only-group docs mkdocs build --strict --site-dir ")
    assert "/site" in command


def test_docs_serves_a_strict_preview(ci):
    result = ci.run("docs.sh", "--serve")
    assert result.returncode == 0, result.stderr
    assert ci.commands("uv") == ["uv run --frozen --only-group docs mkdocs serve --strict"]


def test_docs_fails_when_the_build_does(ci):
    ci.exit("UV_RUN", 1)
    assert ci.run("docs.sh").returncode == 1


# --- tool versions ---------------------------------------------------------------------------------


def test_versions_file_is_plain_key_value():
    for line in (REPO_ROOT / "ci" / "versions.env").read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#"):
            key, _, value = line.partition("=")
            assert key.isupper() and key.replace("_", "").isalnum(), line
            assert value and not any(ch in value for ch in " \"'$`"), line


def test_export_versions_to_github_actions(ci, tmp_path):
    env_file = tmp_path / "github_env"
    assert ci.run("export-versions.sh", GITHUB_ENV=env_file.as_posix()).returncode == 0
    lines = env_file.read_text(encoding="utf-8").splitlines()
    assert "DATABRICKS_CLI_VERSION=1.30.0" in lines
    assert all("=" in line and not line.startswith("#") for line in lines)


def test_export_versions_to_azure_devops(ci):
    result = ci.run("export-versions.sh", TF_BUILD="True")
    assert "##vso[task.setvariable variable=TERRAFORM_VERSION]1.17.3" in result.stdout.splitlines()


def test_export_versions_prints_them_elsewhere(ci):
    result = ci.run("export-versions.sh")
    assert "CHECKOV_VERSION=3.4.14" in result.stdout.splitlines()


def test_export_versions_pins_the_python_uv_runs(ci, tmp_path):
    """uv reads UV_PYTHON: on Azure Pipelines nothing else selects the pinned Python."""
    env_file = tmp_path / "github_env"
    assert ci.run("export-versions.sh", GITHUB_ENV=env_file.as_posix()).returncode == 0
    assert "UV_PYTHON=3.12" in env_file.read_text(encoding="utf-8").splitlines()
    result = ci.run("export-versions.sh", TF_BUILD="True")
    assert "##vso[task.setvariable variable=UV_PYTHON]3.12" in result.stdout.splitlines()


def test_export_versions_keeps_the_github_azure_login_in_the_jobs_temporary_folder(ci, tmp_path):
    """azure/login writes to ~/.azure by default, which every job of a runner's OS user shares: the
    runner empties RUNNER_TEMP after each job. AzureCLI@2 already uses a folder of its own."""
    env_file = tmp_path / "github_env"
    runner_temp = tmp_path / "runner-temp"
    result = ci.run("export-versions.sh", GITHUB_ENV=env_file.as_posix(), RUNNER_TEMP=runner_temp.as_posix())
    assert result.returncode == 0
    assert f"AZURE_CONFIG_DIR={runner_temp.as_posix()}/azure" in env_file.read_text(encoding="utf-8").splitlines()
    assert "AZURE_CONFIG_DIR" not in ci.run("export-versions.sh", TF_BUILD="True").stdout


# --- tool installation -----------------------------------------------------------------------------

VERSIONS = dict(
    line.split("=", 1)
    for line in (REPO_ROOT / "ci" / "versions.env").read_text(encoding="utf-8").splitlines()
    if line and not line.startswith("#")
)
DATABRICKS, TERRAFORM, TFLINT, UV = (
    VERSIONS[k] for k in ("DATABRICKS_CLI_VERSION", "TERRAFORM_VERSION", "TFLINT_VERSION", "UV_VERSION")
)
PLATFORMS = ("linux_amd64", "linux_arm64", "darwin_amd64", "darwin_arm64")
UV_TRIPLES = {
    "linux_amd64": "x86_64-unknown-linux-gnu",
    "linux_arm64": "aarch64-unknown-linux-gnu",
    "darwin_amd64": "x86_64-apple-darwin",
    "darwin_arm64": "aarch64-apple-darwin",
}


def release(tool: str, platform: str = "linux_amd64") -> tuple[str, str, tuple[str, ...]]:
    """(published sums URL, archive URL, files in the archive): the release assets of each project."""
    if tool == "uv":
        base, triple = f"https://github.com/astral-sh/uv/releases/download/{UV}", UV_TRIPLES[platform]
        return (
            f"{base}/uv-{triple}.tar.gz.sha256",
            f"{base}/uv-{triple}.tar.gz",
            (f"uv-{triple}/uv", f"uv-{triple}/uvx"),
        )
    if tool == "databricks":
        base = f"https://github.com/databricks/cli/releases/download/v{DATABRICKS}"
        return (
            f"{base}/databricks_cli_{DATABRICKS}_SHA256SUMS",
            f"{base}/databricks_cli_{DATABRICKS}_{platform}.zip",
            ("databricks",),
        )
    if tool == "terraform":
        base = f"https://releases.hashicorp.com/terraform/{TERRAFORM}"
        return (
            f"{base}/terraform_{TERRAFORM}_SHA256SUMS",
            f"{base}/terraform_{TERRAFORM}_{platform}.zip",
            ("terraform",),
        )
    base = f"https://github.com/terraform-linters/tflint/releases/download/v{TFLINT}"
    return f"{base}/checksums.txt", f"{base}/tflint_{platform}.zip", ("tflint",)


RELEASES = {tool: release(tool) for tool in ("databricks", "terraform", "tflint", "uv")}
# Answers `curl ... -o <file> <url>` from $DOWNLOADS/<last URL segment>, logging each URL.
CURL = r"""#!/usr/bin/env bash
out="" url=""
while [[ $# -gt 0 ]]; do
  case "$1" in
  -o | --retry | --max-time) [[ $1 == -o ]] && out="$2"; shift 2 ;;
  -*) shift ;;
  *) url="$1"; shift ;;
  esac
done
printf '%s\n' "$url" >> "$CURL_LOG"
src="$DOWNLOADS/${url##*/}"
[[ -f $src ]] || { echo "curl: (22) The requested URL returned error: 404 $url" >&2; exit 22; }
cp "$src" "$out"
"""


def pinned_lines(path: Path) -> set[tuple[str, str]]:
    """The (sha256, archive URL) pairs of a checksums file, without its comments."""
    lines = path.read_text(encoding="utf-8").splitlines()
    return {tuple(line.split()) for line in lines if line.strip() and not line.startswith("#")}


class Downloads:
    def __init__(self, ci: Harness, tmp_path: Path):
        self.dir = tmp_path / "downloads"
        self.dir.mkdir()
        self.log = tmp_path / "curl.log"
        self.log.touch()
        self.tools = tmp_path / "tools"
        self.checksums = tmp_path / "tool-checksums.txt"
        self.checksums.touch()
        curl = ci.bin / "curl"
        curl.write_text(CURL, encoding="utf-8", newline="\n")
        curl.chmod(0o755)
        ci.env.update(DOWNLOADS=self.dir.as_posix(), CURL_LOG=self.log.as_posix(), TOOLS_PLATFORM="linux_amd64")
        ci.env.update(TOOLS_DIR=self.tools.as_posix(), TOOL_CHECKSUMS=self.checksums.as_posix())

    def publish(self, tool: str, checksum: str | None = None, pin: bool = True) -> None:
        """Put the tool's archive where the fake curl finds it and pin its SHA-256 (or `checksum`)."""
        _sums_url, archive_url, files = RELEASES[tool]
        archive = self.dir / archive_url.rsplit("/", 1)[1]
        if archive.name.endswith(".zip"):
            with zipfile.ZipFile(archive, "w") as zf:
                for name in files:
                    zf.writestr(name, f"#!/bin/sh\necho {name}\n")
        else:
            with tarfile.open(archive, "w:gz") as tf:
                for name in files:
                    data = f"#!/bin/sh\necho {name}\n".encode()
                    info = tarfile.TarInfo(name)
                    info.size, info.mode = len(data), 0o755
                    tf.addfile(info, io.BytesIO(data))
        if pin:
            digest = checksum or hashlib.sha256(archive.read_bytes()).hexdigest()
            with self.checksums.open("a", encoding="utf-8", newline="\n") as out:
                out.write(f"{digest}  {archive_url}\n")

    def publish_sums(self) -> set[tuple[str, str]]:
        """Publish every release's sums file (all platforms); return the pairs they list."""
        listed = set()
        for tool in RELEASES:
            for platform in PLATFORMS:
                sums_url, archive_url, _files = release(tool, platform)
                digest = hashlib.sha256(f"{tool} {platform}".encode()).hexdigest()
                with (self.dir / sums_url.rsplit("/", 1)[1]).open("a", encoding="utf-8", newline="\n") as out:
                    out.write(f"{digest}  {archive_url.rsplit('/', 1)[1]}\n")
                listed.add((digest, archive_url))
        return listed

    def urls(self) -> list[str]:
        return self.log.read_text(encoding="utf-8").splitlines()


@pytest.fixture
def downloads(ci, tmp_path):
    return Downloads(ci, tmp_path)


@pytest.mark.parametrize("tool", sorted(RELEASES))
def test_install_puts_the_pinned_release_into_the_tools_folder(ci, downloads, tool):
    downloads.publish(tool)
    result = ci.run("install-tools.sh", tool)
    assert result.returncode == 0, result.stderr
    _sums_url, archive_url, files = RELEASES[tool]
    assert downloads.urls() == [archive_url]  # the checksum is committed, not downloaded with it
    for name in files:
        binary = downloads.tools / name.rsplit("/", 1)[-1]
        assert binary.read_text(encoding="utf-8") == f"#!/bin/sh\necho {name}\n"
        assert os.access(binary, os.X_OK)


def test_install_hands_the_tools_folder_to_later_steps(ci, downloads, tmp_path):
    downloads.publish("uv")
    github_path = tmp_path / "github_path"
    result = ci.run("install-tools.sh", "uv", TF_BUILD="True", GITHUB_PATH=github_path.as_posix())
    assert result.returncode == 0, result.stderr
    assert f"##vso[task.prependpath]{downloads.tools.as_posix()}" in result.stdout.splitlines()
    assert github_path.read_text(encoding="utf-8").splitlines() == [downloads.tools.as_posix()]


def test_install_refuses_an_archive_whose_checksum_differs(ci, downloads):
    """A release asset replaced after its checksum was committed is not installed."""
    downloads.publish("terraform", checksum="f" * 64)
    result = ci.run("install-tools.sh", "terraform")
    assert result.returncode == 1
    assert "checksum" in result.stderr
    assert not (downloads.tools / "terraform").exists()


def test_install_refuses_a_release_without_a_pinned_checksum(ci, downloads):
    downloads.publish("tflint", pin=False)
    result = ci.run("install-tools.sh", "tflint")
    assert result.returncode == 1
    assert "no pinned checksum" in result.stderr and "--update-checksums" in result.stderr
    assert downloads.urls() == []


def test_install_fails_for_a_platform_without_releases(ci, downloads):
    result = ci.run("install-tools.sh", "uv", TOOLS_PLATFORM="windows_amd64")
    assert result.returncode == 1
    assert "windows_amd64" in result.stderr
    assert downloads.urls() == []


def test_update_checksums_pins_every_tool_and_platform_from_the_release_sums(ci, downloads):
    listed = downloads.publish_sums()
    result = ci.run("install-tools.sh", "--update-checksums")
    assert result.returncode == 0, result.stderr
    assert pinned_lines(downloads.checksums) == listed
    assert len(listed) == len(RELEASES) * len(PLATFORMS)
    # Only sums files are downloaded, each once (a project lists every platform in one file).
    assert sorted(downloads.urls()) == sorted({release(t, p)[0] for t in RELEASES for p in PLATFORMS})


def test_update_checksums_fails_when_a_release_lists_no_checksum(ci, downloads):
    downloads.publish_sums()
    sums = downloads.dir / RELEASES["terraform"][0].rsplit("/", 1)[1]
    sums.write_text("", encoding="utf-8")
    before = downloads.checksums.read_text(encoding="utf-8")
    result = ci.run("install-tools.sh", "--update-checksums")
    assert result.returncode == 1
    assert "terraform" in result.stderr
    assert downloads.checksums.read_text(encoding="utf-8") == before  # nothing half-written


def test_check_checksums_lists_the_releases_without_a_pin(ci, downloads):
    listed = sorted(downloads.publish_sums(), key=lambda pair: pair[1])
    downloads.checksums.write_text(
        "".join(f"{digest}  {url}\n" for digest, url in listed[1:]), encoding="utf-8", newline="\n"
    )
    result = ci.run("install-tools.sh", "--check-checksums")
    assert result.returncode == 1
    assert listed[0][1] in result.stderr
    downloads.checksums.write_text("".join(f"{d}  {u}\n" for d, u in listed), encoding="utf-8", newline="\n")
    assert ci.run("install-tools.sh", "--check-checksums").returncode == 0
    assert downloads.urls() == []  # offline


def test_the_committed_checksums_cover_every_tool_and_platform(ci):
    """ci/tool-checksums.txt follows ci/versions.env (lint.sh runs the same check)."""
    result = ci.run("install-tools.sh", "--check-checksums")
    assert result.returncode == 0, result.stderr


def test_report_incomplete_fails_the_run_and_says_why(ci):
    """The last stage of an Azure DevOps run that skipped a needed stage: a failed run keeps
    last_success.py at the previous success, so the next run applies the skipped changes."""
    result = ci.run("report-incomplete.sh")
    assert result.returncode == 1
    assert "did not succeed" in result.stderr and "next run" in result.stderr


# --- changes ---------------------------------------------------------------------------------------


def read_outputs(path: Path) -> dict[str, str]:
    return dict(line.split("=", 1) for line in path.read_text(encoding="utf-8").splitlines())


NOTHING_CHANGED = {
    "bundles": "[]",
    "dev": "[]",
    "test": "[]",
    "prod": "[]",
    "integration": "false",
    "layers": "[]",
    "layer_envs": "[]",
    "terraform": "false",
}


def test_changes_all_selects_every_bundle_and_layer(ci, tmp_path, script_module):
    registry = script_module("ci/scripts/changed_bundles.py").load_registry()
    out = tmp_path / "outputs"
    result = ci.run("changes.sh", "--all", GITHUB_OUTPUT=out.as_posix())
    assert result.returncode == 0, result.stderr
    outputs = read_outputs(out)
    assert outputs["range"] == "--all"
    assert json.loads(outputs["bundles"]) == sorted(registry)
    for target in ("test", "prod"):
        assert json.loads(outputs[target]) == sorted(f for f, e in registry.items() if target in e.deploy)
    assert json.loads(outputs["dev"]) == sorted(f for f, e in registry.items() if e.deploy)
    assert outputs["integration"] == "true"
    assert json.loads(outputs["layer_envs"]) == ["dev", "test", "prod", "_global"]
    assert {"layer": "30-databricks-workspace", "env": "prod"} in json.loads(outputs["layers"])
    assert outputs["terraform"] == "true"


@pytest.mark.parametrize("selection", [("--base", "HEAD"), ("--base=HEAD",)])
def test_changes_of_nothing_select_nothing(ci, tmp_path, selection):
    out = tmp_path / "outputs"
    result = ci.run("changes.sh", *selection, GITHUB_OUTPUT=out.as_posix())
    assert result.returncode == 0, result.stderr
    assert read_outputs(out) == {"range": "--base=HEAD", **NOTHING_CHANGED}


def test_changes_hand_azure_devops_output_variables(ci):
    result = ci.run("changes.sh", "--base", "HEAD", TF_BUILD="True")
    assert result.returncode == 0, result.stderr
    assert "##vso[task.setvariable variable=test;isOutput=true][]" in result.stdout.splitlines()


@contextmanager
def fake_github(status: int = 200, runs: list[dict] | None = None) -> Iterator[tuple[dict[str, str], list[str]]]:
    """A local Actions API answering every request; yields the job variables and the request paths."""
    paths: list[str] = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):  # the API name of http.server
            paths.append(self.path)
            body = json.dumps({"workflow_runs": runs or []}).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    env = {
        "GITHUB_ACTIONS": "true",
        "GITHUB_API_URL": f"http://127.0.0.1:{server.server_port}",
        "GITHUB_REPOSITORY": "example-org/lakehouse",
        "GITHUB_WORKFLOW_REF": "example-org/lakehouse/.github/workflows/cd-bundles.yml@refs/heads/main",
        "GITHUB_TOKEN": "token",
        "NO_PROXY": "127.0.0.1",  # a proxy of the developer's machine must not answer for the fake
        "no_proxy": "127.0.0.1",
    }
    try:
        yield env, paths
    finally:
        server.shutdown()
        server.server_close()


def head_commit() -> str:
    return subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True, cwd=REPO_ROOT
    ).stdout.strip()


def test_changes_since_the_last_successful_run_diff_from_its_commit(ci, tmp_path):
    out = tmp_path / "outputs"
    head = head_commit()
    with fake_github(runs=[{"head_sha": head}]) as (env, paths):
        result = ci.run("changes.sh", "--since-last-success", GITHUB_OUTPUT=out.as_posix(), **env)
    assert result.returncode == 0, result.stderr
    assert read_outputs(out) == {"range": f"--base={head}", **NOTHING_CHANGED}
    (path,) = paths
    assert path.startswith("/repos/example-org/lakehouse/actions/workflows/cd-bundles.yml/runs?branch=main&")


@pytest.mark.parametrize(
    ("runs", "reason"),
    [
        ([], "no successful run"),  # the first run of the pipeline
        ([{"head_sha": "f" * 40}], "not in this clone"),  # a shallow clone
    ],
)
def test_changes_without_a_usable_last_success_select_everything(ci, tmp_path, runs, reason):
    out = tmp_path / "outputs"
    with fake_github(runs=runs) as (env, _paths):
        result = ci.run("changes.sh", "--since-last-success", "--branch", "main", GITHUB_OUTPUT=out.as_posix(), **env)
    assert result.returncode == 0, result.stderr
    assert read_outputs(out)["range"] == "--all"
    assert reason in result.stderr


def test_changes_refuse_a_run_older_than_the_last_successful_one(ci, tmp_path, git_history):
    """Re-running an old run would otherwise select everything and deploy its older commit."""
    older = git_history.commit({"README.md": "a\n"})
    newer = git_history.commit({"README.md": "b\n"})
    git_history.checkout(older)
    out = tmp_path / "outputs"
    with fake_github(runs=[{"head_sha": newer}]) as (env, _paths):
        result = ci.run("changes.sh", "--since-last-success", GITHUB_OUTPUT=out.as_posix(), **env, **git_history.env)
    assert result.returncode == 1
    assert "older than the last successful run" in result.stderr
    assert not out.exists() or out.read_text(encoding="utf-8") == ""


def test_changes_select_everything_when_main_was_rewritten(ci, tmp_path, git_history):
    root = git_history.commit({"README.md": "a\n"})
    replaced = git_history.commit({"README.md": "b\n"})
    git_history.checkout(root)
    git_history.commit({"README.md": "c\n"})  # main rewritten: the last success is on no path to HEAD
    out = tmp_path / "outputs"
    with fake_github(runs=[{"head_sha": replaced}]) as (env, _paths):
        result = ci.run("changes.sh", "--since-last-success", GITHUB_OUTPUT=out.as_posix(), **env, **git_history.env)
    assert result.returncode == 0, result.stderr
    assert read_outputs(out)["range"] == "--all"
    assert "not an ancestor" in result.stderr


def test_changes_select_the_bundle_a_file_left_and_the_one_it_joined(ci, tmp_path, git_history):
    job = "resources:\n  jobs:\n    x: {}\n"
    before = git_history.commit({"bundles/sales/orders/resources/x.job.yml": job})
    git_history.commit({"bundles/sales/orders/resources/x.job.yml": None, "bundles/reference/resources/x.job.yml": job})
    out = tmp_path / "outputs"
    result = ci.run("changes.sh", "--base", before, GITHUB_OUTPUT=out.as_posix(), **git_history.env)
    assert result.returncode == 0, result.stderr
    assert {"bundles/reference", "bundles/sales/orders"} <= set(json.loads(read_outputs(out)["bundles"]))


def test_changes_of_a_first_push_select_everything(ci, tmp_path):
    # GitHub's `before` of a push that creates the branch is all zeros: no commit to diff from.
    out = tmp_path / "outputs"
    result = ci.run("changes.sh", "--base", "0" * 40, GITHUB_OUTPUT=out.as_posix())
    assert result.returncode == 0, result.stderr
    assert read_outputs(out)["range"] == "--all"
    assert "first push" in result.stderr


def test_changes_fail_when_the_integration_selection_does(ci, tmp_path):
    """A failed selection must not read as "the integration suite runs" (or "it does not")."""
    python = tmp_path / "python"
    python.write_text(
        "#!/usr/bin/env bash\n"
        'for arg in "$@"; do [[ $arg != --integration ]] || exit 3; done\n'
        f'exec "{Path(sys.executable).as_posix()}" "$@"\n',
        encoding="utf-8",
        newline="\n",
    )
    python.chmod(0o755)
    out = tmp_path / "outputs"
    result = ci.run("changes.sh", "--all", PYTHON=python.as_posix(), GITHUB_OUTPUT=out.as_posix())
    assert result.returncode != 0
    assert "integration" not in read_outputs(out)


def test_changes_fail_when_the_ci_api_does(ci, tmp_path):
    """Guessing "nothing changed" would skip deployments; selecting everything would hide the outage."""
    out = tmp_path / "outputs"
    with fake_github(status=500) as (env, _paths):
        result = ci.run("changes.sh", "--since-last-success", GITHUB_OUTPUT=out.as_posix(), **env)
    assert result.returncode != 0
    assert not out.exists() or out.read_text(encoding="utf-8") == ""
