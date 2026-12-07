#!/usr/bin/env bash
# Devcontainer setup (postCreateCommand in devcontainer.json): the CLIs at the versions of
# ci/versions.env, then the dev environment and the git hooks, as `just setup` does.
#
# The image brings Python (PYTHON_VERSION) and the features Java (JAVA_VERSION) and the Azure CLI.
# devcontainer.json cannot read ci/versions.env, so tests/contract/test_ci.py keeps those two equal
# to it. Sign in yourself afterwards (az login, databricks auth login --profile <name>): the
# container holds no credentials.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# ~/.local/bin is on the image's PATH; install-tools.sh checks each release's SHA-256.
TOOLS_DIR="$HOME/.local/bin" bash ci/scripts/install-tools.sh uv databricks terraform tflint
"$HOME/.local/bin/uv" sync --frozen
"$HOME/.local/bin/uv" run --frozen pre-commit install
