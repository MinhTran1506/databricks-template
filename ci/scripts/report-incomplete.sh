#!/usr/bin/env bash
# Fail an Azure DevOps run that skipped a stage it needed: the last stage of cd-bundles.yml and
# terraform.yml runs this only when nothing failed but a needed deployment or apply did not succeed.
#
#   ci/scripts/report-incomplete.sh
#
# Why: an approval that times out skips its stage instead of failing it, so the run would end as
# Succeeded and the next run's change detection (last_success.py, successful runs only) would start
# after changes that were never deployed or applied. A failed run keeps the previous success as the
# starting point, so the next run deploys or applies them. Retrying the skipped stage is refused
# (lib.sh refuse_rerun_of_main): after a newer successful run it would deploy older code.
source "$(dirname "${BASH_SOURCE[0]}")/lib.sh"

[[ $# -eq 0 ]] || usage "report-incomplete.sh (no arguments)"

die "a stage this run needed did not succeed (an approval timed out or a stage was skipped): the run fails so that the next run of main deploys or applies these changes again; start a new run of main (retrying a stage of this run is refused)"
