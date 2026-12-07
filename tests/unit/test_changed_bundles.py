"""ci/scripts/changed_bundles.py: which bundles a change touches, from the registry ci/bundle-paths.yml."""

from __future__ import annotations

import json
import textwrap

import pytest

REGISTRY = textwrap.dedent(
    """\
    global_paths:
      - ci/versions.env
    bundles:
      bundles/_shared/resource-library:
        paths: [bundles/_shared/**]
        deploy: []
      bundles/reference:
        paths: [bundles/reference/**, bundles/_shared/**, src/**]
        deploy: [test]
        integration: true
      bundles/sales/orders:
        paths: [bundles/sales/orders/**, bundles/_shared/**]
        deploy: [test, prod]
      migration/reconciliation:
        paths: [migration/reconciliation/**, bundles/_shared/**, src/dataplatform/**]
        deploy: [test, prod]
    """
)


@pytest.fixture
def cb(script_module):
    return script_module("ci/scripts/changed_bundles.py")


@pytest.fixture
def registry(cb, tmp_path):
    path = tmp_path / "bundle-paths.yml"
    path.write_text(REGISTRY, encoding="utf-8", newline="\n")
    return cb.load_registry(path)


@pytest.mark.parametrize(
    ("pattern", "path", "matches"),
    [
        ("src/**", "src/jobs/seed_reference_data.py", True),
        ("src/**", "src", False),  # a pattern ending in /** needs something below the folder
        ("src/dataplatform/**", "src/dataplatformx/a.py", False),
        ("bundles/*/README.md", "bundles/reference/README.md", True),
        ("bundles/*/README.md", "bundles/sales/orders/README.md", False),  # * stays in one segment
        ("**/databricks.yml", "databricks.yml", True),
        ("**/databricks.yml", "bundles/sales/orders/databricks.yml", True),
        ("ci/versions.env", "ci/versions.env", True),
        ("ci/versions.env", "ci/versions.env.bak", False),
        ("docs/*.md", "docs/a b.md", True),
    ],
)
def test_globs(cb, pattern, path, matches):
    assert cb.glob_match(pattern, path) is matches


def test_a_change_inside_a_bundle_selects_only_that_bundle(cb, registry):
    assert cb.changed(["bundles/sales/orders/resources/orders.job.yml"], registry) == ["bundles/sales/orders"]


def test_shared_files_select_every_bundle_that_includes_them(cb, registry):
    assert cb.changed(["bundles/_shared/targets.yml"], registry) == [
        "bundles/_shared/resource-library",
        "bundles/reference",
        "bundles/sales/orders",
        "migration/reconciliation",
    ]


def test_the_library_selects_the_bundles_that_build_it(cb, registry):
    assert cb.changed(["src/dataplatform/src/dataplatform/reconcile/compare.py"], registry) == [
        "bundles/reference",
        "migration/reconciliation",
    ]


def test_global_paths_select_every_bundle(cb, registry):
    assert cb.changed(["ci/versions.env"], registry) == sorted(registry)


def test_a_target_keeps_the_bundles_ci_deploys_there(cb, registry):
    files = ["bundles/_shared/variables.yml"]
    assert cb.changed(files, registry, target="prod") == ["bundles/sales/orders", "migration/reconciliation"]
    assert cb.changed(files, registry, target="test") == [
        "bundles/reference",
        "bundles/sales/orders",
        "migration/reconciliation",
    ]


def test_dev_keeps_every_bundle_ci_deploys_somewhere(cb, registry):
    """The manual shared-dev deployment: what CD deploys to test or prod, never the resource library."""
    assert cb.changed(["bundles/_shared/variables.yml"], registry, target="dev") == [
        "bundles/reference",
        "bundles/sales/orders",
        "migration/reconciliation",
    ]


def test_integration_keeps_the_bundles_the_suite_tests(cb, registry):
    assert cb.changed(["src/dataplatform/x.py"], registry, target="test", integration=True) == ["bundles/reference"]
    assert cb.changed(["migration/reconciliation/x.yml"], registry, target="test", integration=True) == []


def test_unrelated_changes_and_windows_separators(cb, registry):
    assert cb.changed(["docs/index.md", "README.md"], registry) == []
    assert cb.changed(["bundles\\sales\\orders\\databricks.yml"], registry) == ["bundles/sales/orders"]


def test_integration_flag_defaults_to_false(registry):
    assert registry["bundles/reference"].integration is True
    assert registry["bundles/sales/orders"].integration is False


