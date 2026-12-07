#!/usr/bin/env bash
# Bind one resource of a bundle to an existing job or pipeline in test or prod, or release it, then
# show the plan of the next deployment (docs/how-to/adopt-existing-job.md).
#
#   ci/scripts/bundle-bind.sh <bundle-dir> <test|prod> <resource-key> <job-or-pipeline-id>
#   ci/scripts/bundle-bind.sh <bundle-dir> <test|prod> <resource-key> unbind
#
# Run by the bundle-bind workflow (Azure DevOps: pipeline), as the deploy SP of the target: the
# binding is recorded in the deployment state under that identity's root_path, which is where the
# CD deployments look. Bound with a personal profile, it lands in the person's folder instead and
# the next CI deployment creates a second job. Dev has no binds: each engineer deploys a copy.
#
# The plan must list `update` (or nothing) for the key, never `create` or `delete`, before the
# pending deployment of the target is approved. `unbind` releases the object without deleting it.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 4 ]] || usage "bundle-bind.sh <bundle-dir> <test|prod> <resource-key> <job-or-pipeline-id|unbind>"
dir="$1"
target="$2"
key="$3"
id="$4"
[[ "$target" == test || "$target" == prod ]] || usage "target test or prod, got '$target' (dev deploys personal copies)"
# The inputs come from a person starting the workflow: refuse anything but a key and an ID.
# (A key never starts with `-`: the CLI would read it as an option.)
[[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_-]*$ ]] || usage "resource key: letters, digits, _ and -, not starting with -, got '$key'"
[[ "$id" == unbind || "$id" =~ ^[0-9]+$ || "$id" =~ ^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$ ]] ||
  usage "a job ID (digits), a pipeline ID (UUID) or unbind, got '$id'"

# Only from main: the prod target refuses other branches (git.branch), and the release runners and
# environments serve main only. Refused here, not skipped by the job's condition: a skipped job ends
# green and leaves the person who started it believing the resource is bound. (Local runs: no check.)
if [[ "${GITHUB_ACTIONS:-}" == true && "${GITHUB_REF:-}" != refs/heads/main ]]; then
  die "bind runs from main only, not ${GITHUB_REF:-an unknown ref}: start the workflow from main"
fi
if [[ -n "${TF_BUILD:-}" && "${BUILD_SOURCEBRANCH:-}" != refs/heads/main ]]; then
  die "bind runs from main only, not ${BUILD_SOURCEBRANCH:-an unknown ref}: run the pipeline from main"
fi

validate_bundle "$dir" "$target"
if [[ "$id" == unbind ]]; then
  in_dir "$dir" databricks bundle deployment unbind "$key" -t "$target"
else
  in_dir "$dir" databricks bundle deployment bind "$key" "$id" -t "$target" --auto-approve
fi
in_dir "$dir" databricks bundle plan -t "$target"
