#!/usr/bin/env python3
"""The commit of this pipeline's newest successful run on a branch: where CD's change detection starts.

CD deploys what changed since its last successful run, not since the previous push. A run that
failed, whose approval was rejected, or that was replaced while it waited (GitHub keeps one pending
run per concurrency group) left its changes undeployed; a diff from the last success still has them.

Usage (inside a CI job, from the repository root):
    last_success.py [--branch main]

Prints the commit SHA, or nothing when the pipeline has no successful run on the branch yet (the
caller then selects everything). Exits 1 when the CI API cannot be read: guessing could skip changes.

GitHub Actions: runs of the workflow file named by GITHUB_WORKFLOW_REF, push events only (manual runs
deploy to shared dev or redeploy everything); GITHUB_TOKEN needs `actions: read`.
Azure Pipelines: runs of the definition SYSTEM_DEFINITIONID started by CI triggers only; map
SYSTEM_ACCESSTOKEN into the step (`env: SYSTEM_ACCESSTOKEN: $(System.AccessToken)`).
Standard library only, like the other change-detection scripts.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from urllib.parse import quote, urlencode

TIMEOUT_SECONDS = 30


class SettingMissing(RuntimeError):
    """A variable the CI system sets (or the step must map) is not there."""


def _setting(env: Mapping[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if not value:
        raise SettingMissing(f"{name} is not set")
    return value


def github_request(env: Mapping[str, str], branch: str) -> urllib.request.Request:
    # GITHUB_WORKFLOW_REF: <owner>/<repo>/.github/workflows/<file>@<ref>; the API takes the file name.
    workflow = _setting(env, "GITHUB_WORKFLOW_REF").split("@", 1)[0].rsplit("/", 1)[-1]
    query = urlencode({"branch": branch, "event": "push", "status": "success", "per_page": 1})
    url = (
        f"{_setting(env, 'GITHUB_API_URL').rstrip('/')}/repos/{_setting(env, 'GITHUB_REPOSITORY')}"
        f"/actions/workflows/{quote(workflow)}/runs?{query}"
    )
    headers = {
        "Authorization": f"Bearer {_setting(env, 'GITHUB_TOKEN')}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    return urllib.request.Request(url, headers=headers)


def azure_request(env: Mapping[str, str], branch: str) -> urllib.request.Request:
    query = urlencode(
        {
            "definitions": _setting(env, "SYSTEM_DEFINITIONID"),
            "branchName": f"refs/heads/{branch}",
            "statusFilter": "completed",
            "resultFilter": "succeeded",
            "reasonFilter": "individualCI,batchedCI",
            "queryOrder": "finishTimeDescending",
            "$top": 1,
            "api-version": "7.1",
        },
        safe="$,",
    )
    url = (
        f"{_setting(env, 'SYSTEM_COLLECTIONURI').rstrip('/')}/{_setting(env, 'SYSTEM_TEAMPROJECTID')}"
        f"/_apis/build/builds?{query}"
    )
    return urllib.request.Request(url, headers={"Authorization": f"Bearer {_setting(env, 'SYSTEM_ACCESSTOKEN')}"})


def newest_commit(document: dict, platform: str) -> str | None:
    if platform == "github":
        runs = document.get("workflow_runs") or []
        return runs[0]["head_sha"] if runs else None
    builds = document.get("value") or []
    return builds[0]["sourceVersion"] if builds else None


def parse_args(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--branch", default="main", help="the branch CD deploys from (default main)")
    return parser.parse_args(argv)


def main(
    argv: list[str] | None = None,
    env: Mapping[str, str] = os.environ,
    opener: Callable = urllib.request.urlopen,
) -> int:
    args = parse_args(argv)
    if env.get("GITHUB_ACTIONS") == "true":
        platform, build = "github", github_request
    elif env.get("TF_BUILD", "").lower() == "true":
        platform, build = "azure", azure_request
    else:
        print("error: last_success.py runs inside GitHub Actions or Azure Pipelines", file=sys.stderr)
        return 1
    try:
        request = build(env, args.branch)
        with opener(request, timeout=TIMEOUT_SECONDS) as response:
            document = json.load(response)
    except SettingMissing as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError, ValueError) as error:
        print(f"error: cannot list the pipeline's runs ({error})", file=sys.stderr)
        return 1
    commit = newest_commit(document, platform)
    if commit:
        print(commit)
    return 0


if __name__ == "__main__":
    sys.exit(main())
