#!/usr/bin/env bash
# Plan and apply Terraform layers of one environment, layer by layer in apply order.
#
#   ci/scripts/tf-apply.sh <env> --base <git ref> | --all | <layer>...   (as tf-plan.sh)
#
# Each layer is planned and its saved plan applied before the next layer is planned: layers 20 and
# 30 read the outputs of the layers before them (terraform_remote_state). A layer without changes is
# not applied. The plan text goes to the job summary before the apply, so the run shows what it
# applied. Runs as the environment's Terraform identity on a self-hosted runner; CI binds the job to
# the environment and its approval (ci/README.md).
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -ge 2 ]] || usage "tf-apply.sh <env> (--base <git ref> | --all | <layer>...)"
refuse_rerun_of_main
env="$1"
shift
tf_resolve_layers "$env" "$@"
tf_identity

mkdir -p "$TF_OUT_DIR/$env"
if [[ ${#TF_LAYERS[@]} -eq 0 ]]; then
  log "no Terraform changes for $env"
fi
for layer in "${TF_LAYERS[@]}"; do
  # One summary file per layer: Azure Pipelines may read a published file after the step.
  summary="$TF_OUT_DIR/$env/$layer.md"
  : >"$summary"
  tf_plan "$env" "$layer"
  tf_summary "$env" "$layer" "$TF_CHANGES" "$summary"
  publish_summary "$summary"
  if [[ "$TF_CHANGES" == true ]]; then
    run terraform "-chdir=infra/layers/$layer" apply -input=false -lock-timeout=10m "$TF_OUT_DIR/$env/$layer.tfplan"
  else
    log "$layer ($env): no changes, nothing to apply"
  fi
  rm -f "$TF_OUT_DIR/$env/$layer.tfplan"
done
