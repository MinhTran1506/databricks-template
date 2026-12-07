#!/usr/bin/env bash
# Hand the pinned tool versions (ci/versions.env) to the CI system, so setup steps read one list,
# and on GitHub keep the Azure CLI login inside the job (AZURE_CONFIG_DIR, below).
#
#   ci/scripts/export-versions.sh
#
# GitHub Actions: appended to $GITHUB_ENV (later steps read ${{ env.TERRAFORM_VERSION }}).
# Azure Pipelines: one `task.setvariable` logging command per version ($(TERRAFORM_VERSION)).
# Elsewhere: printed as KEY=value.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 0 ]] || usage "export-versions.sh (no arguments)"

export_variable() {
  local key="$1" value="$2"
  if [[ -n "${GITHUB_ENV:-}" ]]; then
    printf '%s=%s\n' "$key" "$value" >>"$GITHUB_ENV"
  elif [[ -n "${TF_BUILD:-}" ]]; then
    printf '##vso[task.setvariable variable=%s]%s\n' "$key" "$value"
  else
    printf '%s=%s\n' "$key" "$value"
  fi
}

while IFS='=' read -r key value; do
  export_variable "$key" "$value"
  # uv reads UV_PYTHON: every `uv run` of the job uses the pinned Python (setup-uv's python-version
  # input sets the same on GitHub; on Azure Pipelines nothing else would).
  if [[ "$key" == PYTHON_VERSION ]]; then
    export_variable UV_PYTHON "$value"
  fi
done < <(grep -E '^[A-Z][A-Z0-9_]*=' "$REPO_ROOT/ci/versions.env")

# GitHub Actions: azure/login and the Azure CLI keep the login in ~/.azure, which every job of the
# runner's OS user would share; RUNNER_TEMP is emptied after each job, so no login outlives it.
# (Azure Pipelines' AzureCLI@2 already gives each task a configuration folder of its own.)
if [[ -n "${GITHUB_ENV:-}" && -n "${RUNNER_TEMP:-}" ]]; then
  export_variable AZURE_CONFIG_DIR "$RUNNER_TEMP/azure"
fi
