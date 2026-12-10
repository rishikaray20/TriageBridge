# Container hardening, secret scan and dependency audit (verified 2026-12-09)

Final build, Step 4. Everything below was checked on this machine on the date above; the
commands are given so the facts can be rechecked.

## Image digests

Pinned as `name:tag@sha256:<index digest>` in `docker-compose.yml`, `docker/dev.Dockerfile`
and `.github/workflows/ci.yml`. With both a tag and a digest Docker pulls by digest; the
tag stays for readers. The digests are OCI image *index* digests (multi-arch), so the same
pin works on amd64 CI runners and on this laptop.

| Image | Index digest | Checked with |
|---|---|---|
| `opensearchproject/opensearch:3.10.0` | `sha256:02d6d6e40c820ae08233b60540aa5d3d9364d64e2dc724e38d6c8c794879b2a0` | `docker buildx imagetools inspect` (registry) and `docker image ls --digests` (local pull): equal |
| `opensearchproject/opensearch-dashboards:3.10.0` | `sha256:90e839fc7fb3ac80fbe87b0a08fe378ed9b7cb52fcbafa08840915f2b152bcf1` | `docker buildx imagetools inspect` |
| `astral/uv:0.13.8-python3.12-trixie-slim` | `sha256:ee8a8854267a3bd09ac0364420803fb74a069068b5fb279a2cf1df664f7273db` | registry and local pull: equal |

`docker buildx imagetools inspect <ref>` printed `MediaType: application/vnd.oci.image.index.v1+json`
and the digest for each. To update a pin, run the same command on the new tag and replace
both tag and digest.

## Users and ports

- OpenSearch and OpenSearch Dashboards: the image config sets `User: 1000`
  (`docker buildx imagetools inspect <ref> --format '{{json .Image}}'`, `config.User`);
  `docker exec triagebench-opensearch id` printed `uid=1000(opensearch)`.
- Dev/gates image: was root. `docker/dev.Dockerfile` now creates `dev` (uid 1000) and ends
  with `USER dev`; the uv cache moved to `/home/dev/.cache/uv`. The named volumes
  `dev-venv` and `uv-cache` had been created root-owned, so they were removed once
  (`docker volume rm triagebench_dev-venv triagebench_uv-cache`; both are rebuildable
  caches) and recreated from the image with `dev` ownership.
- Every published port is bound to `127.0.0.1` (`docker-compose.yml`). The OpenSearch
  security plugin stays disabled: the lab is single-user and local (ADR 0004).

## Secret scan: detect-secrets 1.5.0

Chosen over gitleaks because gitleaks is a native Go binary, and Smart App Control blocks
unsigned native binaries on this host (`docs/notes/windows-smart-app-control.md`);
detect-secrets is pure Python and runs natively and in the container. Version from `uv.lock`
(PyPI). Native use goes through `python -m detect_secrets` because the `.exe` shim is
blocked too (`os error 4551`).

- `.secrets.baseline` was generated natively (`python -m detect_secrets scan
  --exclude-files '^results.'`, which matches `results/` and `results\`) and its file
  names rewritten with `/`, so the same baseline works on Windows and on Linux CI.
  In the dev container the scan blocked indefinitely in a 9p read of the Windows bind
  mount (kernel wait channel `p9_client_rpc`, reproduced twice, the second time with no
  sleep in between), so locally `scripts/gates.sh security` runs natively from Git Bash
  (16 s); it needs only `uv` and `python -m`. CI runs it on native Linux.
- Check that the gate bites: a scratch file holding a made-up AWS access key made
  `python -m detect_secrets.pre_commit_hook --baseline .secrets.baseline <file>` print
  "Potential secrets about to be committed" and exit 1.
- All 16 findings were reviewed and marked `is_secret: false`: MD5 checksums of the
  dataset archives (`config/datasets/ait.yaml`), Ollama model digests
  (`docs/notes/ollama_api.md`, `tests/unit/adapters/llm_fixtures.py`), the *name* of an
  environment variable (`openai_compatible_api_key_env` in `config/default.yaml`) and the
  synthetic key used by the redaction test.
- `results/` is excluded: config and experiment ids there are hex content hashes.
- Gate: `detect_secrets.pre_commit_hook --baseline .secrets.baseline` over `git ls-files`;
  a finding not in the baseline fails.

## Dependency audit: pip-audit 2.10.1

- Input is the exact lock: `uv export --frozen --no-emit-project --format
  requirements-txt` (with hashes), audited with `--disable-pip --require-hashes --strict`,
  so pip-audit resolves nothing itself.
- Result on 2026-12-09: `No known vulnerabilities found`.
- pip-audit sends package names and versions to its vulnerability service (PyPI by
  default). No project data, alerts or results leave the machine; this is the only
  network use of the gates. It runs in `scripts/gates.sh security`, not in the default
  static gate, so offline work is not blocked.
- `npm audit --audit-level=moderate` runs in the same gate once `web/package-lock.json`
  exists (Step 8).
