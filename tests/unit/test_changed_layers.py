"""ci/scripts/changed_layers.py: which Terraform (layer, environment) pairs a change needs planned."""

from __future__ import annotations

import json

import pytest

ENVS = ("dev", "test", "prod")


@pytest.fixture
def cl(script_module):
    return script_module("ci/scripts/changed_layers.py")


def pairs(cl, files, envs=ENVS):
    return cl.changed(files, envs)


def test_a_layer_change_plans_that_layer_in_every_environment(cl):
    assert pairs(cl, ["infra/layers/30-databricks-workspace/grants.tf"]) == [
        ("30-databricks-workspace", "dev"),
        ("30-databricks-workspace", "test"),
        ("30-databricks-workspace", "prod"),
    ]


def test_an_environment_file_plans_its_pair_and_the_layers_that_read_it(cl):
    assert pairs(cl, ["infra/envs/test/20-databricks-account.tfvars"]) == [
        ("20-databricks-account", "test"),
        ("30-databricks-workspace", "test"),
    ]
    assert pairs(cl, ["infra/envs/test/30-databricks-workspace.tfvars"]) == [("30-databricks-workspace", "test")]


def test_a_foundation_change_replans_the_layers_reading_its_outputs(cl):
    # Layers 20 and 30 read layer 10's outputs (and 30 reads 20's) through terraform_remote_state:
    # a changed Key Vault, container or subnet reaches them only when they are planned again.
    assert pairs(cl, ["infra/envs/dev/10-azure-foundation.tfvars"]) == [
        ("10-azure-foundation", "dev"),
        ("20-databricks-account", "dev"),
        ("30-databricks-workspace", "dev"),
    ]
    assert pairs(cl, ["infra/layers/20-databricks-account/main.tf"], envs=("dev", "prod")) == [
        ("20-databricks-account", "dev"),
        ("30-databricks-workspace", "dev"),
        ("20-databricks-account", "prod"),
        ("30-databricks-workspace", "prod"),
    ]


def test_common_settings_plan_every_layer_of_the_environment(cl):
    expected = [("10-azure-foundation", "prod"), ("20-databricks-account", "prod"), ("30-databricks-workspace", "prod")]
    assert pairs(cl, ["infra/envs/prod/common.tfvars"]) == expected
    assert pairs(cl, ["infra/envs/prod/backend.hcl"]) == expected


def test_a_module_change_plans_everything_in_apply_order(cl):
    result = pairs(cl, ["infra/modules/naming/main.tf"])
    # Environment by environment (dev first, the global layer last: it runs as the prod Terraform SP),
    # layers in the order infra/README.md applies them.
    assert result == [
        ("10-azure-foundation", "dev"),
        ("20-databricks-account", "dev"),
        ("30-databricks-workspace", "dev"),
        ("10-azure-foundation", "test"),
        ("20-databricks-account", "test"),
        ("30-databricks-workspace", "test"),
        ("10-azure-foundation", "prod"),
        ("20-databricks-account", "prod"),
        ("30-databricks-workspace", "prod"),
        ("15-account-global", "_global"),
    ]


def test_the_global_layer_has_its_own_state(cl):
    assert pairs(cl, ["infra/layers/15-account-global/main.tf"]) == [("15-account-global", "_global")]
    assert pairs(cl, ["infra/envs/_global/15-account-global.tfvars"]) == [("15-account-global", "_global")]
    assert pairs(cl, ["infra/envs/_global/backend.hcl"]) == [("15-account-global", "_global")]


def test_bootstrap_and_linter_settings_plan_nothing(cl):
    # Layer 00 is applied by a platform admin (infra/README.md); linters are checked, not planned.
    assert pairs(cl, ["infra/layers/00-bootstrap/main.tf", "infra/envs/_global/bootstrap.tfvars.example"]) == []
    assert pairs(cl, [".tflint.hcl", ".checkov.yaml", "infra/README.md", "src/jobs/x.py"]) == []


