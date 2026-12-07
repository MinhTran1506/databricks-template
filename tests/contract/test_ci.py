"""CI configuration contracts: the bundle registry and the pipelines of each CI option.

The registry (ci/bundle-paths.yml) must match the bundles in the repository: a bundle CI does not
know about is never validated, deployed or tested after a change; a bundle whose trigger paths miss a
folder it syncs or builds is not redeployed when that folder changes.

The GitHub Actions workflows (.github/workflows) only wire tools, identities and the scripts of
ci/scripts; the rules below keep cloud identities, self-hosted runners and write permissions where
they belong (ci/README.md). They skip when the option was removed (ci/README.md "Choose one option").
"""

from __future__ import annotations

import itertools
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

from bundle_references import outside_references

REPO_ROOT = Path(__file__).resolve().parents[2]
REGISTRY = REPO_ROOT / "ci" / "bundle-paths.yml"
BUNDLE_ROOTS = ("bundles", "migration")
# Deployed to dev and test only: Terraform creates the reference catalogs there, never in prod.
TEST_ONLY = {"bundles/reference", "bundles/reference-sources"}


@pytest.fixture(scope="module")
def cb(script_module):
    return script_module("ci/scripts/changed_bundles.py")


@pytest.fixture(scope="module")
def registry(cb):
    return cb.load_registry(REGISTRY)


def bundle_folders() -> list[str]:
    return sorted(
        p.parent.relative_to(REPO_ROOT).as_posix()
        for root in BUNDLE_ROOTS
        for p in (REPO_ROOT / root).rglob("databricks.yml")
    )


def test_every_bundle_is_registered(registry):
    assert sorted(registry) == bundle_folders()


@pytest.mark.parametrize("folder", bundle_folders())
def test_trigger_paths_cover_the_bundle_and_what_it_uses(cb, registry, folder):
    entry = registry[folder]
    own = f"{folder}/x" if folder != "bundles/_shared/resource-library" else f"{folder}/resources/x.yml"
    uncovered = sorted(
        path
        for path in {own, "bundles/_shared/targets.yml", *outside_references(REPO_ROOT, folder)}
        if not any(cb.glob_match(glob, path) for glob in entry.paths)
    )
    assert not uncovered, f"{folder}: add trigger paths to ci/bundle-paths.yml for {uncovered}"


def test_outside_references_are_found(cb):
    """The scan above must see what a bundle really uses, or the coverage test proves nothing."""
    references = outside_references(REPO_ROOT, "bundles/reference")
    assert "src/jobs/seed_reference_data.py" in references
    assert "src/dataplatform/x" in references  # the artifact (a folder)
    assert "bundles/_shared/targets.yml" in references


def test_deploy_environments(registry):
    for folder, entry in registry.items():
        if folder in TEST_ONLY:
            assert entry.deploy == ("test",), folder
        elif folder == "bundles/_shared/resource-library":
            assert entry.deploy == (), "the resource library is validated, never deployed"
        else:
            assert entry.deploy == ("test", "prod"), folder
    assert [f for f, e in registry.items() if e.integration] == ["bundles/reference"]


def test_example_product_snippet_is_its_registry_entry():
    """bundles/sales/orders is generated from the template: its snippet is what every new product pastes."""
    snippet = (REPO_ROOT / "bundles" / "sales" / "orders" / "ci-paths.snippet").read_text(encoding="utf-8")
    pasted = yaml.safe_load("bundles:\n" + snippet)["bundles"]
    committed = yaml.safe_load(REGISTRY.read_text(encoding="utf-8"))["bundles"]
    assert pasted == {"bundles/sales/orders": committed["bundles/sales/orders"]}


# --- GitHub Actions --------------------------------------------------------------------------------

GITHUB = REPO_ROOT / ".github"
WORKFLOWS = GITHUB / "workflows"
WORKFLOW_FILES = ("ci.yml", "cd-bundles.yml", "terraform.yml", "docs.yml", "bundle-bind.yml")
github_option = pytest.mark.skipif(not WORKFLOWS.is_dir(), reason="GitHub Actions option removed (ci/README.md)")


def _versions() -> dict[str, str]:
    lines = (REPO_ROOT / "ci" / "versions.env").read_text(encoding="utf-8").splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


