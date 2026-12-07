#!/usr/bin/env bash
# Deploy a list of bundles to one target, one after the other (bundle-deploy.sh for each).
#
#   ci/scripts/bundle-deploy-each.sh <target> '<JSON list of bundle folders>'
#
# For Azure Pipelines, whose deployment jobs (the ones an environment's approval guards) have no
# matrix: one job deploys the list that changes.sh selected for the target. Like GitHub's matrix
# with fail-fast: false, a failed bundle does not stop the others; the job fails at the end and
# names the failed bundles. ALLOW_DESTRUCTIVE reaches each deployment unchanged.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 2 ]] || usage "bundle-deploy-each.sh <target> '<JSON list of bundle folders>'"
refuse_rerun_of_main
target="$1"
list="$2"

# One folder per line; a value that is not a JSON list of strings is a usage error, like a wrong
# argument (nothing has been deployed yet).
if ! bundles_text="$(
  "$PYTHON" -c '
import json, sys
bundles = json.loads(sys.argv[1])
if not isinstance(bundles, list) or not all(isinstance(b, str) and b for b in bundles):
    raise ValueError
print("\n".join(bundles))
' "$list" 2>/dev/null
)"; then
  usage "bundle-deploy-each.sh <target> '<JSON list of bundle folders>' (got '$list')"
fi
bundles=()
if [[ -n "$bundles_text" ]]; then
  mapfile -t bundles <<<"$bundles_text"
fi

failed=()
for bundle in "${bundles[@]}"; do
  # A subshell per bundle: bundle-deploy.sh exits on its first error, the loop goes on.
  if ! bash "$REPO_ROOT/ci/scripts/bundle-deploy.sh" "$bundle" "$target"; then
    log "deployment of $bundle to $target failed"
    failed+=("$bundle")
  fi
done

if [[ ${#failed[@]} -gt 0 ]]; then
  die "failed: ${failed[*]}"
fi
log "deployed ${#bundles[@]} bundle(s) to $target"
