# shellcheck shell=bash
# Shared helpers of ci/scripts/*.sh: sourced (`source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"`), never run.
#
# Every script works from the repository root, prints each command before running it and stops at
# the first failure (set -euo pipefail), so a CI log shows exactly what ran and where it broke.
set -euo pipefail

# mapfile and ${x^^} need bash 4; "${empty[@]}" under `set -u` needs 4.4 (4.0-4.3, e.g. RHEL 7's
# 4.2, report an empty array as unbound). macOS ships 3.2 as /bin/bash: brew install bash.
if ((BASH_VERSINFO[0] < 4 || (BASH_VERSINFO[0] == 4 && BASH_VERSINFO[1] < 4))); then
  printf 'error: bash 4.4 or newer required (this is %s)\n' "$BASH_VERSION" >&2
  exit 1
fi

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
export REPO_ROOT
cd "$REPO_ROOT"

# Scratch files of this run; removed on exit, also when a step fails.
CI_TMP="$(mktemp -d)"
cleanup() {
  rm -rf "$CI_TMP"
  # Saved Terraform plans hold state values in clear text: never leave one on a (self-hosted) runner.
  if [[ -d "${TF_OUT_DIR:-}" ]]; then
    find "$TF_OUT_DIR" -name '*.tfplan' -type f -delete
  fi
}
trap cleanup EXIT

log() { printf '==> %s\n' "$*" >&2; }
die() {
  printf 'error: %s\n' "$*" >&2
  exit 1
}
# Wrong arguments: exit 2 (like argparse), before anything has run.
usage() {
  printf 'usage: %s\n' "$*" >&2
  exit 2
}
run() {
  log "$*"
  "$@"
}
# Run a command in another directory without changing the caller's.
in_dir() {
  local dir="$1"
  shift
  (cd "$dir" && run "$@")
}

# python3 on CI agents; on Windows (Git Bash) python3 may be a Store alias that does not run.
if [[ -z "${PYTHON:-}" ]]; then
  if command -v python3 >/dev/null 2>&1 && python3 -c '' >/dev/null 2>&1; then
    PYTHON=python3
  else
    PYTHON=python
  fi
fi

