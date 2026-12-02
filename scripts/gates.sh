#!/usr/bin/env bash
# Run the quality gates. Usage:
#   scripts/gates.sh            lint, format, types, import contracts, unit tests + coverage
#   scripts/gates.sh integration  integration tests (needs OpenSearch, see TB_OPENSEARCH__URL)
#   scripts/gates.sh all        both
#
# On hosts where native tools are blocked (docs/ENVIRONMENT.md), run it in Linux:
#   docker compose --profile dev run --rm dev scripts/gates.sh
set -euo pipefail

mode="${1:-static}"

static_gates() {
    uv sync --frozen
    uv run ruff check .
    uv run ruff format --check .
    uv run mypy
    uv run lint-imports
    uv run pytest -m unit --cov --cov-report=term-missing
}

integration_gates() {
    uv sync --frozen
    TB_REQUIRE_INTEGRATION=1 uv run pytest -m integration
}

case "$mode" in
    static) static_gates ;;
    integration) integration_gates ;;
    all) static_gates; integration_gates ;;
    *) echo "unknown mode: $mode (static | integration | all)" >&2; exit 2 ;;
esac
