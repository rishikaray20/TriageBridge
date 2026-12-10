# Releasing and archiving on Zenodo

## Release checklist

1. All gates green: `docker compose --profile dev run --rm dev scripts/gates.sh`,
   `bash scripts/gates.sh security` (natively on Windows), and the web checks
   (`cd web && npm run typecheck && npm run lint && npm run format:check && npm run coverage`).
2. Versions agree: `pyproject.toml`, `src/triagebench/__init__.py`, `web/package.json`,
   `CITATION.cff` (`version`, `date-released`); then `uv lock`.
3. `CHANGELOG.md` has a dated section for the version.
4. `uv run python -m triagebench report build --all` and commit the regenerated `results/`.
5. Commit, then tag: `git tag -a v0.9.0 -m "TriageBench-Local v0.9.0"` and
   `git push origin main --tags`.

## Zenodo archive (owner action; needs the owner's accounts)

Zenodo's GitHub integration archives a GitHub *release*, not a bare tag, and mints a DOI
for each one. The steps follow Zenodo's GitHub guide. Check them against the current page,
https://help.zenodo.org/docs/github/, before doing them:

1. Sign in to https://zenodo.org with GitHub, open *Account > GitHub*, and switch the
   repository on.
2. On GitHub, create a release from tag `v0.9.0`, with the CHANGELOG section as notes.
3. Zenodo archives the release and shows a DOI badge. Zenodo reads `CITATION.cff` (or a
   `.zenodo.json`, which takes precedence) for the metadata. Check the authors there: the
   file currently says "TriageBench-Local contributors", and the owner should replace that
   with real names and ORCIDs before the release.
4. Add the DOI to `README.md`, `CITATION.cff` (`doi:`) and the paper's availability
   section in a follow-up commit.

What the archive contains: the code, configs, prompts, experiment specs, `results/`
(metrics, reports, `dashboard.json`), docs and the paper scaffold. It contains no
datasets, labels, ledgers or the DuckDB store: `data/` is git-ignored. The datasets keep
their licences and are downloaded by `tb data download`.
