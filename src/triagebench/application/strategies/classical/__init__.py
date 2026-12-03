"""Classical baselines behind `TriageStrategy`: escalate-all, severity threshold, GBDT.

They never read ground truth: thresholds and models are tuned and trained in
`triagebench.evaluation.baselines` and reach these strategies as plain parameters or as a
hash-verified model file (ADR 0016).
"""
