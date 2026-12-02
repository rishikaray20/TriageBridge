"""Where AIT files live on disk under `data/raw/`."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True, slots=True)
class AitLayout:
    """Paths of downloaded and unpacked AIT artifacts.

    ```
    <raw>/ait_ads/ait_ads.zip, labels.csv, alerts_csv.zip
    <raw>/ait_ads/extracted/<scenario>_wazuh.json, <scenario>_aminer.json
    <raw>/ait_ldsv2/<scenario>_no-pcaps.zip
    <raw>/ait_ldsv2/<scenario>/gather/..., processing/config/servers.yaml, ...
    ```
    """

    raw_dir: Path

    @property
    def ads_dir(self) -> Path:
        """Directory of the AIT-ADS artifacts."""
        return self.raw_dir / "ait_ads"

    @property
    def ads_extracted_dir(self) -> Path:
        """Directory of the unpacked AIT-ADS alert files."""
        return self.ads_dir / "extracted"

    @property
    def lds_dir(self) -> Path:
        """Directory of the AIT-LDSv2 archives and unpacked scenarios."""
        return self.raw_dir / "ait_ldsv2"

    def scenario_root(self, scenario: str) -> Path:
        """Root of one unpacked AIT-LDSv2 scenario."""
        return self.lds_dir / scenario

    def wazuh_alerts(self, scenario: str) -> Path:
        """The scenario's Wazuh (and Suricata) alert file."""
        return self.ads_extracted_dir / f"{scenario}_wazuh.json"

    def aminer_alerts(self, scenario: str) -> Path:
        """The scenario's AMiner alert file."""
        return self.ads_extracted_dir / f"{scenario}_aminer.json"

    def servers_inventory(self, scenario: str) -> Path:
        """The scenario's host inventory (`processing/config/servers.yaml`)."""
        return self.scenario_root(scenario) / "processing" / "config" / "servers.yaml"

    def unpacked_marker(self, archive_name: str) -> Path:
        """Marker file written after an archive was fully unpacked."""
        return self.raw_dir / ".unpacked" / f"{archive_name}.done"
