#!/usr/bin/env bash
# Every linter of the repository. Unlike the other scripts it runs all checks before failing, so one
# run lists everything to fix.
#
#   ci/scripts/lint.sh
#
# Needs uv and the dev environment (`uv sync`); the linters come from the lock file. Terraform is
# checked by tf-check.sh (it needs terraform and tflint).
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 0 ]] || usage "lint.sh (no arguments)"

failed=()
check() {
  local name="$1"
  shift
  if ! "$@"; then
    failed+=("$name")
  fi
}

check "ruff" run uv run --frozen ruff check .
check "ruff format" run uv run --frozen ruff format --check .
check "sqlfluff" run uv run --frozen sqlfluff lint src bundles migration
# dbt models use the jinja templater, which sqlfluff reads only from the working directory's config.
check "sqlfluff dbt" in_dir src/dbt uv run --frozen sqlfluff lint .
check "yamllint" run uv run --frozen yamllint --strict -c .yamllint.yml .

scripts=()
while IFS= read -r script; do
  scripts+=("$script")
done < <(git ls-files --cached --others --exclude-standard -- '*.sh')
check "shellcheck" run uv run --frozen shellcheck "${scripts[@]}"
# Offline: a tool version changed in ci/versions.env needs its checksums in ci/tool-checksums.txt.
check "tool checksums" run bash ci/scripts/install-tools.sh --check-checksums
# docs/reference/configuration.md is generated from the files that define the settings: a changed
# variable, schema or version needs `config_reference.py --write` in the same change.
check "configuration reference" run uv run --frozen python ci/scripts/config_reference.py --check

# One CI option may have been deleted (ci/README.md "Choose one option"): check what is there.
if [[ -d .github/workflows ]]; then
  # actionlint runs shellcheck on every `run:` block (shellcheck-py is on PATH inside uv run).
  check "actionlint" run uv run --frozen actionlint
fi
if [[ -d .azuredevops ]]; then
  check "azure pipelines schema" run uv run --frozen python ci/scripts/check_ado_pipelines.py
fi

if [[ ${#failed[@]} -gt 0 ]]; then
  die "lint failed: $(
    IFS=,
    printf '%s' "${failed[*]}" | sed 's/,/, /g'
  )"
fi
log "lint passed"
