# Gate diagnosis: why `evidence_sufficient` escalated every benign alert (2026-12-09)

Dev split only. Question (known issue 2): the E0/E0b pilots escalated every alert, like
`escalate_all`. Was the gate's requirement unmet, did the model choose ESCALATE, or did tools
fail? Reproduce with `uv run python scripts/gate_diagnosis.py` (ledgers, results store, dev
labels only to select benign alerts). The "before" feasibility table is reproduced with
`TB_COVERAGE__QUIET_TOLERANCE_MINUTES='{"apache.access": 0, "mail.syslog": 0, "apache.error": 0}'`.

## 1. Ledger classification (before the fixes)

Every benign alert escalated by an `evidence_sufficient*` config in the results store (2
distinct alerts, both `webserver` Apache alerts, replayed across E0, E0b and its extension
and both models). For each, the unmet requirements of the first gate round with a root
cause, and what ended the investigation:

| experiment | model | alert | first-round unmet requirement: cause | ending |
|---|---|---|---|---|
| 3862ca214136b8ef | llama3.2:3b | 1685988653.6762396 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>positive_benign_evidence: no positive HIT cited<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| 3862ca214136b8ef | llama3.2:3b | 1686021096.2401646 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| bb25aa844155a247 | llama3.2:3b | 1685988653.6762396 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>positive_benign_evidence: no positive HIT cited<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| bb25aa844155a247 | llama3.2:3b | 1686021096.2401646 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| bb25aa844155a247 | llama3.2:3b | 1685988653.6762396 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>positive_benign_evidence: no positive HIT cited<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| bb25aa844155a247 | llama3.2:3b | 1686021096.2401646 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| bb25aa844155a247 | qwen3:1.7b | 1685988653.6762396 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>empty_results_covered: cited an error or no-coverage step<br>checklist_satisfied: required check not run | forced (gate) |
| bb25aa844155a247 | qwen3:1.7b | 1686021096.2401646 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>positive_benign_evidence: no positive HIT cited<br>empty_results_covered: cited an error or no-coverage step<br>checklist_satisfied: required check not run | forced (gate) |
| bb25aa844155a247 | qwen3:1.7b | 1685988653.6762396 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>empty_results_covered: cited an error or no-coverage step<br>checklist_satisfied: required check not run | forced (gate) |
| bb25aa844155a247 | qwen3:1.7b | 1686021096.2401646 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>positive_benign_evidence: no positive HIT cited<br>empty_results_covered: cited an error or no-coverage step<br>checklist_satisfied: required check not run | forced (gate) |
| da657d640d8cdcd9 | llama3.2:3b | 1685988653.6762396 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>positive_benign_evidence: no positive HIT cited<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |
| da657d640d8cdcd9 | llama3.2:3b | 1686021096.2401646 | coverage_verified: required sources not complete (quiet hours counted as gaps)<br>checklist_satisfied: required check not run | model chose ESCALATE after the gate feedback |

- 12 x coverage_verified: required sources not complete (quiet hours counted as gaps)
- 12 x checklist_satisfied: required check not run
- 8 x model chose ESCALATE after the gate feedback
- 6 x positive_benign_evidence: no positive HIT cited
- 4 x empty_results_covered: cited an error or no-coverage step
- 4 x forced (gate)

Every benign alert first proposed DISMISS (the gate ran in all 12), so the escalations are
not the model's first choice. In the first round:

- **coverage_verified failed in 12 of 12** because `check_coverage` reported `apache.access`
  and `apache.error` incomplete on `webserver`: quiet night hours counted as gaps (defect
  D2), not missing collection.
- **checklist_satisfied failed in 12 of 12**: the required `search_events` over the Apache
  sources had not been run. In the extra round the model ran them as the gate message said,
  `search_events {"source": "apache.access"}`, and every call failed validation ("source:
  Extra inputs are not permitted"): the gate message named a non-existent argument (defect
  D1). The model then chose ESCALATE (llama3.2:3b, 8) or the gate forced it (qwen3:1.7b, 4).
