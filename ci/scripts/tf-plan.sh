#!/usr/bin/env bash
# Plan Terraform layers of one environment, in apply order, without applying.
#
#   ci/scripts/tf-plan.sh <env> --base <git ref>   # the layers changed since the ref (changed_layers.py;
#                                                  # --base=<ref>: the `range` output of changes.sh)
#   ci/scripts/tf-plan.sh <env> --all              # every layer of the environment
#   ci/scripts/tf-plan.sh <env> <layer>...         # these layers (_global: 15-account-global)
#
# Writes $TF_OUT_DIR/<env>/<layer>.txt (plan text) and summary.md (one section per layer: the run
# summary and, on GitHub, the pull request comment), and sets the output `changes=true|false`
# (CI runs the apply only when it is true). A re-run of a run of main is refused (lib.sh).
# Needs the environment's Terraform identity (ARM_* variables, Azure CLI login for the Databricks
# provider) and network access to its state storage: a self-hosted runner in the VNet.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -ge 2 ]] || usage "tf-plan.sh <env> (--base <git ref> | --all | <layer>...)"
refuse_rerun_of_main
env="$1"
shift
tf_resolve_layers "$env" "$@"
tf_identity

changes=false
summary="$TF_OUT_DIR/$env/summary.md"
mkdir -p "$TF_OUT_DIR/$env"
: >"$summary"
if [[ ${#TF_LAYERS[@]} -eq 0 ]]; then
  log "no Terraform changes for $env"
  printf '### Terraform %s\n\nNo layer changed.\n' "$env" >"$summary"
fi
for layer in "${TF_LAYERS[@]}"; do
  tf_plan "$env" "$layer"
  tf_summary "$env" "$layer" "$TF_CHANGES"
  if [[ "$TF_CHANGES" == true ]]; then
    changes=true
  fi
done

publish_summary "$summary"
set_output changes "$changes"