VERSIONS = _versions()
# Every action at a commit, not a tag: a tag can be moved to other code, and these steps run with
# the test and prod identities. The release each commit is (the `# vX.Y.Z` comment Dependabot keeps
# up to date) was resolved with git ls-remote on 2026-12-07. Dependabot proposes new commits; update
# this list in the same pull request. The Databricks CLI, Terraform and tflint come from
# install-tools.sh (checksums in ci/tool-checksums.txt), not from setup actions.
ALLOWED_ACTIONS = {
    "actions/checkout": ("3d3c42e5aac5ba805825da76410c181273ba90b1", "v7.0.1"),
    "actions/setup-java": ("d1374f8ac74474200d16ef8ecee22c7ae7a51880", "v6.3.0"),
    "actions/upload-artifact": ("cf430e030ddbb5b0abf93d22962f4752f3646cd9", "v7.0.2"),
    "actions/download-artifact": ("9000827ccba6bdab643e8b6fd33ac0654aef8333", "v8.0.2"),
    "actions/github-script": ("3a2844b7e9c422d3c10d287c895573f7108da1b3", "v9.0.0"),
    "astral-sh/setup-uv": ("36300bab3f61b84e19f32b6bd26b7897f3c7e951", "v10.4.2"),
    "azure/login": ("a641126d1b8aa4d1fa005f4f92df94a3a4c4c906", "v3.1.0"),
    # The optional GitHub Pages publication of the documentation site (docs.yml).
    "actions/upload-pages-artifact": ("fc324d3547104276b827a68afc52ff2a11cc49c9", "v5.0.0"),
    "actions/deploy-pages": ("368f82528645a54fb793d4d04e342629a3f51346", "v5.0.1"),
}
USES_LINE = re.compile(r"^\s*(?:-\s+)?uses:\s+(\S+?)@(\S+)(?:\s+#\s*(\S+))?\s*$")
# Self-hosted runners per trust level: the dev identities serve pull request plans and runs from any
# branch, so their runners never run a job of the test or prod identities (ci/README.md "Runners").
DEV_RUNNERS = "${{ fromJSON(vars.DEV_RUNNER_LABELS) }}"
RELEASE_RUNNERS = "${{ fromJSON(vars.RELEASE_RUNNER_LABELS) }}"
DEV_ENVIRONMENTS = {"dev", "infra-dev"}
# The CLIs each script needs, installed by install-tools.sh into the job's temporary folder.
TOOLS_OF_SCRIPT = {
    "bundle-validate.sh": {"databricks"},
    "bundle-deploy.sh": {"databricks"},
    "bundle-deploy-each.sh": {"databricks"},
    "bundle-bind.sh": {"databricks"},
    "test.sh bundles": {"databricks"},
    "test.sh integration": {"databricks"},
    "tf-plan.sh": {"terraform"},
    "tf-apply.sh": {"terraform"},
    "tf-check.sh": {"terraform", "tflint"},
}
# The federated credentials of layer 00: deploy SPs trust environment:<env>, Terraform SPs
# environment:infra-<env>; the run SP has none (it only runs jobs).
BUNDLE_ENVIRONMENTS = {"dev", "test", "prod"}
TERRAFORM_ENVIRONMENTS = {"infra-dev", "infra-test", "infra-prod"}
# GitHub's environment for Pages deployments (docs.yml publish): no Azure identity trusts it.
PAGES_ENVIRONMENT = "github-pages"
# docs.yml publishes from main only, and only when the repository variable enables it.
PUBLISH_DOCS = "github.event_name != 'pull_request' && github.ref == 'refs/heads/main' && vars.DOCS_PUBLISH == 'true'"
VERSION_INPUTS = {"version", "terraform_version", "tflint_version", "java-version", "python-version"}
SAME_REPOSITORY = "github.event.pull_request.head.repo.full_name == github.repository"
NOT_A_PULL_REQUEST = ("github.event_name == 'push'", "github.event_name != 'pull_request'")
SCRIPT = re.compile(r"\bci/scripts/([\w.-]+)")


def _workflow(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text(encoding="utf-8"))


def _triggers(workflow: dict) -> dict:
    triggers = workflow.get("on", workflow.get(True))  # PyYAML reads the key `on` as True
    return {triggers: None} if isinstance(triggers, str) else dict(triggers)


def _jobs():
    for name in WORKFLOW_FILES:
        workflow = _workflow(name)
        for job_id, job in workflow["jobs"].items():
            yield name, workflow, job_id, job


def _steps():
    for name, _workflow_doc, job_id, job in _jobs():
        for step in job.get("steps", []):
            yield f"{name}:{job_id}", step


def _environment(job: dict) -> str | None:
    environment = job.get("environment")
    return environment.get("name") if isinstance(environment, dict) else environment


def _permissions(workflow: dict, job: dict) -> dict:
    return job.get("permissions", workflow.get("permissions", {})) or {}


def _hosted(job: dict) -> bool:
    runs_on = job.get("runs-on")
    return isinstance(runs_on, str) and re.match(r"(ubuntu|windows|macos)-", runs_on) is not None


def _runs(job: dict) -> list[str]:
    return [step["run"] for step in job.get("steps", []) if "run" in step]


@github_option
def test_the_workflows_exist():
    assert sorted(p.name for p in WORKFLOWS.glob("*.yml")) == sorted(WORKFLOW_FILES)


@github_option
def test_actionlint_passes():
    actionlint = shutil.which("actionlint")
    if actionlint is None:
        pytest.skip("actionlint not installed (uv sync installs actionlint-py)")
    result = subprocess.run([actionlint, "-no-color"], capture_output=True, text=True, cwd=REPO_ROOT, check=False)
    assert result.returncode == 0, result.stdout + result.stderr


@github_option
def test_run_steps_are_one_line_calls_of_ci_scripts():
    """Logic lives in ci/scripts, so deleting a CI option loses nothing (and both options stay alike)."""
    for where, step in _steps():
        if "run" in step:
            run = step["run"].strip()
            assert "\n" not in run, f"{where}: one command per run step: {run!r}"
            assert SCRIPT.search(run), f"{where}: run steps call ci/scripts: {run!r}"
            assert "${{" not in run, f"{where}: pass values through env, never ${{{{ }}}} in a script: {run!r}"


@github_option
def test_referenced_scripts_exist():
    for where, step in _steps():
        for script in SCRIPT.findall(step.get("run", "")):
            assert (REPO_ROOT / "ci" / "scripts" / script).is_file(), f"{where}: ci/scripts/{script} does not exist"


@github_option
def test_actions_are_pinned_to_the_verified_commits():
    for where, step in _steps():
        if "uses" in step:
            action, _, ref = step["uses"].partition("@")
            assert action in ALLOWED_ACTIONS, f"{where}: {action} is not in ALLOWED_ACTIONS"
            assert ref == ALLOWED_ACTIONS[action][0], f"{where}: {step['uses']} (pin the commit of ALLOWED_ACTIONS)"
    for name in WORKFLOW_FILES:
        for number, line in enumerate((WORKFLOWS / name).read_text(encoding="utf-8").splitlines(), 1):
            match = USES_LINE.match(line)
            if match:
                action, _sha, version = match.groups()
                assert version == ALLOWED_ACTIONS[action][1], (
                    f"{name}:{number}: end with `# {ALLOWED_ACTIONS[action][1]}`"
                )


@github_option
def test_setup_uv_refuses_a_uv_without_a_bundled_checksum():
    for where, step in _steps():
        if step.get("uses", "").startswith("astral-sh/setup-uv@"):
            assert str((step.get("with") or {}).get("require-checksums")).lower() == "true", where


@github_option
def test_clis_come_from_install_tools_into_the_jobs_temporary_folder():
    for name, _workflow_doc, job_id, job in _jobs():
        runs = " ".join(_runs(job))
        needed = set().union(*(tools for script, tools in TOOLS_OF_SCRIPT.items() if f"ci/scripts/{script}" in runs))
        installs = [s for s in job.get("steps", []) if "ci/scripts/install-tools.sh" in s.get("run", "")]
        installed = {tool for s in installs for tool in s["run"].split("install-tools.sh", 1)[1].split()}
        assert needed <= installed, f"{name}:{job_id}: install {sorted(needed - installed)} with install-tools.sh"
        for step in installs:
            assert step.get("env", {}).get("TOOLS_DIR") == "${{ runner.temp }}/tools", f"{name}:{job_id}"