- positive_benign_evidence (6) and empty_results_covered (4) failures are model behaviour
  (no positive HIT cited; an error step cited) and are not changed.

## 2. Can the coverage requirement be met at all? (model-free, all 100 dev-sample alerts)

Whether some window lets `check_coverage` verify every required source for the alert's host,
for three windows. Before the fixes (hourly gaps for every source):

| required sources | alerts | 24h back | +/- 1 h | +/- 30 min |
|---|---:|---|---|---|
| apache.access | 5 | no | no | no |
| apache.access | 27 | no | no | yes |
| apache.access, apache.error | 11 | no | no | no |
| auditd.log | 2 | no | yes | yes |
| mail.syslog | 1 | no | no | no |
| mail.syslog | 5 | no | yes | yes |
| suricata.eve | 6 | no | yes | yes |
| suricata.eve | 20 | yes | yes | yes |
| system.auth | 7 | no | yes | yes |
| system.auth | 10 | yes | yes | yes |
| system.syslog | 1 | no | yes | yes |
| system.syslog | 5 | yes | yes | yes |

After the fixes (calibrated quiet tolerance, ADR 0023):

| required sources | alerts | 24h back | +/- 1 h | +/- 30 min |
|---|---:|---|---|---|
| apache.access | 32 | yes | yes | yes |
| apache.access, apache.error | 11 | yes | yes | yes |
| auditd.log | 2 | no | yes | yes |
| mail.syslog | 6 | yes | yes | yes |
| suricata.eve | 6 | no | yes | yes |
| suricata.eve | 20 | yes | yes | yes |
| system.auth | 7 | no | yes | yes |
| system.auth | 10 | yes | yes | yes |
| system.syslog | 1 | no | yes | yes |
| system.syslog | 5 | yes | yes | yes |

Before the fixes, 17 of 100 alerts (16 Apache, 1 mail) could not pass the coverage
requirement with any of the three windows, and all 43 Apache-group alerts failed with the
default 24 h window. Afterwards every alert passes with the +/- 1 h window that the
gate message now names. The remaining 24 h failures (16 alerts on continuous sources) are
alerts on the first recorded day: their 24 h look-back starts before recording began, and
that is correctly not verifiable.

## 3. Defects found and fixed

| id | defect | evidence | fix | where |
|---|---|---|---|---|
| D1 | gate message named a non-existent argument (`source=`) | 22 of 34 argument errors in v2 ledgers; every extra-round check failed | real syntax `sources=["..."]`, counted `source` -> `sources` repair | ADR 0022 |
| D2 | hourly gap rule applied to request-driven logs | quiet runs up to 19 to 24 h on dev hosts; coverage unsatisfiable for 17 alerts | calibrated per-source quiet tolerance | ADR 0023, `coverage_calibration.md` |
| D3 | half-open window check | models end the window at the alert time; `[start, end)` excludes it | a window reaching the alert counts; the message names start/end = alert -/+ 1 h | ADR 0023 |
| D4 | `enrich_entity` empty_no_coverage for IPs | 192.168.230.122 in E0b | HIT, `derived` (never benign evidence) | ADR 0022 |

Not changed (not defects): the four gate requirements, the checklist entries, the extra
round, and the rule that an address class or the absence of bad signs is not a benign
explanation. `config/checklists.yaml` is version 2 to mark that results under version 1 are
not comparable.

## 4. What this does and does not show

The pilots could not show whether the gate can dismiss benign alerts: for these alerts it
was impossible by construction. After the fixes it is possible; whether small models reach
a gated DISMISS on benign alerts (and how often they wrongly do on attacks) is measured by
the dev re-timing (Step 6) and the test run, not argued here. Regression tests:
`test_gate.py` (window ending at the alert, message syntax, derived evidence),
`test_coverage_quiet.py`, `test_normalize.py`, `test_tools.py`.
