#!/usr/bin/env bash
set -Eeuo pipefail

mapfile -t runs < <(
  gh api --paginate \
    "/repos/${GITHUB_REPOSITORY}/actions/runs?per_page=100" \
    --jq '.workflow_runs[] | [.id, .workflow_id, .status] | @tsv'
)

declare -A retained_workflows=()
for run in "${runs[@]}"; do
  IFS=$'\t' read -r run_id workflow_id status <<<"$run"
  if [[ -z "${retained_workflows[$workflow_id]+present}" ]]; then
    retained_workflows["$workflow_id"]=1
    continue
  fi
  # The foundation is still reviewing this exact origin-verification link.
  # Remove the hold when the production certificate has been issued.
  if [[ "$run_id" == "52079120101" ]]; then
    continue
  fi
  if [[ "$status" == "completed" ]]; then
    gh api --method DELETE "/repos/${GITHUB_REPOSITORY}/actions/runs/${run_id}"
  fi
done