@github_option
def test_dev_and_release_identities_use_separate_runners():
    for name, _workflow_doc, job_id, job in _jobs():
        if _hosted(job):
            continue
        environment = _environment(job)
        assert environment, f"{name}:{job_id}: a self-hosted job runs only with an environment"
        expected = DEV_RUNNERS if environment in DEV_ENVIRONMENTS else RELEASE_RUNNERS
        assert job["runs-on"] == expected, f"{name}:{job_id} ({environment}) runs on {expected}"


@github_option
def test_azure_logins_stay_in_the_jobs_temporary_folder():
    """export-versions.sh points AZURE_CONFIG_DIR at RUNNER_TEMP: it must run before azure/login."""
    logins = 0
    for name, _workflow_doc, job_id, job in _jobs():
        exported = False
        for step in job.get("steps", []):
            exported = exported or "ci/scripts/export-versions.sh" in step.get("run", "")
            if str(step.get("uses", "")).startswith("azure/login@"):
                logins += 1
                assert exported, f"{name}:{job_id}: run ci/scripts/export-versions.sh before azure/login"
    assert logins, "the cloud jobs sign in with azure/login"


@github_option
def test_tool_versions_come_from_versions_env():
    for name, _workflow_doc, job_id, job in _jobs():
        exported = False
        for step in job.get("steps", []):
            exported = exported or "ci/scripts/export-versions.sh" in step.get("run", "")
            for key, value in (step.get("with") or {}).items():
                if key in VERSION_INPUTS:
                    match = re.fullmatch(r"v?\$\{\{ env\.([A-Z0-9_]+) \}\}", str(value))
                    assert match and match.group(1) in VERSIONS, (
                        f"{name}:{job_id}: {key}: {value} (use ci/versions.env)"
                    )
                    assert exported, f"{name}:{job_id}: run ci/scripts/export-versions.sh before {step.get('uses')}"


@github_option
def test_checkout_leaves_no_token_behind():
    for where, step in _steps():
        if step.get("uses", "").startswith("actions/checkout@"):
            assert (step.get("with") or {}).get("persist-credentials") is False, where


@github_option
def test_every_job_has_a_timeout():
    for name, _workflow_doc, job_id, job in _jobs():
        assert isinstance(job.get("timeout-minutes"), int), f"{name}:{job_id}"


@github_option
def test_workflows_grant_only_read_by_default():
    for name in WORKFLOW_FILES:
        permissions = _workflow(name).get("permissions")
        assert permissions == {"contents": "read"}, f"{name}: top-level permissions must be contents: read"
        assert not {"pull_request_target", "workflow_run"} & set(_triggers(_workflow(name))), name


@github_option
def test_cloud_identities_only_in_jobs_bound_to_an_environment():
    for name, workflow, job_id, job in _jobs():
        permissions = _permissions(workflow, job)
        logs_in = any(s.get("uses", "").startswith("azure/login@") for s in job.get("steps", []))
        if permissions.get("id-token") == "write" or logs_in:
            assert _environment(job), f"{name}:{job_id}: an identity token needs an environment (its approval)"
            assert permissions.get("id-token") == "write", f"{name}:{job_id}"
        writes = {k for k, v in permissions.items() if v == "write"} - {"id-token"}
        if writes == {"pages"}:
            # The Pages deployment of the documentation: its own environment, hosted, no Azure login.
            assert _environment(job) == PAGES_ENVIRONMENT and _hosted(job) and not logs_in, f"{name}:{job_id}"
        elif writes:
            # Only the pull request comment writes, on a hosted runner and without any cloud identity.
            assert writes == {"pull-requests"} and not _environment(job) and _hosted(job), f"{name}:{job_id}: {writes}"


@github_option
def test_environments_match_the_federated_subjects():
    bootstrap = (REPO_ROOT / "infra" / "layers" / "00-bootstrap" / "main.tf").read_text(encoding="utf-8")
    assert ':environment:${v.role == "terraform" ? "infra-${v.environment}" : v.environment}' in bootstrap
    for name, _workflow_doc, job_id, job in _jobs():
        environment = _environment(job)
        if environment is None or environment == PAGES_ENVIRONMENT:  # test_docs_publish_to_pages_...
            continue
        assert environment in BUNDLE_ENVIRONMENTS | TERRAFORM_ENVIRONMENTS, f"{name}:{job_id}: {environment}"
        for run in _runs(job):
            terraform = re.search(r"ci/scripts/tf-(?:plan|apply)\.sh (\S+)", run)
            if terraform:
                env = terraform.group(1)
                # Layer 15 (_global) runs as the prod Terraform SP (layer 00 global_state_environment).
                assert environment == ("infra-prod" if env == "_global" else f"infra-{env}"), f"{name}:{job_id}"
            deploy = re.search(r"ci/scripts/bundle-(?:deploy|bind)\.sh \S+ (\S+)", run)
            if deploy:
                assert environment == deploy.group(1), f"{name}:{job_id}"
            if "ci/scripts/test.sh integration" in run:
                assert environment == "test", f"{name}:{job_id}"


@github_option
def test_fork_pull_requests_reach_no_self_hosted_runner_and_no_identity():
    for name, workflow, job_id, job in _jobs():
        if "pull_request" not in _triggers(workflow):
            continue
        privileged = not _hosted(job) or _environment(job) or _permissions(workflow, job).get("id-token")
        if privileged:
            condition = str(job.get("if", ""))
            assert SAME_REPOSITORY in condition or any(c in condition for c in NOT_A_PULL_REQUEST), (
                f"{name}:{job_id}: guard with `{SAME_REPOSITORY}` or run on push only"
            )


