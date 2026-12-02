# Ground-truth labelling

Labels say whether an alert belongs to an attack. They exist only to score agents. They live
in SQLite at `data/ground_truth/labels.sqlite`, never in OpenSearch, and only the
data-building commands and (from Phase 3) the evaluation package may read them (ADR 0006,
ADR 0009).

## Methods

Each label row records its method version, so methods can be compared and revised without
overwriting each other.

### `ait-event-v1` (primary)

The dataset authors' per-alert `event_label`, published in `alerts_csv/alerts_csv.zip` of
their repository (pinned commit, see [notes/dataset_sources.md](notes/dataset_sources.md)).
The authors derived it by matching each alert's source log line to a labelled line in
AIT-LDSv2, and each Suricata alert to a labelled AIT-NDS netflow.

- `is_attack = event_label != "-"`; `attack_step = event_label` (for example `dnsteal`,
  `service_scans`, `wpscan`).
- The CSV has no alert ids. Its rows follow the alert files: every line of
  `<scenario>_wazuh.json` except lines containing "The average number" (the authors'
  `analyze.py` skips them; there are none in the eight published files), then every line of
  `<scenario>_aminer.json`. Each alert is joined to its row by (file, line).
- Every joined row is verified: the CSV `name` must equal the alert description (with the
  `Wazuh: ` prefix the authors add to non-Suricata Wazuh alerts), `ip` must equal the alert's
  agent IP, and `time` must equal the alert time within `labels.event_time_tolerance_seconds`
  (default 0). Any mismatch aborts the build with `IntegrityError`.
- Checked for all eight scenarios: 0 mismatches and 0 seconds of time drift.

### `ait-time-v1` (secondary, sensitivity analysis)

Computed by us from AIT-ADS `labels.csv`: an alert is an attack if its time falls in an
attack-phase window `[start, end)` of its scenario; `attack_step` is the phase name. It
reproduces the authors' `time_label` notion with half-open windows.

## How the methods differ (russellmitchell, all 45,544 alerts)

| | event: attack | event: benign |
|---|---:|---:|
| time: attack | 10,958 | 1,057 |
| time: benign | 4 | 33,525 |

The 1,057 time-only attacks are benign activity that happens to fall inside an attack window,
mostly the one-hour `dnsteal` window, where normal DNS alerts continue. Time windows
over-count attacks; event labels are precise but depend on the authors' matching.

For the 41,488 Wazuh alerts loaded into the SIEM (AMiner excluded, ADR 0005):
`ait-event-v1` gives 7,683 attack / 33,805 benign (18.5 %); `ait-time-v1` gives 8,537 /
32,951 (20.6 %). Of the event-labelled attacks, 7,639 are Wazuh rule alerts and 44 are
Suricata alerts. See [data_report.md](data_report.md).

Across scenarios the attack share under `ait-event-v1` varies widely: fox 88.8 %,
harrison 79.2 %, wheeler 69.4 %, wilson 68.3 %, santos 26.5 %, russellmitchell 18.5 %,
shaw 7.6 %, wardbeck 5.9 %. The high shares come from one step: the `dirb` web-directory
scan, which raises 405,855 (fox) to 423,708 (wilson) near-identical alerts. Evaluation should therefore report
per-scenario and macro-averaged metrics and not only pooled counts (Phase 3).

## Which alerts are labelled

`tb data labels build -s <scenario>` labels the alerts of the configured `alert_sources`
(ADR 0005; Wazuh, including Suricata-via-Wazuh, by default). The build checks that each
method returns exactly one label per alert. `tb data report` counts unlabelled alerts and
fails if any exist.

## Caveats

- The labels are only as good as the authors' matching. Alerts on attacker activity that
  was not itself labelled in the logs count as benign.
- Ground truth is used once outside evaluation: to stratify the dev sample by label
  (ADR 0007). The manifest stores alert ids only.
