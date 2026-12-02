"""A tiny synthetic AIT tree, shaped like the real files documented in docs/notes (ADR 0008)."""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path

from triagebench.adapters.datasets.ait.config import AitConfig
from triagebench.adapters.datasets.ait.layout import AitLayout

SCENARIO = "lab"
MD5_ZERO = "0" * 32

INVENTORY = """\
web_1:
  hostname: web-1
  groups: [webserver]
  default_ipv4_address: 10.0.0.10
db_1:
  hostname: db-1
  groups: [database]
  default_ipv4_address: 10.0.0.20
attacker_0:
  groups: [attacker]
  default_ipv4_address: 10.9.9.9
inet_box:
  groups: [internet, attacker]
  default_ipv4_address: 10.9.9.8
"""


def wazuh_record(alert_id: str, at: str, description: str, ip: str = "10.0.0.10") -> str:
    return json.dumps(
        {
            "@timestamp": at,
            "id": alert_id,
            "agent": {"ip": ip, "name": "wazuh-client"},
            "rule": {"id": "5710", "level": 5, "description": description, "groups": ["sshd"]},
        }
    )


def aminer_record(epoch: int, ip: str = "10.0.0.20") -> str:
    return json.dumps(
        {
            "AnalysisComponent": {
                "AnalysisComponentIdentifier": 3,
                "AnalysisComponentType": "NewMatchPathDetector",
                "AnalysisComponentName": "AMiner: New event type.",
            },
            "LogData": {"DetectionTimestamp": [epoch - 5, epoch]},
            "AMiner": {"ID": ip},
        }
    )


# 2030-03-01T01:00:00Z == 1898557200
EPOCH = 1898557200
WAZUH_LINES = [
    wazuh_record("1.1", "2030-03-01T01:00:00.000000Z", "sshd: authentication failed"),
    wazuh_record("1.2", "2030-03-01T01:00:00.000000Z", "The average number of logs was exceeded"),
    "",
    wazuh_record("1.3", "2030-03-01T02:00:00.000000Z", "Suricata: Alert - ET SCAN", ip="10.5.5.5"),
]
AMINER_LINES = [aminer_record(EPOCH + 600)]
LABEL_ROWS = [
    "time,name,ip,host,short,time_label,event_label",
    f"{EPOCH},Wazuh: sshd: authentication failed,10.0.0.10,web-1,W,phase,service_scans",
    f"{EPOCH + 3600},Suricata: Alert - ET SCAN,10.5.5.5,?,S,false_positive,-",
    f"{EPOCH + 600},AMiner: New event type.,10.0.0.20,db-1,A,false_positive,-",
]
PHASES = (
    "scenario,attack,start,end\n"
    f"{SCENARIO},service_scans,{EPOCH - 60}.0,{EPOCH + 60}.0\n"
    "other,x,0,1\n"
)


@dataclass(frozen=True)
class AitTree:
    config: AitConfig
    layout: AitLayout


def config(**overrides: object) -> AitConfig:
    artifact = {"name": "x.zip", "size_bytes": 1, "md5": MD5_ZERO}
    raw: dict[str, object] = {
        "log_dataset": {"name": "SYNTH-LDS", "version": "2", "record_doi": "10.0/x"},
        "alert_dataset": {"name": "SYNTH-ADS", "version": "1", "record_doi": "10.0/y"},
        "alert_sources": ["wazuh"],
        "shared_artifacts": {
            "ait_ads": artifact | {"name": "ait_ads.zip"},
            "ait_ads_phase_labels": artifact | {"name": "labels.csv"},
            "ait_ads_alert_labels": artifact
            | {"name": "alerts_csv.zip", "url": "https://example.org/alerts_csv.zip"},
        },
        "scenarios": {
            SCENARIO: {
                "start": "2030-03-01T00:00:00Z",
                "end": "2030-03-03T00:00:00Z",
                "archive": artifact | {"name": f"{SCENARIO}_no-pcaps.zip"},
            }
        },
        "archive_url_template": "https://example.org/files/{name}/content",
        "excluded_hosts": ["attacker_0"],
        "excluded_log_globs": ["sm.log*", "journal/*"],
    }
    return AitConfig.model_validate(raw | overrides)


def labels_zip(path: Path, rows: list[str]) -> None:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(f"alerts_csv/{SCENARIO}_alerts.txt", "\n".join(rows) + "\n")
    path.write_bytes(buffer.getvalue())


def build_tree(root: Path) -> AitTree:
    layout = AitLayout(root)
    layout.ads_extracted_dir.mkdir(parents=True)
    layout.wazuh_alerts(SCENARIO).write_text("\n".join(WAZUH_LINES) + "\n", encoding="utf-8")
    layout.aminer_alerts(SCENARIO).write_text("\n".join(AMINER_LINES) + "\n", encoding="utf-8")
    labels_zip(layout.ads_dir / "alerts_csv.zip", LABEL_ROWS)
    (layout.ads_dir / "labels.csv").write_text(PHASES, encoding="utf-8")
    inventory = layout.servers_inventory(SCENARIO)
    inventory.parent.mkdir(parents=True)
    inventory.write_text(INVENTORY, encoding="utf-8")
    for host, files in {
        "web_1": {
            "auth.log": "a\r\nb\rc\n",
            "sm.log": "x\n",
            "journal/j": "x\n",
            "apache2/access.log": "x\n",
        },
        "db_1": {"syslog": "x\n"},
        "attacker_0": {"auth.log": "secret\n"},
    }.items():
        for name, text in files.items():
            path = layout.scenario_root(SCENARIO) / "gather" / host / "logs" / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(text.encode())
    return AitTree(config(), layout)
