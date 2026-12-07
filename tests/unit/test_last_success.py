"""ci/scripts/last_success.py: the commit of the pipeline's newest successful run, from the CI API."""

from __future__ import annotations

import io
import json
import urllib.error
from urllib.parse import parse_qs, urlsplit

import pytest

SHA = "0123456789abcdef0123456789abcdef01234567"

GITHUB = {
    "GITHUB_ACTIONS": "true",
    "GITHUB_API_URL": "https://api.github.com",
    "GITHUB_REPOSITORY": "example-org/lakehouse",
    "GITHUB_WORKFLOW_REF": "example-org/lakehouse/.github/workflows/cd-bundles.yml@refs/heads/main",
    "GITHUB_TOKEN": "token-1",
}
AZURE = {
    "TF_BUILD": "True",
    "SYSTEM_COLLECTIONURI": "https://dev.azure.com/example-org/",
    "SYSTEM_TEAMPROJECTID": "6f1c3a52-0000-4000-8000-000000000000",
    "SYSTEM_DEFINITIONID": "17",
    "SYSTEM_ACCESSTOKEN": "token-2",
}


@pytest.fixture(scope="module")
def ls(script_module):
    return script_module("ci/scripts/last_success.py")


class FakeApi:
    """Answers every request with `document` (or raises `error`) and keeps the requests."""

    def __init__(self, document=None, error=None):
        self.document, self.error, self.requests = document, error, []

    def __call__(self, request, timeout):
        self.requests.append(request)
        if self.error:
            raise self.error
        return io.BytesIO(json.dumps(self.document).encode())

    def query(self):
        (request,) = self.requests
        parts = urlsplit(request.full_url)
        return parts.path, {k: v[0] for k, v in parse_qs(parts.query).items()}


def test_github_asks_for_the_workflows_successful_push_runs_on_the_branch(ls, capsys):
    api = FakeApi({"workflow_runs": [{"head_sha": SHA}]})
    assert ls.main([], env=GITHUB, opener=api) == 0
    assert capsys.readouterr().out.strip() == SHA
    path, query = api.query()
    assert path == "/repos/example-org/lakehouse/actions/workflows/cd-bundles.yml/runs"
    # Manual runs (shared dev, full redeploys) are not where the next change detection starts.
    assert query == {"branch": "main", "event": "push", "status": "success", "per_page": "1"}
    assert api.requests[0].get_header("Authorization") == "Bearer token-1"


def test_azure_devops_asks_for_the_definitions_successful_ci_runs_on_the_branch(ls, capsys):
    api = FakeApi({"count": 1, "value": [{"sourceVersion": SHA}]})
    assert ls.main(["--branch", "release"], env=AZURE, opener=api) == 0
    assert capsys.readouterr().out.strip() == SHA
    path, query = api.query()
    assert path == "/example-org/6f1c3a52-0000-4000-8000-000000000000/_apis/build/builds"
    assert query == {
        "definitions": "17",
        "branchName": "refs/heads/release",
        "statusFilter": "completed",
        "resultFilter": "succeeded",
        "reasonFilter": "individualCI,batchedCI",
        "queryOrder": "finishTimeDescending",
        "$top": "1",
        "api-version": "7.1",
    }
    assert api.requests[0].get_header("Authorization") == "Bearer token-2"


@pytest.mark.parametrize(("env", "document"), [(GITHUB, {"workflow_runs": []}), (AZURE, {"count": 0, "value": []})])
def test_no_successful_run_yet_prints_nothing(ls, capsys, env, document):
    assert ls.main([], env=env, opener=FakeApi(document)) == 0
    assert capsys.readouterr().out == ""


def test_outside_ci_it_refuses(ls, capsys):
    assert ls.main([], env={}, opener=FakeApi()) == 1
    assert "GitHub Actions or Azure Pipelines" in capsys.readouterr().err


@pytest.mark.parametrize(("env", "missing"), [(GITHUB, "GITHUB_TOKEN"), (AZURE, "SYSTEM_ACCESSTOKEN")])
def test_a_missing_setting_is_named(ls, capsys, env, missing):
    api = FakeApi()
    assert ls.main([], env={k: v for k, v in env.items() if k != missing}, opener=api) == 1
    assert missing in capsys.readouterr().err
    assert api.requests == []


def test_an_api_error_fails_instead_of_guessing(ls, capsys):
    error = urllib.error.HTTPError("https://api.github.com/x", 403, "Forbidden", {}, None)
    assert ls.main([], env=GITHUB, opener=FakeApi(error=error)) == 1
    assert "403" in capsys.readouterr().err
