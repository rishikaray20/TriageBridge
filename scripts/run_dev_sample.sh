#!/usr/bin/env bash
# Run every configured strategy on the first N alerts of the frozen dev sample, one after
# another, and verify each run's ledger. Usage: scripts/run_dev_sample.sh [N] [MODEL]
set -uo pipefail

n="${1:-20}"
model="${2:-llama3.2:3b}"
strategies=(escalate_all severity_threshold gbdt_classifier direct_prompt react
            evidence_sufficient evidence_sufficient_challenger self_refine cove
            self_consistency)
export TB_LOGGING__JSON_FORMAT=false

for strategy in "${strategies[@]}"; do
    echo "=== ${strategy} (n=${n}, model=${model}) $(date -u +%FT%TZ)"
    out="$(uv run python -m triagebench triage sample --strategy "${strategy}" \
        --model "${model}" --n "${n}" 2>&1 | grep -v '^\s*$' | grep -v '\[info\|\[debug')"
    echo "${out}"
    ledger="$(echo "${out}" | sed -n 's/^ledger: //p' | tail -1)"
    if [ -n "${ledger}" ]; then
        uv run python -m triagebench ledger verify "${ledger}" 2>&1 | tail -1
    fi
done
echo "=== done $(date -u +%FT%TZ)"
