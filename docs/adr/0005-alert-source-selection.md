# 0005. Wazuh alerts by default, AMiner behind a flag

Date: 2026-12-02. Status: accepted.

## Context

AIT-ADS has two files per scenario: `<scenario>_wazuh.json` (Wazuh rule alerts plus Suricata
alerts forwarded through Wazuh) and `<scenario>_aminer.json` (anomaly-detector alerts). For
russellmitchell these hold 41,488 and 4,056 alerts. Alert-Bench triaged Wazuh alerts through
a SIEM, which is what analysts see in practice.

## Decision

Load the Wazuh file by default. AMiner alerts are loaded only when
`datasets.ait.alert_sources` includes `aminer`. Both go through the same `AlertSource` port
and are distinguished by `Alert.source_system`. AMiner alerts get deterministic ids
(`aminer-<scenario>-<line number>`) because the files carry none.

## Consequences

Results are comparable with Alert-Bench by default, and adding AMiner needs no code change.
Data-report counts cover only the alert sources that were loaded.