# Refuse a re-run of a run of main (GitHub "Re-run jobs", Azure DevOps "Retry stage" or "Rerun
# failed jobs"), before anything deploys, plans or applies. A re-run keeps its run's commit and
# change detection (GitHub reuses the outputs of the jobs it does not re-run, so changes.sh's check
# for an older run never runs again): after a newer successful run, it would deploy or apply older
# code over newer. A new run of main deploys the current main and covers the same changes
# (--since-last-success). Runs of other branches (the shared-dev run, pull requests) may be re-run.
refuse_rerun_of_main() {
  local attempt=1 counter
  if [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" == refs/heads/main ]]; then
    attempt="${GITHUB_RUN_ATTEMPT:-1}"
  elif [[ -n "${TF_BUILD:-}" && "${BUILD_SOURCEBRANCH:-}" == refs/heads/main ]]; then
    for counter in "${SYSTEM_STAGEATTEMPT:-1}" "${SYSTEM_JOBATTEMPT:-1}"; do
      [[ "$counter" =~ ^[0-9]+$ ]] || die "attempt number '$counter' is not a number: start a new run of main"
      ((counter <= attempt)) || attempt="$counter"
    done
  fi
  [[ "$attempt" =~ ^[0-9]+$ ]] || die "attempt number '$attempt' is not a number: start a new run of main"
  if ((attempt > 1)); then
    die "attempt $attempt of a run of main: a re-run keeps this run's commit and could deploy or apply older code over a newer successful run; start a new run of main instead"
  fi
}

# Export the pinned tool versions (ci/versions.env) as variables of this shell.
load_versions() {
  local key value
  while IFS='=' read -r key value; do
    export "$key=$value"
  done < <(grep -E '^[A-Z][A-Z0-9_]*=' "$REPO_ROOT/ci/versions.env")
}

# Hand a key=value pair to the CI system (a step output), and print it for the log.
set_output() {
  local key="$1" value="$2"
  printf '%s=%s\n' "$key" "$value"
  if [[ -n "${GITHUB_OUTPUT:-}" ]]; then
    printf '%s=%s\n' "$key" "$value" >>"$GITHUB_OUTPUT"
  fi
  if [[ -n "${TF_BUILD:-}" ]]; then
    printf '##vso[task.setvariable variable=%s;isOutput=true]%s\n' "$key" "$value"
  fi
}

# Show a Markdown file in the run: GitHub's job summary, Azure Pipelines' run summary (Extensions
# tab). Azure takes the file's path and may read it after the step, so pass a file nothing rewrites.
publish_summary() {
  local file="$1"
  if [[ -n "${GITHUB_STEP_SUMMARY:-}" ]]; then
    cat "$file" >>"$GITHUB_STEP_SUMMARY"
  fi
  if [[ -n "${TF_BUILD:-}" ]]; then
    # Azure wants an absolute path; one that already is (TF_OUT_DIR) is passed unchanged.
    if [[ "$file" != /* && ! "$file" =~ ^[A-Za-z]: ]]; then
      file="$PWD/$file"
    fi
    printf '##vso[task.uploadsummary]%s\n' "$file"
  fi
}

# --- bundles ---------------------------------------------------------------------------------------

# validate_bundle <bundle-dir> <target>...: `bundle validate --strict` per target, then the
# repository's bundle standard on the resolved configuration (check_bundle_conformance.py).
validate_bundle() {
  local dir="$1" target resolved
  shift
  [[ -f "$dir/databricks.yml" ]] || die "$dir has no databricks.yml"
  resolved="$CI_TMP/validate.json"
  for target in "$@"; do
    in_dir "$dir" databricks bundle validate --strict -t "$target" -o json >"$resolved"
    run "$PYTHON" "$REPO_ROOT/ci/scripts/check_bundle_conformance.py" "$resolved" --target "$target"
  done
}

# --- terraform -------------------------------------------------------------------------------------

TF_ENV_LAYERS=(10-azure-foundation 20-databricks-account 30-databricks-workspace)
TF_GLOBAL_LAYER=15-account-global
TF_OUT_DIR="${TF_OUT_DIR:-$REPO_ROOT/.cache/terraform}"
export TF_IN_AUTOMATION=1 # Terraform output without "run terraform apply next" hints

tf_check_env() {
  [[ "$1" != */* && "$1" != .* && -d "$REPO_ROOT/infra/envs/$1" ]] || usage "unknown environment '$1' (infra/envs/<env>)"
}

# tf_check_pair <env> <layer>: exit 2 unless CI may plan this layer in this environment.
tf_check_pair() {
  local env="$1" layer="$2" known
  tf_check_env "$env"
  if [[ "$env" == _global ]]; then
    [[ "$layer" == "$TF_GLOBAL_LAYER" ]] || usage "environment _global has only layer $TF_GLOBAL_LAYER"
    return
  fi
  for known in "${TF_ENV_LAYERS[@]}"; do
    [[ "$layer" == "$known" ]] && return
  done
  usage "unknown layer '$layer' for $env: ${TF_ENV_LAYERS[*]} (00-bootstrap is applied by a platform admin)"
}

# tf_layers <env> (--base REF | --base=REF | --all | <layer>...): the layers to run, one per line, in
# apply order. --base=REF is the `range` output of changes.sh, handed from its job to later ones.
tf_layers() {
  local env="$1"
  shift
  case "${1:-}" in
  --base)
    [[ $# -eq 2 ]] || usage "--base <git ref>"
    "$PYTHON" "$REPO_ROOT/ci/scripts/changed_layers.py" --base "$2" --env "$env" --format lines | cut -d' ' -f1
    ;;
  --base=?*)
    [[ $# -eq 1 ]] || usage "--base=<git ref>"
    "$PYTHON" "$REPO_ROOT/ci/scripts/changed_layers.py" --base "${1#--base=}" --env "$env" --format lines | cut -d' ' -f1
    ;;
  --all)
    "$PYTHON" "$REPO_ROOT/ci/scripts/changed_layers.py" --all --env "$env" --format lines | cut -d' ' -f1
    ;;
  *) printf '%s\n' "$@" ;;
  esac
}

# tf_resolve_layers <env> (--base REF | --all | <layer>...): sets TF_LAYERS. A failed change
# detection (an unknown ref) fails the script instead of looking like "nothing changed".
tf_resolve_layers() {
  local env="$1" list layer
  shift
  tf_check_env "$env"
  list="$(tf_layers "$env" "$@")"
  TF_LAYERS=()
  if [[ -n "$list" ]]; then
    mapfile -t TF_LAYERS <<<"$list"
  fi
  for layer in "${TF_LAYERS[@]}"; do
    tf_check_pair "$env" "$layer"
  done
}

# tf_identity: the Terraform identity inside Azure Pipelines' AzureCLI@2 task. The task exports the
# service connection's ID and app (AZURESUBSCRIPTION_*); with them, the azurerm provider and backend
# request a fresh OIDC token from Azure Pipelines whenever they need one (SYSTEM_ACCESSTOKEN and
# SYSTEM_OIDCREQUESTURI, mapped by the step), so a long apply outlives the task's one idToken.
# Values the caller set win; GitHub Actions sets ARM_* in the workflow and has no AZURESUBSCRIPTION_*.
tf_identity() {
  [[ -n "${TF_BUILD:-}" && -n "${AZURESUBSCRIPTION_SERVICE_CONNECTION_ID:-}" ]] || return 0
  export ARM_USE_OIDC="${ARM_USE_OIDC:-true}"
  export ARM_CLIENT_ID="${ARM_CLIENT_ID:-${AZURESUBSCRIPTION_CLIENT_ID:-}}"
  export ARM_TENANT_ID="${ARM_TENANT_ID:-${AZURESUBSCRIPTION_TENANT_ID:-}}"
  export ARM_ADO_PIPELINE_SERVICE_CONNECTION_ID="${ARM_ADO_PIPELINE_SERVICE_CONNECTION_ID:-$AZURESUBSCRIPTION_SERVICE_CONNECTION_ID}"
}

# tf_init <env> <layer>: the environment's backend, one state file per layer (infra/README.md).
tf_init() {
  local env="$1" layer="$2"
  run terraform "-chdir=infra/layers/$layer" init -input=false -reconfigure \
    "-backend-config=../../envs/$env/backend.hcl" "-backend-config=key=$env/$layer.tfstate"
}

# tf_var_files <env> <layer>: the -var-file arguments, as infra/README.md applies the layer.
tf_var_files() {
  local env="$1" layer="$2"
  if [[ "$env" == _global ]]; then
    printf '%s\n' "-var-file=../../envs/_global/$layer.tfvars"
  else
    printf '%s\n' "-var-file=../../envs/$env/common.tfvars" "-var-file=../../envs/$env/$layer.tfvars"
  fi
}

# tf_plan <env> <layer>: init, plan into $TF_OUT_DIR/<env>/<layer>.tfplan and write the plan text
# next to it. Sets TF_CHANGES=true|false; returns non-zero when the plan fails.
# shellcheck disable=SC2034 # TF_CHANGES is read by tf-plan.sh and tf-apply.sh
tf_plan() {
  local env="$1" layer="$2" dir="$TF_OUT_DIR/$1" code=0
  local -a var_files
  mkdir -p "$dir"
  tf_init "$env" "$layer"
  mapfile -t var_files < <(tf_var_files "$env" "$layer")
  run terraform "-chdir=infra/layers/$layer" plan -input=false -lock-timeout=10m -detailed-exitcode \
    "-out=$dir/$layer.tfplan" "${var_files[@]}" || code=$?
  case "$code" in
  0) TF_CHANGES=false ;;
  2) TF_CHANGES=true ;;
  *)
    log "plan of $layer ($env) failed"
    return 1
    ;;
  esac
  run terraform "-chdir=infra/layers/$layer" show -no-color "$dir/$layer.tfplan" >"$dir/$layer.txt"
}

# tf_summary <env> <layer> <changes> [file]: one Markdown section per plan, appended to the file
# (default $TF_OUT_DIR/<env>/summary.md: the job summary and the pull request comment). Plan text is
# cut at TF_SUMMARY_MAX_BYTES per layer: a GitHub comment holds 65536 characters.
tf_summary() {
  local env="$1" layer="$2" changes="$3" text="$TF_OUT_DIR/$1/$2.txt" summary="${4:-$TF_OUT_DIR/$1/summary.md}"
  local result max="${TF_SUMMARY_MAX_BYTES:-20000}"
  result="$(grep -E '^(Plan:|No changes\.|Changes to Outputs:)' "$text" | head -n 1 || true)"
  {
    printf '### Terraform %s / %s\n\n' "$env" "$layer"
    printf '%s\n\n' "${result:-changes: $changes}"
    printf '<details><summary>Plan</summary>\n\n```text\n'
    head -c "$max" "$text"
    if [[ "$(wc -c <"$text")" -gt "$max" ]]; then
      printf '\n... cut at %s bytes: the full plan is in the job log\n' "$max"
    fi
    printf '\n```\n\n</details>\n\n'
  } >>"$summary"
}
