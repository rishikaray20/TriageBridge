#!/usr/bin/env bash
# Run the quality gates. Usage:
#   scripts/gates.sh            lint, format, types, import contracts, unit tests + coverage
#   scripts/gates.sh integration  integration tests (needs OpenSearch, see TB_OPENSEARCH__URL)
#   scripts/gates.sh security   secret scan and dependency audit (pip-audit needs network)
#   scripts/gates.sh all        all three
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

# Secrets: detect-secrets over tracked files against the audited baseline (new findings
# fail). Dependencies: pip-audit over the exact locked set; it sends package names and
# versions (no project data) to the PyPI vulnerability service. The web app adds
# `npm audit` (docs/notes/container_hardening.md).
security_gates() {
    uv sync --frozen
    git ls-files -z | xargs -0 uv run python -m detect_secrets.pre_commit_hook \
        --baseline .secrets.baseline
    local requirements
    requirements="$(mktemp)"
    uv export --frozen --no-emit-project --format requirements-txt >"$requirements"
    uv run python -m pip_audit --strict --disable-pip --require-hashes \
        --progress-spinner off -r "$requirements"
    rm -f "$requirements"
    if [ -f web/package-lock.json ]; then
        (cd web && npm audit --audit-level=moderate)
    fi
}

integration_gates() {
    uv sync --frozen
    TB_REQUIRE_INTEGRATION=1 uv run pytest -m integration
}

case "$mode" in
    static) static_gates ;;
    integration) integration_gates ;;
    security) security_gates ;;
    all) static_gates; security_gates; integration_gates ;;
    *) echo "unknown mode: $mode (static | integration | security | all)" >&2; exit 2 ;;
esac
