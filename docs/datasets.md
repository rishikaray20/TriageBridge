# Datasets

TriageBench-Local uses two public datasets from the AIT Austrian Institute of Technology.
Neither is redistributed here; `tb data download` fetches them from the original sources and
verifies their MD5 checksums. Details of every verified source are in
[notes/dataset_sources.md](notes/dataset_sources.md); file formats in
[notes/dataset_formats.md](notes/dataset_formats.md).

| Dataset | Role | Version used | DOI | Licence |
|---|---|---|---|---|
| AIT Log Data Set V2 (AIT-LDSv2) | telemetry (raw logs) | V2.1, `*_no-pcaps.zip` | 10.5281/zenodo.19483937 (concept 10.5281/zenodo.5789063) | CC BY-NC-SA 4.0 |
| AIT Alert Data Set (AIT-ADS) | alerts (Wazuh, Suricata via Wazuh, AMiner) and attack phases | 1 | 10.5281/zenodo.8263181 | CC BY 4.0 |
| Per-alert labels (`alerts_csv.zip`) | ground truth | commit `5459b57` of ait-aecid/alert-data-set | - | GPL-3.0 |

The non-commercial licence of AIT-LDSv2 applies to anything derived from its logs, including
the OpenSearch indices built here.

## Scenarios

Eight simulated enterprise networks, each attacked once by a multi-step attack (scans,
web exploitation, password cracking, privilege escalation, DNS exfiltration). Windows are UTC.

| Scenario | Window | no-pcaps archive | Wazuh alerts | AMiner alerts | Split |
|---|---|---:|---:|---:|---|
| russellmitchell | 2022-01-21 to 2022-01-25 | 522 MB | 41,488 | 4,056 | dev (dev sample) |
| fox | 2022-01-15 to 2022-01-20 | 689 MB | 462,523 | 10,581 | dev |
| harrison | 2022-02-04 to 2022-02-09 | 668 MB | 583,754 | 10,194 | dev |
| santos | 2022-01-14 to 2022-01-18 | 577 MB | 126,513 | 4,266 | dev |
| shaw | 2022-01-25 to 2022-01-31 | 1,319 MB | 68,539 | 2,243 | test |
| wardbeck | 2022-01-19 to 2022-01-24 | 818 MB | 88,204 | 3,053 | test |
| wheeler | 2022-01-26 to 2022-01-31 | 768 MB | 603,939 | 12,222 | test |
| wilson | 2022-02-03 to 2022-02-09 | 1,084 MB | 625,303 | 8,943 | test |

All eight archives are downloaded and MD5-verified (about 6.5 GB in total), and all
2,600,263 Wazuh alerts are loaded into `alerts-<scenario>` and labelled. Telemetry is
ingested for russellmitchell only (1,429,798 events); the other scenarios need
`tb data ingest -s <scenario> --no-alerts` (about two hours each on the Phase 1 laptop)
before agents can run on them (ADR 0011).

## Commands

```
uv run python -m triagebench data download -s russellmitchell    # ~0.62 GB with shared files
uv run python -m triagebench data ingest -s russellmitchell      # telemetry + alerts
uv run python -m triagebench data labels build -s russellmitchell
uv run python -m triagebench data report
```

Downloads above 10 GB in one run need `--allow-large`. Downloads resume after interruption;
ingestion resumes per file (`--restart` starts over).

## Citation

The dataset records ask users to cite these publications (text copied from the Zenodo
records on 2026-12-02):

- M. Landauer, F. Skopik, M. Frank, W. Hotwagner, M. Wurzenberger, and A. Rauber.
  "Maintainable Log Datasets for Evaluation of Intrusion Detection Systems". IEEE
  Transactions on Dependable and Secure Computing, vol. 20, no. 4, pp. 3466-3482,
  doi: 10.1109/TDSC.2022.3201582. (AIT-LDSv2 and AIT-ADS)
- M. Landauer, F. Skopik, M. Wurzenberger, W. Hotwagner and A. Rauber. "Have it Your Way:
  Generating Customized Log Datasets With a Model-Driven Simulation Testbed". IEEE
  Transactions on Reliability, vol. 70, no. 1, pp. 402-415, March 2021,
  doi: 10.1109/TR.2020.3031317. (AIT-LDSv2)
- Landauer, M., Skopik, F., Wurzenberger, M. (2024): "Introducing a New Alert Data Set for
  Multi-Step Attack Analysis". Proceedings of the 17th Cyber Security Experimentation and
  Test Workshop. (AIT-ADS)
