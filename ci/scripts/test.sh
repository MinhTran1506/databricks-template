#!/usr/bin/env bash
# The test suites as CI runs them. Extra arguments go to pytest.
#
#   ci/scripts/test.sh unit      # unit, contract and data-quality tests, then each product's own tests
#                                # (local Spark, Java 17 or 21)
#   ci/scripts/test.sh bundles   # bundle validate --strict for every target against the fake workspace
#   ci/scripts/test.sh delta     # MERGE and write tests on local Delta Lake (downloads the Delta jars)
#   ci/scripts/test.sh integration reset|e2e-1|e2e-2|sql-examples
#                                # one stage of the workspace suite: run its job, then check its tables
#
# CI must not pass a suite by skipping it: bundles sets REQUIRE_DATABRICKS_CLI=1, delta
# REQUIRE_DELTA=1 and integration REQUIRE_INTEGRATION=1, so a missing CLI, delta-spark or workspace
# setting fails the run (tests/skips.py).
#
# Integration stages run in this order after the reference bundle is deployed (CD), each starting
# its job with `bundle run` (which waits for the run and fails with it): reset empties the domain,
# e2e-1 and e2e-2 run reference_e2e with one and two seed batches, sql-examples runs the Synapse
# examples. INTEGRATION_TARGET (default test) is the deployed target. The CLI takes the workspace
# from the target; the checks' SDK client gets it as DATABRICKS_HOST (read with `bundle validate`)
# unless the caller set DATABRICKS_HOST or DATABRICKS_CONFIG_PROFILE. Both sign in with the
# pipeline's Azure login.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

INTEGRATION_USAGE="test.sh integration reset|e2e-1|e2e-2|sql-examples [pytest arguments]"

# Run the reference job `job` in `target` (extra name=value job parameters), through bundle-run.sh.
run_reference_job() {
  local target="$1" job="$2"
  shift 2
  run "$BASH" "$REPO_ROOT/ci/scripts/bundle-run.sh" bundles/reference "$target" "$job" "$@"
}

# The workspace URL of the reference bundle's `target` (its workspace.host).
reference_host() {
  local target="$1" resolved="$CI_TMP/reference.json"
  in_dir bundles/reference databricks bundle validate -t "$target" -o json >"$resolved"
  "$PYTHON" -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["workspace"]["host"])' \
    "$resolved"
}

# The checks of one stage: `module` with REQUIRE_INTEGRATION=1, the target and the seed batches.
# The suite never falls back to a default profile (tests/integration/conftest.py), so without a
# host or profile from the caller it gets the host the job ran in.
integration_checks() {
  local target="$1" module="$2" seed_batches="$3" host
  shift 3
  local settings=(REQUIRE_INTEGRATION=1 "INTEGRATION_TARGET=$target")
  [[ -z $seed_batches ]] || settings+=("INTEGRATION_STAGE=$seed_batches")
  if [[ -z ${DATABRICKS_HOST:-} && -z ${DATABRICKS_CONFIG_PROFILE:-} ]]; then
    host="$(reference_host "$target")"
    settings+=("DATABRICKS_HOST=$host")
  fi
  run env "${settings[@]}" uv run --frozen pytest -m integration "$module" "$@"
}

[[ $# -ge 1 ]] || usage "test.sh unit|bundles|delta|integration [pytest arguments]"
mode="$1"
shift
load_versions

case "$mode" in
unit)
  # pytest exits 5 when a `-k` or `-m` selection collects nothing in a suite. The suites below are
  # selected together, so that is no failure of one of them; the run fails (5) only when no suite
  # ran a test, so a typo in the selection never passes as green.
  collected=0
  code=0
  run uv run --frozen pytest -m "not delta" tests/unit tests/contract tests/data_quality "$@" || code=$?
  ((code == 0 || code == 5)) || exit "$code"
  ((code != 0)) || collected=1
  # Each data product's own tests (bundles/<domain>/<product>/tests), with the product's pytest
  # settings (-c: pythonpath src) in the repository's environment, run from the root. Not when the
  # caller named test files or folders: that selects specific tests, and a path appended to the
  # product's command would run it a second time under the product's settings.
  products=true
  for arg in "$@"; do
    [[ ! -e "$arg" ]] || products=false
  done
  if [[ "$products" == true ]]; then
    for project in bundles/*/*/pyproject.toml; do
      [[ -d "$(dirname "$project")/tests" ]] || continue
      code=0
      run uv run --frozen pytest -c "$project" --rootdir "$(dirname "$project")" "$(dirname "$project")/tests" "$@" || code=$?
      ((code == 0 || code == 5)) || exit "$code"
      ((code != 0)) || collected=1
    done
  fi
  ((collected == 1)) || exit 5
  ;;
bundles)
  log "REQUIRE_DATABRICKS_CLI=1 (DATABRICKS_CLI=${DATABRICKS_CLI:-databricks on PATH})"
  REQUIRE_DATABRICKS_CLI=1 run uv run --frozen pytest tests/bundles "$@"
  ;;
delta)
  # delta-spark lags PySpark: a matching pair is layered over the dev environment for this run only.
  log "REQUIRE_DELTA=1"
  REQUIRE_DELTA=1 run uv run --frozen --with "pyspark==$DELTA_PYSPARK_VERSION" \
    --with "delta-spark==$DELTA_SPARK_VERSION" pytest -m delta tests/unit tests/contract tests/data_quality "$@"
  ;;
integration)
  [[ $# -ge 1 ]] || usage "$INTEGRATION_USAGE"
  stage="$1"
  shift
  target="${INTEGRATION_TARGET:-test}"
  # Terraform creates the reference domain in dev and test only; CI never deploys it to prod.
  [[ $target == dev || $target == test ]] || usage "INTEGRATION_TARGET must be dev or test, got '$target'"
  case "$stage" in
  reset)
    run_reference_job "$target" reference_reset
    ;;
  e2e-1 | e2e-2)
    seed_batches="${stage#e2e-}"
    run_reference_job "$target" reference_e2e "seed_batches=$seed_batches"
    integration_checks "$target" tests/integration/test_reference_e2e.py "$seed_batches" "$@"
    ;;
  sql-examples)
    run_reference_job "$target" reference_sql_examples
    integration_checks "$target" tests/integration/test_sql_examples.py "" "$@"
    ;;
  *) usage "$INTEGRATION_USAGE (unknown stage '$stage')" ;;
  esac
  ;;
*) usage "test.sh unit|bundles|delta|integration [pytest arguments] (unknown mode '$mode')" ;;
esac
