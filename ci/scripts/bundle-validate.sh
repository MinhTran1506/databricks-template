#!/usr/bin/env bash
# Validate a bundle for one or more targets against a real workspace and check each resolved
# configuration against the repository's bundle standard (check_bundle_conformance.py).
#
#   ci/scripts/bundle-validate.sh <bundle-dir> <target>...
#   ci/scripts/bundle-validate.sh bundles/sales/orders test prod
#
# Needs Databricks authentication for each target's workspace (CI: the environment's deploy SP).
# Pull requests validate offline instead (test.sh bundles: the in-process fake workspace).
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -ge 2 ]] || usage "bundle-validate.sh <bundle-dir> <target>..."
validate_bundle "$@"
