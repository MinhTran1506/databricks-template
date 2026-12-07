#!/usr/bin/env bash
# What a change touches, as outputs for the CI and CD pipelines: one diff, read by every job.
#
#   ci/scripts/changes.sh --base <ref>           # HEAD since its merge base with ref (pull requests)
#   ci/scripts/changes.sh --all                  # everything (a full redeploy)
#   ci/scripts/changes.sh --since-last-success [--branch main]
#                                                # since this pipeline's last successful run (CD)
#
# Outputs (step outputs in GitHub Actions, output variables in Azure Pipelines, KEY=value in the log):
#   range        the same selection for tf-plan.sh / tf-apply.sh in later jobs: --base=<ref> or --all
#   bundles      JSON list of the changed bundles
#   dev test prod  JSON lists of the changed bundles CI deploys there (changed_bundles.py --target)
#   integration  true when a bundle the integration suite tests is deployed to test
#   layers       JSON list of the Terraform {layer, env} pairs to plan, in apply order
#   layer_envs   JSON list of the environments among them, in apply order
#   terraform    true when the offline Terraform checks must run (changed_layers.py --checks)
#
# --since-last-success diffs from the commit of the pipeline's newest successful run on the branch
# (last_success.py): what a failed, rejected or replaced run did not deploy is still in that diff.
# Without such a run, when its commit is not in this clone (fetch the full history), or when the
# branch was rewritten so that commit is no longer behind HEAD, everything is selected. A run whose
# commit is OLDER than the last success (a re-run of an old run) fails: deploying it would put older
# code back. A CI API error fails the script too: no output is better than a wrong one.
#
# An all-zero --base (GitHub's `before` of the push that creates the branch) selects everything.
# Renamed files count for their old and their new path (--no-renames), as in changed_*.py.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

USAGE="changes.sh --base <ref> | --all | --since-last-success [--branch <branch>]"
[[ $# -ge 1 ]] || usage "$USAGE"

base=""
case "$1" in
--base)
  [[ $# -eq 2 && -n "$2" ]] || usage "$USAGE"
  base="$2"
  ;;
--base=?*)
  [[ $# -eq 1 ]] || usage "$USAGE"
  base="${1#--base=}"
  ;;
--all)
  [[ $# -eq 1 ]] || usage "$USAGE"
  ;;
--since-last-success)
  branch=main
  if [[ $# -eq 3 && "$2" == --branch && -n "$3" ]]; then
    branch="$3"
  elif [[ $# -ne 1 ]]; then
    usage "$USAGE"
  fi
  last="$("$PYTHON" "$REPO_ROOT/ci/scripts/last_success.py" --branch "$branch")"
  if [[ -z "$last" ]]; then
    log "no successful run on $branch yet: selecting everything"
  elif ! git cat-file -e "$last^{commit}" 2>/dev/null; then
    log "the last successful run's commit $last is not in this clone (shallow?): selecting everything"
  elif git merge-base --is-ancestor "$last" HEAD; then
    log "changes since the last successful run on $branch ($last)"
    base="$last"
  elif git merge-base --is-ancestor HEAD "$last"; then
    die "this run's commit $(git rev-parse HEAD) is older than the last successful run ($last): start a new run of $branch instead of re-running an old one"
  else
    log "the last successful run's commit $last is not an ancestor of HEAD ($branch was rewritten): selecting everything"
  fi
  ;;
*) usage "$USAGE" ;;
esac

if [[ "$base" =~ ^0+$ ]]; then
  log "no previous commit (first push of $base's branch): selecting everything"
  base=""
fi

if [[ -n "$base" ]]; then
  files="$CI_TMP/changed-files.txt"
  # Three dots: what HEAD changed since the merge base, as changed_bundles.py and changed_layers.py diff.
  run git diff --name-only --no-renames "$base...HEAD" >"$files"
  selection=(--files "$files")
  range="--base=$base"
else
  selection=(--all)
  range="--all"
fi

bundles() { "$PYTHON" "$REPO_ROOT/ci/scripts/changed_bundles.py" "${selection[@]}" --format json "$@"; }
layers() { "$PYTHON" "$REPO_ROOT/ci/scripts/changed_layers.py" "${selection[@]}" "$@"; }

# Lines to a JSON list of strings (the values are folder, layer and environment names).
json_list() {
  local item out=""
  while IFS= read -r item; do
    [[ -z "$item" ]] || out+="${out:+,}\"$item\""
  done
  printf '[%s]' "$out"
}
layer_envs() { layers --format lines | cut -d' ' -f2 | awk '!seen[$0]++' | json_list; }
integration() {
  local tested
  # `|| return`: errexit does not reach into $(...) here, and a failed selection must not read as "true".
  tested="$(bundles --target test --integration)" || return
  if [[ "$tested" == "[]" ]]; then echo false; else echo true; fi
}

# output <name> <command>...: a failed command fails the script (an argument `$(...)` would not).
output() {
  local name="$1" value
  shift
  value="$("$@")"
  set_output "$name" "$value"
}

set_output range "$range"
output bundles bundles
output dev bundles --target dev
output test bundles --target test
output prod bundles --target prod
output integration integration
output layers layers --format json
output layer_envs layer_envs
output terraform layers --checks
