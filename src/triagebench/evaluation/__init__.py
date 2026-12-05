"""Evaluation of triage outcomes against ground truth (the only runtime package with labels).

Modules: `baselines` (label-aware training of the classical baselines, ADR 0016),
`metrics`, `bootstrap`, `paired`, `reweighting`, `breakdowns` (ADR 0020), `error_analysis`
(false dismissals), `test_sample` (ADR 0019), `service` (`EvaluationService`) and `files`
(a small text/JSON writer). Formulas and worked examples: `docs/metrics.md`.
"""
