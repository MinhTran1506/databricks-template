#!/usr/bin/env bash
# Run one deployed bundle resource (a job) and wait for it; fails when the run fails.
#
#   ci/scripts/bundle-run.sh <bundle-dir> <target> <resource-key> [name=value ...]
#   ci/scripts/bundle-run.sh bundles/reference test reference_e2e seed_batches=1
#
# name=value pairs become job parameters (`--params`). One CLI call must finish within the life of
# its credentials (about an hour with federated CI identities): long runs are separate calls, each
# after a fresh login (ci/README.md "Identities").
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -ge 3 ]] || usage "bundle-run.sh <bundle-dir> <target> <resource-key> [name=value ...]"
dir="$1"
target="$2"
key="$3"
shift 3

args=(bundle run -t "$target" "$key")
if [[ $# -gt 0 ]]; then
  for pair in "$@"; do
    [[ "$pair" == [A-Za-z_]*=* ]] || usage "job parameter '$pair' is not name=value"
  done
  args+=(--params "$(
    IFS=,
    printf '%s' "$*"
  )")
fi
in_dir "$dir" databricks "${args[@]}"