@github_option
def test_deployments_wait_for_each_other_and_in_order():
    """One run per environment at a time; GitHub's `queue: max` does not guarantee order (an older
    commit could deploy last), so a newer pending run replaces an older one and CD diffs from the last
    successful run (changes.sh --since-last-success) to deploy what the replaced run would have."""
    cd = _workflow("cd-bundles.yml")["concurrency"]
    assert cd["cancel-in-progress"] is False and "queue" not in cd
    terraform = _workflow("terraform.yml")["concurrency"]
    assert terraform["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}" and "queue" not in terraform
    # A manual run from another branch must not replace a pending run of main (it deploys nothing
    # beyond shared dev): main's group is its ref; shared dev runs share one group across branches.
    assert cd["group"] == "cd-bundles-${{ inputs.environment == 'dev' && 'dev' || github.ref }}"
    assert terraform["group"] == "terraform-${{ github.event.pull_request.number || github.ref }}"


@github_option
def test_cd_deploys_the_changed_bundles_tests_them_then_promotes():
    jobs = _workflow("cd-bundles.yml")["jobs"]
    for job_id, output in (("deploy-dev", "dev"), ("deploy-test", "test"), ("deploy-prod", "prod")):
        assert jobs[job_id]["strategy"]["matrix"]["bundle"] == f"${{{{ fromJSON(needs.changes.outputs.{output}) }}}}"
    # Pushes diff from the last successful run (the selection reaches changes.sh through env).
    assert "--since-last-success" in yaml.safe_dump(jobs["changes"]["steps"])
    assert "needs.changes.outputs.integration == 'true'" in jobs["integration"]["if"]
    assert set(jobs["deploy-prod"]["needs"]) >= {"deploy-test", "integration"}
    # Each stage logs in again: one federated Azure login lasts about an hour (ci/README.md).
    steps = jobs["integration"]["steps"]
    stages = [
        re.search(r"test\.sh integration (\S+)", s["run"]).group(1)
        for s in steps
        if "test.sh integration" in s.get("run", "")
    ]
    assert stages == ["reset", "e2e-1", "e2e-2", "sql-examples"]
    for i, step in enumerate(steps):
        if "test.sh integration" in step.get("run", ""):
            assert steps[i - 1].get("uses", "").startswith("azure/login@"), step["run"]


@github_option
def test_binds_run_by_hand_from_main_in_the_environment_of_their_target():
    """A bind writes the deployment state of the target's deploy SP (docs/how-to/adopt-existing-job.md):
    started by hand, from main, after that environment's approval; never in dev (personal copies)."""
    workflow = _workflow("bundle-bind.yml")
    assert set(_triggers(workflow)) == {"workflow_dispatch"}
    assert _triggers(workflow)["workflow_dispatch"]["inputs"]["target"]["options"] == ["prod", "test"]
    jobs = workflow["jobs"]
    assert sorted(_environment(job) for job in jobs.values()) == ["prod", "test"]
    for job_id, job in jobs.items():
        env = _environment(job)
        # No branch in the condition: a skipped job ends green with nothing bound. bundle-bind.sh
        # fails outside main (test_bind_fails_loudly_outside_main) and the environment allows main only.
        assert " ".join(job["if"].split()) == f"inputs.target == '{env}'", job_id
        (bind,) = [run for run in _runs(job) if "ci/scripts/bundle-bind.sh" in run]
        assert bind == f'bash ci/scripts/bundle-bind.sh "$BUNDLE" {env} "$KEY" "$RESOURCE_ID"', job_id


@github_option
def test_terraform_applies_dev_then_test_then_prod_then_global():
    jobs = _workflow("terraform.yml")["jobs"]
    chain = ["dev", "plan-test", "test", "plan-prod", "prod", "plan-global", "global"]
    for before, after in itertools.pairwise(chain):
        assert before in jobs[after]["needs"], f"{after} must wait for {before}"
    for job_id, env in (("dev", "dev"), ("test", "test"), ("prod", "prod"), ("global", "_global")):
        assert f"ci/scripts/tf-apply.sh {env} " in " ".join(_runs(jobs[job_id])), job_id


@github_option
def test_terraform_applies_only_a_plan_with_changes():
    """Reviewers are not asked to approve an apply of nothing (tf-plan.sh sets `changes`)."""
    jobs = _workflow("terraform.yml")["jobs"]
    for plan, apply in (("plan-test", "test"), ("plan-prod", "prod"), ("plan-global", "global")):
        assert jobs[plan]["outputs"] == {"changes": "${{ steps.plan.outputs.changes }}"}, plan
        (step,) = [s for s in jobs[plan]["steps"] if s.get("id") == "plan"]
        assert step["run"].startswith("bash ci/scripts/tf-plan.sh "), plan
        assert f"needs.{plan}.outputs.changes == 'true'" in " ".join(jobs[apply]["if"].split()), apply


@github_option
def test_docs_build_strictly_on_every_pull_request_and_push_to_main():
    workflow = _workflow("docs.yml")
    triggers = _triggers(workflow)
    assert triggers["pull_request"] == {"branches": ["main"]}
    assert triggers["push"] == {"branches": ["main"]}
    build = workflow["jobs"]["build"]
    assert _hosted(build) and "permissions" not in build and _environment(build) is None
    (step,) = [s for s in build["steps"] if "run" in s and "ci/scripts/docs.sh" in s["run"]]
    assert step["run"] == "bash ci/scripts/docs.sh"
    assert step["env"] == {"SITE_DIR": "${{ runner.temp }}/site"}


@github_option
def test_docs_publish_to_pages_only_from_main_and_only_when_enabled():
    jobs = _workflow("docs.yml")["jobs"]
    uploads = [s for s in jobs["build"]["steps"] if s.get("uses", "").startswith("actions/upload-pages-artifact@")]
    assert [s["if"] for s in uploads] == [PUBLISH_DOCS]
    assert uploads[0]["with"] == {"path": "${{ runner.temp }}/site"}
    publish = jobs["publish"]
    assert publish["needs"] == "build"
    assert publish["if"] == PUBLISH_DOCS
    assert publish["permissions"] == {"pages": "write", "id-token": "write"}
    assert _environment(publish) == PAGES_ENVIRONMENT and _hosted(publish)
    assert [s["uses"].split("@")[0] for s in publish["steps"]] == ["actions/deploy-pages"]
    # One Pages deployment at a time, never cancelled half-way (GitHub's Pages starter workflow).
    assert publish["concurrency"] == {"group": "docs-pages", "cancel-in-progress": False}
    for name, _workflow_doc, job_id, job in _jobs():
        if _environment(job) == PAGES_ENVIRONMENT:
            assert (name, job_id) == ("docs.yml", "publish"), "only the Pages deployment uses github-pages"


@github_option
def test_dependabot_updates_the_actions_and_the_lock_file():
    config = yaml.safe_load((GITHUB / "dependabot.yml").read_text(encoding="utf-8"))
    ecosystems = {(u["package-ecosystem"], u["directory"]) for u in config["updates"]}
    assert {("github-actions", "/"), ("uv", "/")} <= ecosystems
    # No action is held back: the CLI versions live in ci/versions.env, not in action tags.
    assert all("ignore" not in u for u in config["updates"] if u["package-ecosystem"] == "github-actions")


@github_option
def test_codeowners_guard_ci_and_infrastructure():
    owners = {}
    for line in (GITHUB / "CODEOWNERS").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            path, *names = line.split()
            owners[path] = names
    for path in ("/.github/", "/.azuredevops/", "/ci/", "/infra/"):
        assert owners.get(path), f"CODEOWNERS: {path} needs an owner (changes there reach cloud identities)"


# --- Azure Pipelines -------------------------------------------------------------------------------

AZURE = REPO_ROOT / ".azuredevops"
AZURE_PIPELINES = ("ci.yml", "cd-bundles.yml", "terraform.yml", "bundle-bind.yml")
AZURE_TEMPLATES = (
    "job-bundle-deploy.yml",
    "job-changes.yml",
    "job-integration.yml",
    "job-tf-apply.yml",
    "job-tf-plan.yml",
    "steps-tools.yml",
    "variables.yml",
)
azure_option = pytest.mark.skipif(not AZURE.is_dir(), reason="Azure DevOps option removed (ci/README.md)")
# Built-in tasks only (no marketplace extension to install and trust), at the majors current on
# 2026-12-07. Everything else runs through ci/scripts (install-tools.sh installs the CLIs).
ALLOWED_TASKS = {"AzureCLI@2", "JavaToolInstaller@0"}
# Layer 00's two identities per environment: sc-<prefix>-tf-<env> (Terraform SP) and
# sc-<prefix>-deploy-<env> (deploy SP); infra/README.md "CI identities".
# The environment part is a literal (test) or a template parameter (${{ parameters.environment }}).
SERVICE_CONNECTION = re.compile(
    r"sc-\$\{\{ variables\.SERVICE_CONNECTION_PREFIX \}\}-(tf|deploy)-([a-z]+|\$\{\{ parameters\.\w+ \}\})"
)
HOSTED_POOL = {"vmImage": "ubuntu-latest"}
DEV_POOL = {"name": "${{ variables.DEV_POOL }}"}
RELEASE_POOL = {"name": "${{ variables.RELEASE_POOL }}"}


def _pool_by(parameter: str) -> dict:
    """The dev identities' jobs on the dev pool, every other environment's on the release pool."""
    return {f"${{{{ if eq(parameters.{parameter}, 'dev') }}}}": DEV_POOL, "${{ else }}": RELEASE_POOL}


# Self-hosted pools per trust level (ci/README.md "Runners"): pull request plans and runs from any
# branch use the dev identities, so their agents never run a test or prod job.
CLOUD_POOLS = {
    "templates/job-tf-plan.yml": _pool_by("identity"),
    "templates/job-tf-apply.yml": _pool_by("identity"),
    "templates/job-bundle-deploy.yml": _pool_by("environment"),
    "templates/job-integration.yml": RELEASE_POOL,
    "pipelines/bundle-bind.yml": RELEASE_POOL,  # test and prod only
}
NOT_A_FORK = "ne(variables['System.PullRequest.IsFork'], 'True')"
NOT_A_PULL_REQUEST_ADO = "ne(variables['Build.Reason'], 'PullRequest')"
ON_MAIN = "eq(variables['Build.SourceBranch'], 'refs/heads/main')"
CLOUD_TEMPLATES = ("job-tf-plan.yml", "job-tf-apply.yml", "job-bundle-deploy.yml", "job-integration.yml")


def _azure(relative: str) -> dict:
    return yaml.safe_load((AZURE / relative).read_text(encoding="utf-8"))


def _azure_files() -> list[str]:
    return sorted(p.relative_to(AZURE).as_posix() for p in AZURE.rglob("*.yml"))


def _mappings(node, key: str):
    """Every mapping holding `key`, at any depth (inside `${{ if }}` and `${{ each }}` too)."""
    if isinstance(node, dict):
        if key in node:
            yield node
        for value in node.values():
            yield from _mappings(value, key)
    elif isinstance(node, list):
        for item in node:
            yield from _mappings(item, key)


def _jobs_of(document: dict):
    """(job mapping, is a deployment job) for every job of a file."""
    for job in _mappings(document, "job"):
        yield job, False
    for job in _mappings(document, "deployment"):
        yield job, True


def _items(sequence: list):
    """The entries of a list, `${{ if }}` / `${{ else }}` branches flattened."""
    for item in sequence or []:
        if isinstance(item, dict) and len(item) == 1 and str(next(iter(item))).startswith("${{"):
            yield from _items(next(iter(item.values())))
        else:
            yield item


def _stages(pipeline: str) -> dict[str, dict]:
    return {stage["stage"]: stage for stage in _items(_azure(f"pipelines/{pipeline}")["stages"])}


def _uses(stage: dict, template: str) -> list[dict]:
    """The parameters of every use of `template` in a stage's jobs (branches flattened)."""
    found = []
    for job in _items(stage.get("jobs")):
        if str(job.get("template", "")).endswith(f"/{template}"):
            parameters: dict = {}
            for key, value in (job.get("parameters") or {}).items():
                parameters.update(value if str(key).startswith("${{") else {key: value})
            found.append(parameters)
    return found


def _azure_scripts(document: dict) -> list[str]:
    scripts = [step[key] for key in ("bash", "script") for step in _mappings(document, key)]
    scripts += [
        s["inputs"]["inlineScript"] for s in _mappings(document, "task") if "inlineScript" in s.get("inputs", {})
    ]
    return scripts


@azure_option
def test_the_azure_pipelines_exist():
    assert _azure_files() == sorted(
        [*(f"pipelines/{p}" for p in AZURE_PIPELINES), *(f"templates/{t}" for t in AZURE_TEMPLATES)]
    )


@azure_option
def test_azure_pipelines_match_the_schema_and_their_templates_resolve(script_module):
    """lint.sh runs the same check in CI and fails there when the schema cannot be downloaded."""
    ado = script_module("ci/scripts/check_ado_pipelines.py")
    files = ado.pipeline_files(AZURE)
    assert [f for path in files for f in ado.template_findings(path)] == []
    try:
        schema = ado.load_schema()
    except ado.SchemaUnavailable as error:
        if os.environ.get("REQUIRE_ADO_SCHEMA") == "1":
            pytest.fail(str(error))
        pytest.skip(str(error))
    validator = ado.validator(schema)
    assert [f for path in files for f in ado.schema_findings(path, validator)] == []


@azure_option
@pytest.mark.parametrize("relative", _azure_files() if AZURE.is_dir() else [])
def test_azure_script_steps_are_one_line_calls_of_ci_scripts(relative):
    for raw in _azure_scripts(_azure(relative)):
        script = raw.strip()
        assert "\n" not in script, f"{relative}: one command per step: {script!r}"
        assert SCRIPT.search(script), f"{relative}: steps call ci/scripts: {script!r}"
        # $(...) and ${{ }} are expanded into the script text before bash reads it: values go through env.
        assert "${{" not in script and "$(" not in script, f"{relative}: pass values through env: {script!r}"
        for name in SCRIPT.findall(script):
            assert (REPO_ROOT / "ci" / "scripts" / name).is_file(), f"{relative}: ci/scripts/{name} does not exist"


@azure_option
def test_azure_tasks_are_built_in_and_allowlisted():
    for relative in _azure_files():
        for step in _mappings(_azure(relative), "task"):
            assert step["task"] in ALLOWED_TASKS, f"{relative}: {step['task']} is not in ALLOWED_TASKS"


@azure_option
def test_azure_checkout_leaves_no_token_behind():
    checkouts = [(r, s) for r in _azure_files() for s in _mappings(_azure(r), "checkout")]
    assert checkouts, "steps-tools.yml checks the repository out"
    for relative, step in checkouts:
        assert step.get("persistCredentials") is False, relative


@azure_option
def test_azure_every_job_has_a_timeout():
    for relative in _azure_files():
        for job, _deployment in _jobs_of(_azure(relative)):
            assert isinstance(job.get("timeoutInMinutes"), int), f"{relative}: {job.get('job') or job['deployment']}"


@azure_option
def test_azure_identities_follow_the_service_connection_names_and_environments():
    """A deploy SP only in a deployment job of its environment; a Terraform SP in a deployment job of
    infra-<env> (apply) or in a plan job, which has no approval to wait for. Cloud jobs run on the
    self-hosted pool of their trust level in a cleaned workspace, offline jobs on the hosted one."""
    for relative in _azure_files():
        for job, deployment in _jobs_of(_azure(relative)):
            name = job.get("job") or job["deployment"]
            connections = [
                s["inputs"]["azureSubscription"] for s in _mappings(job, "task") if s["task"] == "AzureCLI@2"
            ]
            assert job["pool"] == (CLOUD_POOLS.get(relative) if connections else HOSTED_POOL), f"{relative}: {name}"
            if connections:
                # Nothing a previous job left in the workspace (a planted git hook, a file) carries over.
                assert job.get("workspace") == {"clean": "all"}, f"{relative}: {name}"
            for connection in connections:
                match = SERVICE_CONNECTION.fullmatch(connection)
                assert match, f"{relative}: {name}: {connection} (sc-<prefix>-tf|deploy-<env>)"
                role, env = match.groups()
                if role == "deploy":
                    assert deployment and job["environment"] == env, f"{relative}: {name}"
                elif deployment:
                    assert job["environment"] == f"infra-{env}", f"{relative}: {name}"


@azure_option
def test_azure_terraform_runs_as_the_identity_of_its_environment():
    for stage in _stages("terraform.yml").values():
        for template in ("job-tf-plan.yml", "job-tf-apply.yml"):
            for use in _uses(stage, template):
                # Layer 15 (_global) runs as the prod Terraform SP (layer 00 global_state_environment).
                assert use["identity"] == ("prod" if use["env"] == "_global" else use["env"]), stage["stage"]


@azure_option
def test_azure_pull_requests_from_forks_reach_no_cloud_job():
    for pipeline in AZURE_PIPELINES:
        document = _azure(f"pipelines/{pipeline}")
        stages = _stages(pipeline).values() if "stages" in document else [{"stage": "-", "jobs": document["jobs"]}]
        for stage in stages:
            if not any(_uses(stage, template) for template in CLOUD_TEMPLATES):
                continue
            condition = " ".join(str(stage.get("condition", "")).split())
            assert document.get("pr") == "none" or NOT_A_FORK in condition or NOT_A_PULL_REQUEST_ADO in condition, (
                f"{pipeline}: {stage['stage']}: guard with {NOT_A_FORK} or run outside pull requests"
            )


@azure_option
def test_azure_hands_the_access_token_only_to_the_steps_that_need_it():
    """System.AccessToken reaches a script only when mapped: last_success.py lists the pipeline's runs,
    Terraform requests OIDC tokens with it. Pull request runs never get it for change detection."""
    mapped = {
        relative
        for relative in _azure_files()
        for env in _mappings(_azure(relative), "SYSTEM_ACCESSTOKEN")
        if env["SYSTEM_ACCESSTOKEN"] == "$(System.AccessToken)"
    }
    assert mapped == {"templates/job-changes.yml", "templates/job-tf-plan.yml", "templates/job-tf-apply.yml"}
    (step,) = _mappings(_azure("templates/job-changes.yml"), "SELECTION")
    assert step == {
        "SELECTION": "${{ parameters.selection }}",
        "${{ if eq(parameters.selection, '--since-last-success') }}": {"SYSTEM_ACCESSTOKEN": "$(System.AccessToken)"},
    }


@azure_option
def test_azure_terraform_applies_dev_then_test_then_prod_then_global():
    stages = _stages("terraform.yml")
    chain = ["dev", "plan_test", "test", "plan_prod", "prod", "plan_global", "global"]
    for before, after in itertools.pairwise(chain):
        assert before in stages[after]["dependsOn"], f"{after} must wait for {before}"
    for stage, env in (("dev", "dev"), ("test", "test"), ("prod", "prod"), ("global", "_global")):
        assert [use["env"] for use in _uses(stages[stage], "job-tf-apply.yml")] == [env], stage
        assert ON_MAIN in " ".join(str(stages[stage]["condition"]).split()) or stage != "dev"
    assert [use["env"] for use in _uses(stages["plan_pr"], "job-tf-plan.yml")] == ["dev"]


@azure_option
def test_azure_cd_deploys_the_changed_bundles_tests_them_then_promotes():
    stages = _stages("cd-bundles.yml")
    for stage in ("dev", "test", "prod"):
        assert [use["environment"] for use in _uses(stages[stage], "job-bundle-deploy.yml")] == [stage]
    assert set(stages["prod"]["dependsOn"]) >= {"test", "integration"}
    prod = " ".join(stages["prod"]["condition"].split())
    # A needed suite whose test environment check timed out is skipped, not failed: prod must not
    # take that for "not needed".
    passed_or_not_needed = (
        "or(eq(dependencies.integration.result, 'Succeeded'),"
        " ne(dependencies.changes.outputs['changes.changes.integration'], 'true'))"
    )
    assert passed_or_not_needed in prod and "'Skipped'" not in prod and ON_MAIN in prod
    # Each stage of the suite is its own AzureCLI@2 task, so each starts with a fresh login.
    integration = _azure("templates/job-integration.yml")
    stages_parameter = next(p for p in integration["parameters"] if p["name"] == "stages")
    assert stages_parameter["default"] == ["reset", "e2e-1", "e2e-2", "sql-examples"]


LAYER_ENVS = "dependencies.changes.outputs['changes.changes.layer_envs']"


def _condition(stage: dict) -> str:
    return " ".join(str(stage.get("condition", "")).split())


def _plan_changes(stage: str) -> str:
    """tf-plan.sh's `changes` output of a plan stage (job `plan`, step `plan`)."""
    return f"dependencies.{stage}.outputs['plan.plan.changes']"


@azure_option
def test_azure_terraform_applies_only_a_plan_with_changes():
    """Reviewers are not asked to approve an apply of nothing (tf-plan.sh sets `changes`)."""
    (step,) = [s for s in _mappings(_azure("templates/job-tf-plan.yml"), "task") if s["task"] == "AzureCLI@2"]
    assert step["name"] == "plan" and "ci/scripts/tf-plan.sh" in step["inputs"]["inlineScript"]
    stages = _stages("terraform.yml")
    for apply in ("test", "prod", "global"):
        assert f"eq({_plan_changes(f'plan_{apply}')}, 'true')" in _condition(stages[apply]), apply


@azure_option
def test_azure_terraform_stops_when_an_earlier_environment_did_not_apply():
    """An approval that times out skips its stage (it does not fail it): the next environment must
    not be planned and applied as if the earlier one had been. An environment whose plan had no
    changes has nothing to apply and counts as done."""
    stages = _stages("terraform.yml")
    done = {
        "dev": "eq(dependencies.dev.result, 'Succeeded')",
        **{
            env: f"eq(dependencies.{env}.result, 'Succeeded'), eq({_plan_changes(f'plan_{env}')}, 'false')"
            for env in ("test", "prod")
        },
    }
    for plan, earlier in (
        ("plan_test", ["dev"]),
        ("plan_prod", ["dev", "test"]),
        ("plan_global", ["dev", "test", "prod"]),
    ):
        for env in earlier:
            guard = f"or(not(contains({LAYER_ENVS}, '\"{env}\"')), {done[env]})"
            assert guard in _condition(stages[plan]), f"{plan}: {guard}"


@azure_option
@pytest.mark.parametrize(
    ("pipeline", "expected"),
    [
        (
            "terraform.yml",
            {
                "dev": f"contains({LAYER_ENVS}, '\"dev\"'), ne(dependencies.dev.result, 'Succeeded')",
                **{
                    name: (
                        f"contains({LAYER_ENVS}, '\"{env}\"'), ne(dependencies.{name}.result, 'Succeeded'),"
                        f" ne({_plan_changes(f'plan_{name}')}, 'false')"
                    )
                    for name, env in (("test", "test"), ("prod", "prod"), ("global", "_global"))
                },
            },
        ),
        (
            "cd-bundles.yml",
            {
                "test": "ne(dependencies.changes.outputs['changes.changes.test'], '[]'),"
                " ne(dependencies.test.result, 'Succeeded')",
                "integration": "eq(dependencies.changes.outputs['changes.changes.integration'], 'true'),"
                " ne(dependencies.integration.result, 'Succeeded')",
                "prod": "ne(dependencies.changes.outputs['changes.changes.prod'], '[]'),"
                " ne(dependencies.prod.result, 'Succeeded')",
            },
        ),
    ],
)
def test_azure_a_run_that_skipped_a_needed_stage_fails(pipeline, expected):
    """A skipped stage (approval timed out) leaves the run Succeeded, and last_success.py would then
    move past changes that were never applied: the `incomplete` stage fails such a run instead. A
    Terraform environment whose plan had no changes has nothing to apply."""
    stage = _stages(pipeline)["incomplete"]
    assert set(expected) | {"changes"} <= set(stage["dependsOn"])
    condition = _condition(stage)
    assert condition.startswith("and(not(failed()), not(canceled()),") and ON_MAIN in condition
    for name, not_done in expected.items():
        assert f"and({not_done})" in condition, name
    (job,) = _items(stage["jobs"])
    assert job["pool"] == HOSTED_POOL
    assert any("ci/scripts/report-incomplete.sh" in s.get("bash", "") for s in _mappings(job, "bash"))


@azure_option
def test_azure_deployments_run_one_at_a_time():
    """batch: a run of main waits for the running one, then covers every change merged meanwhile
    (changes.sh --since-last-success), like GitHub's concurrency groups."""
    for pipeline in ("cd-bundles.yml", "terraform.yml"):
        assert _azure(f"pipelines/{pipeline}")["trigger"]["batch"] is True, pipeline


@azure_option
def test_azure_binds_run_by_hand_from_main_in_the_environment_of_their_target():
    pipeline = _azure("pipelines/bundle-bind.yml")
    assert pipeline["trigger"] == "none" and pipeline["pr"] == "none"
    target = next(p for p in pipeline["parameters"] if p["name"] == "target")
    assert target["values"] == ["prod", "test"]
    ((job, deployment),) = list(_jobs_of(pipeline))
    assert deployment and job["environment"] == "${{ parameters.target }}"
    assert "condition" not in job, "a skipped job ends green; bundle-bind.sh fails outside main instead"
    (step,) = [s for s in _mappings(job, "task") if s["task"] == "AzureCLI@2"]
    assert step["inputs"]["inlineScript"] == 'bash ci/scripts/bundle-bind.sh "$BUNDLE" "$TARGET" "$KEY" "$RESOURCE_ID"'
    assert step["env"]["TARGET"] == "${{ parameters.target }}"


@azure_option
def test_azure_builds_the_docs_strictly_on_a_hosted_agent():
    """Publishing is not automated on Azure DevOps (ci/README.md "Documentation site")."""
    jobs = {job["job"]: job for job in _items(_azure("pipelines/ci.yml")["jobs"]) if "job" in job}
    docs = jobs["docs"]
    assert docs["pool"] == HOSTED_POOL
    assert [s["bash"] for s in docs["steps"] if "bash" in s] == ["bash ci/scripts/docs.sh"]
    (tools,) = [s for s in docs["steps"] if str(s.get("template", "")).endswith("/steps-tools.yml")]
    assert tools.get("parameters", {}).get("tools", ["uv"]) == ["uv"]


@azure_option
def test_azure_settings_to_fill_in():
    variables = _azure("templates/variables.yml")["variables"]
    assert variables == {
        "DEV_POOL": "<<FILL_ME>>",
        "RELEASE_POOL": "<<FILL_ME>>",
        "SERVICE_CONNECTION_PREFIX": "<<FILL_ME>>",
    }


# --- developer tooling -----------------------------------------------------------------------------

DEVELOPER_RECIPES = {
    "setup",
    "lint",
    "test",
    "validate",
    "deploy",
    "new-product",
    "tf-plan",
    "integration",
    "docs",
    "docs-serve",
}
PRE_COMMIT_HOOKS = {
    "ruff",
    "ruff-format",
    "sqlfluff",
    "sqlfluff-dbt",
    "yamllint",
    "actionlint",
    "shellcheck",
    "azure-pipelines",
    "terraform-fmt",
    "tflint",
    "checkov",
    "gitleaks",
}


def _tool(name: str) -> str:
    path = shutil.which(name)
    if path is None:
        pytest.skip(f"{name} not installed (uv sync installs it)")
    return path


def _just(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([_tool("just"), *args], capture_output=True, text=True, cwd=REPO_ROOT, check=False)


def test_justfile_offers_the_developer_recipes():
    result = _just("--summary")
    assert result.returncode == 0, result.stderr
    assert set(result.stdout.split()) >= DEVELOPER_RECIPES


def test_just_validates_one_bundle_offline_like_ci():
    result = _just("--dry-run", "validate", "bundles/sales/orders", "test")
    assert result.returncode == 0, result.stderr
    assert "test_bundles.py::test_bundle_validates_and_conforms[bundles/sales/orders-test]" in result.stderr


def test_just_deploys_only_to_dev_with_the_profile_you_name():
    """CD deploys test and prod; a developer deploys their own dev target, as the profile they chose."""
    result = _just("--dry-run", "deploy", "bundles/sales/orders", "my-profile")
    assert result.returncode == 0, result.stderr
    assert "ci/scripts/bundle-deploy.sh bundles/sales/orders dev" in result.stderr
    assert _just("--dry-run", "deploy", "bundles/sales/orders").returncode != 0, "the profile is required"


def test_pre_commit_runs_the_linters_of_ci_at_the_pinned_versions():
    result = subprocess.run(
        [_tool("pre-commit"), "validate-config", ".pre-commit-config.yaml"],
        capture_output=True,
        text=True,
        cwd=REPO_ROOT,
        check=False,
    )
    assert result.returncode == 0, result.stdout + result.stderr
    config = yaml.safe_load((REPO_ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8"))
    hooks = {hook["id"]: (repo, hook) for repo in config["repos"] for hook in repo["hooks"]}
    assert set(hooks) == PRE_COMMIT_HOOKS
    assert hooks["gitleaks"][0]["rev"] == f"v{VERSIONS['GITLEAKS_VERSION']}"
    assert f"checkov=={VERSIONS['CHECKOV_VERSION']}" in hooks["checkov"][1]["entry"]
    for hook_id in PRE_COMMIT_HOOKS - {"gitleaks", "terraform-fmt", "tflint", "checkov"}:
        assert "uv run --frozen " in hooks[hook_id][1]["entry"], f"{hook_id}: the version locked in uv.lock"


def test_devcontainer_installs_the_pinned_versions():
    config = json.loads((REPO_ROOT / ".devcontainer" / "devcontainer.json").read_text(encoding="utf-8"))
    assert config["image"].endswith(f":1-{VERSIONS['PYTHON_VERSION']}-bookworm")
    assert config["features"]["ghcr.io/devcontainers/features/java:1"]["version"] == VERSIONS["JAVA_VERSION"]
    assert "ghcr.io/devcontainers/features/azure-cli:1" in config["features"]
    assert config["postCreateCommand"] == "bash .devcontainer/post-create.sh"
    script = (REPO_ROOT / ".devcontainer" / "post-create.sh").read_text(encoding="utf-8")
    assert "ci/scripts/install-tools.sh uv databricks terraform tflint" in script