@pytest.mark.parametrize(
    ("document", "message"),
    [
        ("bundles: {}\n", "registers no bundles"),
        ("bundles:\n  b:\n    paths: []\n    deploy: [test]\n", "b: paths must list at least one glob"),
        ("bundles:\n  b:\n    paths: [b/**]\n    deploy: [dev]\n", "b: deploy may only name test and prod"),
        ("bundles:\n  b:\n    paths: [b/**]\n    deploy: [test]\n    colour: red\n", "b: unknown keys colour"),
        # CD deploys to prod only after test succeeded: a prod-only bundle would never be deployed.
        ("bundles:\n  b:\n    paths: [b/**]\n    deploy: [prod]\n", "b: deploy to prod needs test"),
        ("global_paths: ci/versions.env\nbundles:\n  b:\n    paths: [b/**]\n", "global_paths must be a list"),
    ],
)
def test_the_registry_is_checked(cb, tmp_path, document, message):
    path = tmp_path / "bundle-paths.yml"
    path.write_text(document, encoding="utf-8", newline="\n")
    with pytest.raises(ValueError, match=message):
        cb.load_registry(path)


def test_main_prints_json_for_a_ci_matrix(cb, tmp_path, capsys):
    registry = tmp_path / "bundle-paths.yml"
    registry.write_text(REGISTRY, encoding="utf-8", newline="\n")
    files = tmp_path / "files.txt"
    files.write_text("bundles/sales/orders/README.md\n\nsrc/jobs/x.py\n", encoding="utf-8", newline="\n")
    assert cb.main(["--registry", str(registry), "--files", str(files), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == ["bundles/reference", "bundles/sales/orders"]

    files.write_text("docs/index.md\n", encoding="utf-8", newline="\n")
    assert cb.main(["--registry", str(registry), "--files", str(files), "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == []  # GitHub skips a job whose matrix would be empty


def test_main_all_and_lines(cb, tmp_path, capsys):
    registry = tmp_path / "bundle-paths.yml"
    registry.write_text(REGISTRY, encoding="utf-8", newline="\n")
    assert cb.main(["--registry", str(registry), "--all", "--target", "prod", "--format", "lines"]) == 0
    assert capsys.readouterr().out.splitlines() == ["bundles/sales/orders", "migration/reconciliation"]
    assert cb.main(["--registry", str(registry), "--all", "--target", "dev", "--format", "lines"]) == 0
    assert capsys.readouterr().out.splitlines() == [
        "bundles/reference",
        "bundles/sales/orders",
        "migration/reconciliation",
    ]
    assert cb.main(["--registry", str(registry), "--all", "--integration", "--format", "json"]) == 0
    assert json.loads(capsys.readouterr().out) == ["bundles/reference"]


def test_main_reads_the_git_diff_from_the_merge_base(cb, tmp_path, monkeypatch, capsys):
    registry = tmp_path / "bundle-paths.yml"
    registry.write_text(REGISTRY, encoding="utf-8", newline="\n")
    calls = []

    def fake_diff(base, head):
        calls.append((base, head))
        return ["migration/reconciliation/README.md"]

    monkeypatch.setattr(cb, "git_changed_files", fake_diff)
    assert cb.main(["--registry", str(registry), "--base", "origin/main", "--format", "lines"]) == 0
    assert calls == [("origin/main", "HEAD")]
    assert capsys.readouterr().out.splitlines() == ["migration/reconciliation"]


def test_a_moved_file_selects_the_bundle_it_left_and_the_one_it_joined(cb, git_history, monkeypatch):
    # git diff reports a rename under its new path only: the old bundle would keep the moved job.
    job = "resources:\n  jobs:\n    x: {}\n"
    before = git_history.commit({"bundles/sales/orders/resources/x.job.yml": job})
    after = git_history.commit(
        {"bundles/sales/orders/resources/x.job.yml": None, "bundles/reference/resources/x.job.yml": job}
    )
    for name, value in git_history.env.items():
        monkeypatch.setenv(name, value)
    assert sorted(cb.git_changed_files(before, after)) == [
        "bundles/reference/resources/x.job.yml",
        "bundles/sales/orders/resources/x.job.yml",
    ]


def test_main_needs_exactly_one_source_of_files(cb, tmp_path):
    with pytest.raises(SystemExit) as exit_info:
        cb.main(["--all", "--base", "origin/main"])
    assert exit_info.value.code == 2
