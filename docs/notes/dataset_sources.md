# Verified dataset sources

Verified 2026-12-02. Every URL, size and checksum in `config/datasets/ait.yaml` comes from the
sources below, and every downloaded file was checked against its MD5.

## AIT Log Data Set V2 (AIT-LDSv2): telemetry

- Zenodo record 19483937 (V2.1), concept DOI 10.5281/zenodo.5789063. Checked through the
  Zenodo REST API: `GET https://zenodo.org/api/records/19483937` (file names, sizes, MD5s)
  and the record description (simulation windows per scenario).
- V2.1 holds the same per-scenario archives as V2.0 (record 5789064) and adds
  `<scenario>_no-pcaps.zip` variants without packet captures. We use the no-pcaps archives
  (ADR 0003). The eight no-pcaps archives total about 6.4 GB; the full archives with pcaps are
  7-27 GB each.
- Licence: CC BY-NC-SA 4.0 (non-commercial, share-alike). Data is never redistributed by this
  repository; `tb data download` fetches it from Zenodo.
- Download URL form: `https://zenodo.org/api/records/19483937/files/<name>/content`. The
  endpoint honours HTTP `Range` requests (it answered `206 Partial Content`), which is what
  makes downloads resumable.

## AIT Alert Data Set (AIT-ADS): alerts and attack phases

- Zenodo record 8263181, DOI 10.5281/zenodo.8263181. Licence: CC BY 4.0.
- `ait_ads.zip` (96,202,946 bytes, MD5 `43db6b1f0996e0024befd617706c50e9`) holds
  `<scenario>_wazuh.json` and `<scenario>_aminer.json` for the eight scenarios.
- `labels.csv` (3,703 bytes, MD5 `60ff33796c77fd2136c4d1a4bc841bd9`): attack phases per
  scenario as `scenario,attack,start,end` with epoch-second bounds.

## Per-alert labels from the dataset authors

- `alerts_csv/alerts_csv.zip` in the authors' repository `ait-aecid/alert-data-set`
  (GPL-3.0), pinned to commit `5459b57d1cc3ad359172c851104f4e6ed5d595d0`; 3,429,496 bytes,
  MD5 `288b6650d569c290fb6609a68d866a4d`. Fetched from `raw.githubusercontent.com` at that
  commit, so the content cannot change under us.
- One `alerts_csv/<scenario>_alerts.txt` per scenario with columns
  `time,name,ip,host,short,time_label,event_label`. See [../labelling.md](../labelling.md).

## Downloaded in Phase 1

| Artifact | Size | MD5 verified |
|---|---:|---|
| ait_ads.zip | 96.2 MB | yes |
| labels.csv | 3.7 kB | yes |
| alerts_csv.zip | 3.4 MB | yes |
| russellmitchell_no-pcaps.zip | 522.1 MB (7.25 GB unpacked) | yes |

Total downloaded: about 0.62 GB, well inside the 10 GB budget.
