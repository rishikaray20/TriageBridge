# Phase 2 dev-sample runs (n = 20, llama3.2:3b)

Run 2026-12-03T16:09Z to 2026-12-05T01:58Z with `scripts/run_dev_sample.sh 20 llama3.2:3b`
(log: `data/runs/dev_sample_n20.log`). Dev split only (russellmitchell); the test split was
not touched. Every ledger passed `tb ledger verify`. **No accuracy figures here**: Phase 2
measures whether the pipeline runs and how the agents behave, not how well they triage.

Machine: CPU only, 7.7 GB RAM, `num_ctx` 8192, request timeout 600 s, 3 retries. The
Ollama runner held about 8.3 GB of private memory, so the machine swapped heavily until
other apps were closed (2026-12-04 ~03:00Z); per-alert times before that are inflated.

## Results per strategy

| Strategy | Dismiss / Escalate | Forced (reason) | Parse failures | Mean tool steps | Mean tokens (prompt + completion) | Mean s / alert |
|---|---|---|---:|---:|---:|---:|
| escalate_all | 0 / 20 | 0 | 0 | 0 | 0 | ~0 |
| severity_threshold (k = 5) | 7 / 13 | 0 | 0 | 0 | 0 | ~0 |
| gbdt_classifier | 13 / 7 | 0 | 0 | 0 | 0 | 0.04 |
| direct_prompt | 20 / 0 | 0 | 0 | 0 | 371 + 41 | 50 |
| react | 12 / 8 | 3 (timeout) | 0 | 1.0 | 5,264 + 177 | 1,382 |
| evidence_sufficient | 0 / 20 | 9 (7 gate, 2 timeout) | 0 | 2.7 | 11,041 + 317 | 1,181 |
| evidence_sufficient_challenger | 0 / 20 | 9 (7 gate, 2 timeout) | 0 | 2.7 | 11,041 + 317 | 281 * |
| self_refine | 1 / 19 | 0 | 0 | 1.0 | 7,612 + 392 | 276 * |
| cove | 1 / 19 | 0 | 0 | 1.0 | 8,677 + 411 | 486 * |
| self_consistency (N = 3) | 10 / 10 | 5 (timeout) | 0 | 2.95 | 14,608 + 521 | 2,422 |

\* Partly replayed from the response cache (identical opening turns): challenger 106 of 111
model turns cached, self_refine 56 of 100, cove 60 of 120. Times are not comparable across
rows.

## Failure modes seen in the ledgers

1. **The host name is copied with its IP.** `prompts/common/alert.v1.j2` renders
   `host: inet-firewall (172.19.128.1)`, and the model passes that whole string as the
   `host` argument. Such calls match no host, so `check_coverage` returns
   EMPTY_NO_COVERAGE. Most of the 13 EMPTY_NO_COVERAGE results among react's 23 tool calls
   had this form; the rest omitted `host` and asked for all 11 sources. This is a prompt
   defect, not a data gap.
2. **Malformed tool arguments.** Lists sent as JSON strings (`"sources": "[\"mail.syslog\"]"`),
   invented source names (`system.apache.access`, `ssh.d`, rule-group names as sources),
   wrong field names for `enrich_entity` (`id`/`type` instead of `entity`). These become
   ERROR results (react 7 of 23 calls; evidence_sufficient 34 of 58; self_consistency 28 of 61).
3. **Shallow investigation.** react, self_refine and cove make about one tool call
   (almost always `check_coverage`, often with all 11 sources) and then decide. No LLM run
   ever obtained a HIT from a positive-evidence tool.
4. **Dismissal without evidence.** direct_prompt dismissed 20 of 20 and react 12 of 20,
   mostly after a single failed or empty coverage check. This is the failure the paper is about.
5. **The gate held.** evidence_sufficient tried to dismiss 13 alerts; the gate refused all 13
   (unmet: coverage 13/13 first round, positive evidence, cited errors, checklist). After the
   extra round 6 switched to escalate themselves and 7 were forced. Because no dismissal ever
   passed the gate, **the challenger never ran**, so that ablation is untested on real data.
6. **Infrastructure timeouts.** 10 forced ESCALATEs (react 3, evidence_sufficient 2,
   challenger 2 replayed, self_consistency 5) were 600 s read timeouts under memory pressure,
   not model behaviour.
7. **Loop detection works.** Repeated identical calls were skipped (`loop_detected`).
8. **Parse failures: none.** Ollama's `format` schema kept every final answer valid JSON.

## Suggested changes (not applied; for owner review)

Prompts (each needs a new template version and regenerated golden files):

- `common/alert.v2`: put `host` and `host_ip` on separate lines so the host is usable verbatim.
- `react/system.v2`: say that list arguments are JSON arrays, not strings; list the valid
  source names; suggest calling `check_coverage` without `sources` to use the host's defaults.
- Add a one-line example for `enrich_entity` (`{"entity": "..."}`).

Code (changes the tool contract; needs a decision):

- Lenient argument coercion at the tool edge: parse a JSON-encoded string where a list is
  expected, and strip a trailing ` (ip)` from `host`; record every coercion in the ledger.
  This helps small models but measures less of their raw tool-use ability.
- Record infrastructure timeouts as their own outcome category (or re-run them) so they are
  not mixed with gate-forced escalations in Phase 3.

Checklist and gate (`config/checklists.yaml` v1, `application/strategies/gate.py`):

- Keep the gate as is for now: it stopped every unsupported dismissal. Re-measure after the
  prompt fixes before loosening anything.
- Open question: authentication groups require both `enrich_entity` and `logon_timeline`.
  If, after the fixes, the gate still never passes, consider "one of" for these checks
  (a new checklist `version`).
