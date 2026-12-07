#!/usr/bin/env bash
# Offline Terraform checks of infra/ (no state, no cloud access): the commands of infra/README.md
# "Testing" — format, validate every root and module, the mocked-provider tests, tflint, checkov.
#
#   ci/scripts/tf-check.sh
#
# Needs terraform and tflint on PATH (versions in ci/versions.env) and uv (checkov runs pinned via
# uvx). `init -backend=false` downloads providers; tflint --init downloads its rulesets.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 0 ]] || usage "tf-check.sh (no arguments)"
load_versions

run terraform fmt -check -recursive infra

# Every folder with .tf files, except provider caches and test fixtures (paths hold no newlines).
mapfile -t roots < <(
  find infra/modules infra/layers -name '*.tf' -not -path '*/.terraform/*' -not -path '*/tests/*' |
    sed 's|/[^/]*$||' | sort -u
)
for root in "${roots[@]}"; do
  run terraform "-chdir=$root" init -backend=false -input=false >/dev/null
  run terraform "-chdir=$root" validate -no-color
done

# The folders whose tests/ hold mocked-provider tests (terraform test).
mapfile -t tested < <(
  find infra -path '*/tests/*.tftest.hcl' -not -path '*/.terraform/*' | sed 's|/tests/[^/]*$||' | sort -u
)
for root in "${tested[@]}"; do
  run terraform "-chdir=$root" test
done

run tflint --init --config "$REPO_ROOT/.tflint.hcl"
run tflint --recursive --config "$REPO_ROOT/.tflint.hcl"

run uvx --from "checkov==$CHECKOV_VERSION" checkov -d infra --config-file .checkov.yaml
