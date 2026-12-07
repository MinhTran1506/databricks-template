#!/usr/bin/env bash
# Deploy one bundle to one target: validate --strict and the conformance check first, then deploy.
#
#   ci/scripts/bundle-deploy.sh <bundle-dir> <target> [--auto-approve]
#
# Without --auto-approve the CLI refuses, in a non-interactive run, a deployment that deletes or
# recreates resources (a removed pipeline takes its tables with it). The job then fails and lists
# them; after reading the list, an operator re-runs the deployment with --auto-approve: the CD
# pipelines' `allow_destructive` input, passed as ALLOW_DESTRUCTIVE=true|false (empty: false; any
# case, as Azure Pipelines renders a boolean parameter True/False).
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 2 || ($# -eq 3 && "${3:-}" == --auto-approve) ]] ||
  usage "bundle-deploy.sh <bundle-dir> <target> [--auto-approve]"
refuse_rerun_of_main
dir="$1"
target="$2"
approve=("${@:3}")
allow="${ALLOW_DESTRUCTIVE:-}"
case "${allow,,}" in
true) approve=(--auto-approve) ;;
false | "") ;;
*) usage "ALLOW_DESTRUCTIVE must be true or false, got '$allow'" ;;
esac

validate_bundle "$dir" "$target"
in_dir "$dir" databricks bundle deploy -t "$target" "${approve[@]}"