def test_duplicates_collapse_and_unknown_environments_are_ignored(cl):
    files = ["infra/envs/dev/30-databricks-workspace.tfvars", "infra/layers/30-databricks-workspace/main.tf"]
    assert pairs(cl, files, envs=("dev",)) == [("30-databricks-workspace", "dev")]
    assert pairs(cl, ["infra/envs/uat/10-azure-foundation.tfvars"], envs=("dev",)) == []


def test_environments_follow_the_known_order_then_the_name(cl):
    assert cl.ordered_envs(["prod", "uat", "dev", "test", "_global"]) == ["dev", "test", "prod", "uat"]


def test_environments_come_from_the_envs_folder(cl, tmp_path):
    for name in ("prod", "dev", "_global", "test"):
        (tmp_path / name).mkdir()
    (tmp_path / "README.md").write_text("x", encoding="utf-8")
    assert cl.environments(tmp_path) == ["dev", "test", "prod"]


def test_an_environment_ci_does_not_know_fails(cl, tmp_path):
    # Only dev, test and prod have plan and apply jobs: a change under infra/envs/uat/ would be
    # listed as changed and then planned by no job, so the run would pass without planning it.
    for name in ("dev", "test", "uat", "prod"):
        (tmp_path / name).mkdir()
    with pytest.raises(SystemExit) as raised:
        cl.environments(tmp_path)
    message = str(raised.value)
    assert "uat" in message and "_KNOWN_ORDER" in message and "add-environment" in message


def test_main_filters_one_environment_and_prints_a_matrix(cl, tmp_path, capsys):
    files = tmp_path / "files.txt"
    files.write_text("infra/layers/20-databricks-account/main.tf\n", encoding="utf-8", newline="\n")
    assert cl.main(["--files", str(files), "--env", "dev", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == [
        {"layer": "20-databricks-account", "env": "dev"},
        {"layer": "30-databricks-workspace", "env": "dev"},
    ]


def test_a_renamed_file_counts_for_its_old_and_new_place(cl, git_history, monkeypatch):
    # git diff reports a rename under its new path only: a layer that lost a file must be planned too.
    before = git_history.commit({"infra/layers/20-databricks-account/extra.tf": "# moved\n"})
    after = git_history.commit(
        {
            "infra/layers/20-databricks-account/extra.tf": None,
            "infra/layers/30-databricks-workspace/extra.tf": "# moved\n",
        }
    )
    for name, value in git_history.env.items():
        monkeypatch.setenv(name, value)
    assert sorted(cl.git_changed_files(before, after)) == [
        "infra/layers/20-databricks-account/extra.tf",
        "infra/layers/30-databricks-workspace/extra.tf",
    ]


def test_main_all_lists_every_pair_and_lines_format(cl, capsys):
    assert cl.main(["--all", "--env", "_global", "--format", "lines"]) == 0
    assert capsys.readouterr().out.splitlines() == ["15-account-global _global"]


@pytest.mark.parametrize(
    ("path", "checked"),
    [
        ("infra/layers/00-bootstrap/main.tf", True),  # never planned by CI, still validated and linted
        ("infra/modules/workspace/uc-domain/main.tf", True),
        ("infra/README.md", True),  # cheap to over-check; nothing under infra/ is skipped
        (".tflint.hcl", True),
        (".checkov.yaml", True),
        ("ci/scripts/tf-check.sh", True),
        ("ci/scripts/lib.sh", True),
        ("ci/versions.env", True),  # the Terraform, tflint and checkov versions
        ("ci/scripts/install-tools.sh", True),  # installs terraform and tflint for the checks
        ("ci/tool-checksums.txt", True),
        ("src/jobs/x.py", False),
        ("infrastructure/notes.md", False),
    ],
)
def test_the_offline_checks_run_for_terraform_files_and_their_settings(cl, path, checked):
    assert cl.needs_checks([path]) is checked


def test_main_checks_prints_true_or_false(cl, tmp_path, capsys):
    files = tmp_path / "files.txt"
    files.write_text("docs/index.md\n", encoding="utf-8", newline="\n")
    assert cl.main(["--files", str(files), "--checks"]) == 0
    assert capsys.readouterr().out.strip() == "false"
    assert cl.main(["--all", "--checks"]) == 0
    assert capsys.readouterr().out.strip() == "true"
