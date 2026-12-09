# Development environment

Captured 2026-12-02 by `Step 0` of Phase 1. Re-generate the tool section with `tb env check`.

## Hardware

| Item | Value |
|---|---|
| OS | Windows 11 Home Single Language 10.0.26200 (build 26200) |
| CPU | 13th Gen Intel Core i3-1305U, 5 cores / 6 threads |
| RAM | 7.7 GB total (about 1.1 GB free at capture time) |
| GPU | Intel UHD Graphics (integrated, shared memory); no NVIDIA GPU, `nvidia-smi` absent |
| VRAM | none dedicated (iGPU reports 2 GB shared) |
| Disk | C: 270 GB free |
| Docker VM | WSL2 backend, 3.94 GB memory, 6 CPUs |

## Tools

| Tool | Version | Status |
|---|---|---|
| docker | 29.10.1 | ok |
| docker compose | v5.8.1 | ok |
| git | 2.51.0.windows.2 | ok |
| python | 3.12.10 | ok |
| uv | 0.13.12 | ok |
| node | v24.11.0 | ok (>= 20) |
| npm | 11.6.1 | ok |
| ollama | 0.40.19 | ok, no models pulled yet |

No tool is missing.

## Consequences for the project

1. **OpenSearch sizing.** Docker gets 3.9 GB. OpenSearch runs with a 1 GB heap by default
   (`OPENSEARCH_HEAP=1g`); Dashboards is in an optional compose profile so it only uses
   memory when you need it. See [ADR 0004](adr/0004-opensearch-as-siem-store.md).
2. **Phase 2 model size (open question).** CPU-only inference with 7.7 GB of system RAM:
   - a 14B model at Q4 (about 9 GB) does not fit;
   - a 7-8B model at Q4 (about 5 GB) fits only with OpenSearch stopped or minimised;
   - 3-4B models fit alongside the lab stack.
   Expect a few tokens per second at most. Plan for this in Phase 2 (smaller models,
   a different machine for the 7-14B runs, or running OpenSearch and Ollama in turn).
3. **Datasets.** Use the `*_no-pcaps.zip` scenario archives of AIT-LDS V2.1 (0.5-1.3 GB
   each) rather than the full archives with packet captures (7-27 GB each).
   See [datasets.md](datasets.md).
4. **Smart App Control is on.** Windows blocks the unsigned native binaries of mypy,
   import-linter (grimp), coverage's C tracer and uv's `.exe` launchers. Quality gates run in
   the Linux `dev` compose service, and the CLI runs as `uv run python -m triagebench`. See
   [notes/windows-smart-app-control.md](notes/windows-smart-app-control.md). Turning Smart App
   Control off is a system setting we did not change.

## Memory configuration for timed runs (2026-12-09, ADR 0024)

Measured before: 0.7 GB free; Docker VM 3.94 GB (no `.wslconfig`); Chrome 1.45 GB,
VS Code 1.2 GB. Changes made (all user-level, reversible):

| Setting | Value | How to undo |
|---|---|---|
| `%UserProfile%\.wslconfig` | `[wsl2] memory=3GB`, `swap=2GB` (no earlier file existed) | delete the file, `wsl --shutdown`, restart Docker Desktop |
| user env `OLLAMA_MAX_LOADED_MODELS` | `1` | remove in "Edit environment variables for your account", restart Ollama |
| user env `OLLAMA_NUM_PARALLEL` | `1` | same |
| user env `OLLAMA_KEEP_ALIVE` | `30m` | same |

Apply: `wsl --shutdown`, then `docker desktop start`; quit Ollama from the tray and start
it from the Start menu (it reads user variables at start). After the change Docker reports
3.05 GB and OpenSearch is green.

Before any timed run:

```
uv run python -m triagebench env doctor
```

It checks available memory (>= 2.5 GB, counting already loaded models), the WSL cap,
OpenSearch health and Ollama (version, loaded models), and prints a fix for each failure.
`tb experiment run` refuses LLM and test runs while it fails (`--force` overrides). Close
browsers, chat and game clients before long runs.
