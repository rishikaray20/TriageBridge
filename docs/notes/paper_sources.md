# Sources for the paper scaffold and the E6 write-up

Checked 2026-12-10 by reading the pages listed. Only entries marked verified go into
`paper/references.bib` as normal entries; the others are in the file as `TODO-VERIFY`
comments and must be checked before submission.

## Verified

| Key | Fact | Page read |
|---|---|---|
| `mcnemar1947` | Q. McNemar, "Note on the Sampling Error of the Difference Between Correlated Proportions or Percentages", Psychometrika 12(2), June 1947, pp. 153-157, doi 10.1007/BF02295996 | https://doi.org/10.1007/BF02295996 (Cambridge Core) |
| `qwen3` | "Qwen3 Technical Report", An Yang et al., arXiv:2505.09388, v1 14 May 2025 | https://arxiv.org/abs/2505.09388 |
| `llama3` | "The Llama 3 Herd of Models", Aaron Grattafiori et al., arXiv:2407.21783, v1 31 Jul 2024 | https://arxiv.org/abs/2407.21783 |
| `react`, `selfrefine`, `cove`, `selfconsistency` | see `strategy_sources.md` (arXiv pages, 2026-12-03) | arXiv |
| `landauer2023maintainable`, `landauer2021haveit`, `landauer2024ads` | citation text from the Zenodo dataset records, `docs/datasets.md` (2026-12-02) | Zenodo |
| SigmaHQ rules licence | "released under the Detection Rule License (DRL) 1.1" | https://github.com/SigmaHQ/sigma |
| pySigma | LGPL-2.1-only, latest release 2.4.0 (2026-12-05) | https://github.com/SigmaHQ/pySigma, https://pypi.org/project/pySigma/ |
| pySigma OpenSearch backend | `pysigma-backend-opensearch` 2.1.0 (2026-12-08), LGPL-3.0-only | https://github.com/SigmaHQ/pySigma-backend-opensearch, https://pypi.org/project/pysigma-backend-opensearch/ |
| OTRF Security-Datasets licence | the LICENSE file is MIT, (c) 2021 Open Threat Research Forge. The README also has a "License: GPL-3.0" heading linking elsewhere, so the page is inconsistent. Resolve this before redistributing anything | https://github.com/OTRF/Security-Datasets/blob/master/LICENSE |

## Not verified (TODO-VERIFY)

- Holm (1979), Scandinavian Journal of Statistics 6(2):65-70: JSTOR showed a bot
  challenge page.
- Efron (1979), Annals of Statistics 7(1):1-26, doi 10.1214/aos/1176344552: Project Euclid
  returned an empty page.
- That OTRF Security-Datasets was formerly called "Mordor", and its file formats: not
  stated on the pages read. Check https://securitydatasets.com before E6.
- Any related work on LLMs for SOC alert triage: none checked. The paper's related-work
  section is a TODO-VERIFY placeholder; no reference may be added without reading it.
