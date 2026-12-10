# Latency profile (final build, Step 5)

Measured 2026-12-10 from the 50 run ledgers in `data/runs/` (2026-12-03 to 2026-12-06, dev
split only) with `uv run python scripts/latency_profile.py`. The script reads only ledgers:
no labels, no model and no SIEM. Times come from each entry's `latency_seconds` (model
turns) and from timestamp gaps between consecutive entries (tools; the ledger writes a
TOOL_CALL entry right after the tool returns, so the gap is an upper bound).

## Where the time goes ("before")

| spent before | seconds | share |
|---|---:|---:|
| model turn (answered) | 101,976 | 77.6 % |
| model turn (error) | 29,069 | 22.1 % |
| tool call | 344 | 0.3 % |
| decision, gate | 13 | 0.0 % |

The 29,069 s of failed model turns are two defects that are already fixed:

- 25 `ReadTimeout` turns (2026-12-03 to 05): a read timeout was retried 3 times while the
  server was still busy with the first request. Fixed by ADR 0017's addendum: read
  timeouts are not retried, and the request timeout is 1,800 s.
- 28 turns on 2026-12-05 failed with `SQLite objects created in a thread can only be used
  in that same thread` (response cache used from the runner's worker thread). Fixed in
  `SqliteResponseStore` (`check_same_thread=False` plus a lock); the runner retried them as
  attempt 2.

### Uncached model turns

| model, run date (UTC) | turns | mean s | p50 s | p95 s | p50 s per 1k prompt tokens |
|---|---:|---:|---:|---:|---:|
| llama3.2:3b, 2026-12-03 | 76 | 253.8 | 252.2 | 518.9 | 229.8 |
| llama3.2:3b, 2026-12-04 | 305 | 188.6 | 177.0 | 498.2 | 124.3 |
| llama3.2:3b, 2026-12-05 | 102 | 198.6 | 132.0 | 666.0 | 175.8 |
| llama3.2:3b, 2026-12-06 | 39 | 102.5 | 61.5 | 315.5 | 40.6 |
| qwen3:1.7b, 2026-12-05 | 79 | 129.4 | 53.7 | 601.6 | 16.0 |

On 2026-12-06 the machine had more free memory, and the per-token rate of llama3.2:3b was 3
to 6 times better than on the starved days. On a CPU, prompt evaluation should scale
roughly linearly with prompt tokens, so a rate that changes 6-fold between days on the same
model and prompts means the weights were being paged in from disk. Free RAM was 130 to
300 MB during the starved runs (`docs/notes/phase3_dev_timing.md`).

### Tool calls

| tool | calls | mean s | p50 s | p95 s |
|---|---:|---:|---:|---:|
| check_coverage | 278 | 0.9 | 0.2 | 4.0 |
| count_events | 30 | 0.2 | 0.0 | 1.3 |
| enrich_entity | 55 | 0.1 | 0.0 | 0.3 |
| entity_timeline | 28 | 0.5 | 0.1 | 1.7 |
| logon_timeline | 20 | 1.5 | 0.4 | 8.8 |
| related_alerts | 9 | 0.6 | 0.2 | 3.7 |
| search_events | 40 | 0.6 | 0.1 | 4.9 |

## Decisions

The planned optimisations were weighed against these numbers:

| Candidate | Expected gain | Decision |
|---|---|---|
| Pooled HTTP clients to OpenSearch and Ollama | under 0.3 % (all tool time) plus connection set-up per model turn, which is milliseconds against minutes | not done: no measurable gain, and it adds shared state to the worker threads |
| Per-alert tool-result cache | at most 0.3 % | not done for the same reason. The model-response cache (ADR 0013) already removes repeated model turns, and those are 99.7 % of the time |
| Smaller `num_ctx` | prompt evaluation is not slowed by unused context, and the KV cache for 8,192 tokens is small for 1.7b to 3b models. Prompts reach about 4,000 tokens after a few tool results | not changed. A smaller window would truncate long investigations and change decisions, which this step must not do |
| Free memory before every run | 3 to 6 times on model turns (2026-12-06 vs 12-04/05) | the only change that matters. `tb env doctor` (ADR 0024) refuses runs below 2.5 GB usable. `.wslconfig` caps the Docker VM at 3 GB |
| No retry of read timeouts; thread-safe cache | removes the 22.1 % spent in failed turns | already done (ADR 0017 addendum, cache fix) |

No code change was made in this step, so no decision can have changed.

## "After" numbers: pending

The "after" measurement is the Step 6 dev re-timing (E0 on fresh alerts with memory free).
It has **not run yet**. On 2026-12-10 `tb env doctor` reported 0.7 GB usable (2.5 GB
needed) and Ollama stopped. VS Code (about 2.1 GB) and the Docker VM (about 3 GB) were the
largest users. Run it, then re-run this profile:

```bash
uv run python -m triagebench env doctor              # must PASS
uv run python -m triagebench experiment estimate --spec experiments/e0_dev_timing.yaml
uv run python -m triagebench experiment run --spec experiments/e0_dev_timing.yaml
uv run python scripts/latency_profile.py > data/latency_after.md
```

The rows dated on the re-timing day are the "after" numbers. Acceptance: no
`forced_cause = budget` or `infrastructure` in the run (`tb report metrics` lists forced
causes).
