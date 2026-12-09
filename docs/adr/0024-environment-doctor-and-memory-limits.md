# 0024. Environment doctor and memory limits

Date: 2026-12-09. Status: accepted (final build, Step 1).

## Context

E0 (`docs/notes/phase3_dev_timing.md`) ran with 130 to 300 MB of free RAM. Ollama's weights
were paged out on every call, latency rose three to ten times, and one `react` alert hit
its 1,800 s wall-time budget, which forces ESCALATE (`forced_cause = budget`). A forced
escalation can never be a false dismissal, so starvation makes strategies look safer than
they are. The Docker VM took 3.9 GB of the 7.7 GB because no `.wslconfig` capped it.

## Decision

- **WSL2 cap.** `%UserProfile%\.wslconfig` sets `[wsl2] memory=3GB` and `swap=2GB`.
  OpenSearch keeps its 1 GB heap (`docker-compose.yml`) and stays green under the cap
  (checked 2026-12-09 after `wsl --shutdown` and a Docker Desktop restart).
- **One model at a time.** User environment variables `OLLAMA_MAX_LOADED_MODELS=1`,
  `OLLAMA_NUM_PARALLEL=1`, `OLLAMA_KEEP_ALIVE=30m` (the run queue is grouped by model, so
  each model loads once and stays loaded between alerts).
- **`tb env doctor`** (`application/doctor.py`, probes in `adapters/system/doctor.py`):
  available memory plus memory already held by loaded models >= `doctor.min_available_gb`
  (2.5 GB: llama3.2:3b weights about 2.0 GB plus its KV cache), the WSL cap
  <= `doctor.max_wsl_memory_gb`, OpenSearch green or yellow, Ollama reachable with its
  version and loaded models (warning when more than one is loaded). Each failure prints a
  fix hint. Exit code 1 on failure.
- **Runner refusal.** Every LLM strategy has a wall-time budget, so every run that uses a
  configured chat model, and every test-sample run, is a timed run.
  `tb experiment run` diagnoses first and refuses (exit 2) on failure unless `--force`
  is given, which prints that timings are suspect. Model-free baselines are exempt.

## Consequences

- The doctor's thresholds are configuration (`config/default.yaml`, `TB_DOCTOR__*`).
- The doctor cannot close applications; it names the problem and the fix. Free memory
  remains the operator's responsibility on a shared laptop.
- Budget- and infrastructure-forced decisions are still possible (a background app can
  start mid-run); the metrics report them separately (ADR 0021 addendum, Step 2).
