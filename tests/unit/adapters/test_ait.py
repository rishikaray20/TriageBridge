from __future__ import annotations

import hashlib
import io
import zipfile
from pathlib import Path

import httpx
import pytest

from tests.fakes import RecordingProgress
from tests.unit.adapters.ait_fixture import (
    EPOCH,
    LABEL_ROWS,
    SCENARIO,
    AitTree,
    build_tree,
    config,
    labels_zip,
)
from triagebench.adapters.datasets.ait.alerts import AitAminerAlertSource, AitWazuhAlertSource
from triagebench.adapters.datasets.ait.catalog import AitScenarioCatalog
from triagebench.adapters.datasets.ait.config import load_ait_config
from triagebench.adapters.datasets.ait.layout import AitLayout
from triagebench.adapters.datasets.ait.log_files import AitLogFileSource
from triagebench.adapters.datasets.ait.parsers import ait_parser_table
from triagebench.adapters.datasets.ait.provider import AitDatasetProvider, md5_of
from triagebench.adapters.ground_truth.ait_labels import AitEventLabelProvider, AitTimeLabelProvider
from triagebench.application.parsing import ParserRegistry
from triagebench.domain.alert import Alert, SourceSystem
from triagebench.domain.errors import (
    ConfigurationError,
    ExternalServiceError,
    IntegrityError,
    NotFoundError,
)
from triagebench.domain.scenario import Scenario
from triagebench.domain.telemetry import EventDataset

pytestmark = pytest.mark.unit


@pytest.fixture
def tree(tmp_path: Path) -> AitTree:
    return build_tree(tmp_path)


@pytest.fixture
def lab(tree: AitTree) -> Scenario:
    return AitScenarioCatalog(tree.config, tree.layout).get(SCENARIO)


def all_alerts(tree: AitTree, lab: Scenario) -> list[Alert]:
    wazuh = AitWazuhAlertSource(tree.config, tree.layout).iter_alerts(lab)
    aminer = AitAminerAlertSource(tree.config, tree.layout).iter_alerts(lab)
    return [*wazuh, *aminer]


class TestConfig:
    def test_load_and_lookup(self, tmp_path: Path) -> None:
        path = tmp_path / "ait.yaml"
        path.write_text(config().model_dump_json(), encoding="utf-8")
        loaded = load_ait_config(path)
        assert loaded.window_bounds(SCENARIO)[0].year == 2030
        with pytest.raises(ConfigurationError, match="unknown scenario"):
            loaded.scenario("nope")

    def test_invalid_and_missing(self, tmp_path: Path) -> None:
        path = tmp_path / "bad.yaml"
        path.write_text("log_dataset: 3\n", encoding="utf-8")
        with pytest.raises(ConfigurationError, match="invalid"):
            load_ait_config(path)
        with pytest.raises(ConfigurationError, match="cannot read"):
            load_ait_config(tmp_path / "missing.yaml")

    def test_real_config_is_valid(self) -> None:
        real = load_ait_config(Path("config/datasets/ait.yaml"))
        assert len(real.scenarios) == 8
        assert "attacker_0" in real.excluded_hosts


class TestCatalog:
    def test_attackers_are_dropped(self, lab: Scenario) -> None:
        assert [h.name for h in lab.hosts] == ["db_1", "web_1"]
        assert lab.host_by_ip("10.9.9.9") is None

    def test_not_unpacked_has_no_hosts(self, tree: AitTree) -> None:
        tree.layout.servers_inventory(SCENARIO).unlink()
        assert AitScenarioCatalog(tree.config, tree.layout).get(SCENARIO).hosts == ()
        assert AitScenarioCatalog(tree.config, tree.layout).names() == (SCENARIO,)

    def test_bad_inventory(self, tree: AitTree) -> None:
        tree.layout.servers_inventory(SCENARIO).write_text("- a list\n", encoding="utf-8")
        with pytest.raises(IntegrityError):
            AitScenarioCatalog(tree.config, tree.layout).get(SCENARIO)


class TestAlertSources:
    def test_wazuh_and_suricata(self, tree: AitTree, lab: Scenario) -> None:
        alerts = list(AitWazuhAlertSource(tree.config, tree.layout).iter_alerts(lab))
        assert [a.id for a in alerts] == ["1.1", "1.2", "1.3"]
        assert alerts[0].host.name == "web_1"
        assert alerts[2].source_system is SourceSystem.SURICATA
        assert alerts[2].host.name == "unresolved-10.5.5.5"
        assert alerts[2].provenance.line_number == 4

    def test_aminer(self, tree: AitTree, lab: Scenario) -> None:
        (alert,) = AitAminerAlertSource(tree.config, tree.layout).iter_alerts(lab)
        assert alert.id == f"aminer-{SCENARIO}-1"
        assert int(alert.timestamp.timestamp()) == EPOCH + 600
        assert alert.host.name == "db_1"
        assert alert.severity_level is None

    def test_missing_file_and_bad_record(self, tree: AitTree, lab: Scenario) -> None:
        tree.layout.wazuh_alerts(SCENARIO).write_text(
            '{"rule": 1, "agent": {}}\n', encoding="utf-8"
        )
        with pytest.raises(IntegrityError):
            list(AitWazuhAlertSource(tree.config, tree.layout).iter_alerts(lab))
        tree.layout.aminer_alerts(SCENARIO).unlink()
        with pytest.raises(NotFoundError):
            list(AitAminerAlertSource(tree.config, tree.layout).iter_alerts(lab))


class TestEventLabels:
    def provider(self, tree: AitTree, tolerance: int = 0) -> AitEventLabelProvider:
        return AitEventLabelProvider(
            tree.layout.ads_dir / "alerts_csv.zip",
            tree.layout.ads_extracted_dir,
            "authors",
            tolerance,
        )

    def test_join_skips_average_lines_and_verifies(self, tree: AitTree, lab: Scenario) -> None:
        alerts = [a for a in all_alerts(tree, lab) if a.id != "1.2"]
        labels = {lab_.alert_id: lab_ for lab_ in self.provider(tree).labels_for(lab, alerts)}
        assert labels["1.1"].is_attack
        assert labels["1.1"].attack_step == "service_scans"
        assert not labels["1.3"].is_attack
        assert not labels[f"aminer-{SCENARIO}-1"].is_attack

    def test_skipped_alert_has_no_row(self, tree: AitTree, lab: Scenario) -> None:
        with pytest.raises(IntegrityError, match="no label row"):
            list(self.provider(tree).labels_for(lab, all_alerts(tree, lab)))

    def test_mismatch_is_detected(self, tree: AitTree, lab: Scenario) -> None:
        rows = [*LABEL_ROWS]
        rows[1] = rows[1].replace(str(EPOCH), str(EPOCH + 5))
        labels_zip(tree.layout.ads_dir / "alerts_csv.zip", rows)
        alerts = all_alerts(tree, lab)[:1]
        with pytest.raises(IntegrityError, match="drift 5s"):
            list(self.provider(tree).labels_for(lab, alerts))
        assert len(list(self.provider(tree, tolerance=5).labels_for(lab, alerts))) == 1

    def test_missing_inputs(self, tree: AitTree, lab: Scenario) -> None:
        tree.layout.aminer_alerts(SCENARIO).unlink()
        with pytest.raises(NotFoundError):
            list(self.provider(tree).labels_for(lab, []))
        (tree.layout.ads_dir / "alerts_csv.zip").unlink()
        with pytest.raises(NotFoundError):
            list(self.provider(tree).labels_for(lab, []))


class TestTimeLabels:
    def test_phase_windows(self, tree: AitTree, lab: Scenario) -> None:
        provider = AitTimeLabelProvider(tree.layout.ads_dir / "labels.csv", "phases")
        labels = {x.alert_id: x for x in provider.labels_for(lab, all_alerts(tree, lab))}
        assert labels["1.1"].attack_step == "service_scans"
        assert not labels["1.3"].is_attack
        assert provider.method_version == "ait-time-v1"

    def test_missing_and_empty(self, tree: AitTree, lab: Scenario) -> None:
        path = tree.layout.ads_dir / "labels.csv"
        path.write_text("scenario,attack,start,end\n", encoding="utf-8")
        with pytest.raises(IntegrityError, match="no attack phases"):
            list(AitTimeLabelProvider(path, "p").labels_for(lab, []))
        path.unlink()
        with pytest.raises(NotFoundError):
            list(AitTimeLabelProvider(path, "p").labels_for(lab, []))


class TestLogFiles:
    def test_lists_monitored_hosts_without_excluded_globs(
        self, tree: AitTree, lab: Scenario
    ) -> None:
        files = [
            f.relative_path for f in AitLogFileSource(tree.config, tree.layout).list_log_files(lab)
        ]
        assert files == [
            "gather/db_1/logs/syslog",
            "gather/web_1/logs/apache2/access.log",
            "gather/web_1/logs/auth.log",
        ]

    def test_reads_numbered_lines(self, tree: AitTree, lab: Scenario) -> None:
        source = AitLogFileSource(tree.config, tree.layout)
        auth = next(f for f in source.list_log_files(lab) if f.relative_path.endswith("auth.log"))
        assert list(source.read_lines(lab, auth)) == [(1, "a"), (2, "b\rc")]

    def test_not_unpacked(self, tree: AitTree, lab: Scenario) -> None:
        source = AitLogFileSource(tree.config, AitLayout(tree.layout.raw_dir / "elsewhere"))
        with pytest.raises(NotFoundError):
            list(source.list_log_files(lab))


def test_parser_table_resolves_known_paths() -> None:
    registry = ParserRegistry()
    for pattern, parser in ait_parser_table():
        registry.register(pattern, parser)
    expected = {
        "apache2/intranet-access.log.1": EventDataset.APACHE_ACCESS,
        "audit/audit.log": EventDataset.AUDITD,
        "suricata/eve.json.2": EventDataset.SURICATA_EVE,
        "auth.log": EventDataset.AUTH,
        "exim4/mainlog": EventDataset.EXIM_MAIN,
        "syslog.1": EventDataset.SYSLOG,
    }
    for path, dataset in expected.items():
        resolved = registry.resolve(path)
        assert resolved is not None
        assert resolved.dataset is dataset


def zip_bytes(members: dict[str, str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, text in members.items():
            archive.writestr(name, text)
    return buffer.getvalue()


class TestProvider:
    def setup(
        self, tmp_path: Path, payloads: dict[str, bytes], handler: httpx.MockTransport | None = None
    ) -> tuple[AitDatasetProvider, list[httpx.Request]]:
        seen: list[httpx.Request] = []

        def respond(request: httpx.Request) -> httpx.Response:
            seen.append(request)
            name = next(n for n in payloads if n in request.url.path)
            body = payloads[name]
            if "range" in request.headers:
                start = int(request.headers["range"].removeprefix("bytes=").rstrip("-"))
                return httpx.Response(206, content=body[start:])
            return httpx.Response(200, content=body)

        def artifact(name: str) -> dict[str, object]:
            body = payloads[name]
            return {
                "name": name,
                "size_bytes": len(body),
                "md5": hashlib.md5(body, usedforsecurity=False).hexdigest(),
            }

        cfg = config(
            shared_artifacts={
                "ait_ads": artifact("ait_ads.zip"),
                "ait_ads_phase_labels": artifact("labels.csv"),
                "ait_ads_alert_labels": artifact("alerts_csv.zip"),
            },
            scenarios={
                SCENARIO: {
                    "start": "2030-03-01T00:00:00Z",
                    "end": "2030-03-03T00:00:00Z",
                    "archive": artifact(f"{SCENARIO}_no-pcaps.zip"),
                }
            },
        )
        client = httpx.Client(transport=handler or httpx.MockTransport(respond))
        return AitDatasetProvider(cfg, AitLayout(tmp_path), client, RecordingProgress()), seen

    def payloads(self) -> dict[str, bytes]:
        return {
            "ait_ads.zip": zip_bytes(
                {
                    f"{SCENARIO}_wazuh.json": "{}\n",
                    f"{SCENARIO}_aminer.json": "",
                    "other_wazuh.json": "",
                }
            ),
            "labels.csv": b"scenario,attack,start,end\n",
            "alerts_csv.zip": zip_bytes({"alerts_csv/x.txt": ""}),
            f"{SCENARIO}_no-pcaps.zip": zip_bytes({"gather/web_1/logs/auth.log": "x\n"}),
        }

    def test_fetch_verifies_unpacks_and_is_idempotent(self, tmp_path: Path) -> None:
        provider, seen = self.setup(tmp_path, self.payloads())
        artifacts = provider.artifacts_for(SCENARIO)
        assert sum(provider.missing_bytes(a) for a in artifacts) == sum(
            len(b) for b in self.payloads().values()
        )
        reports = provider.fetch(SCENARIO)
        assert all(r.verified and not r.skipped for r in reports)
        layout = AitLayout(tmp_path)
        assert layout.wazuh_alerts(SCENARIO).exists()
        assert not (layout.ads_extracted_dir / "other_wazuh.json").exists()
        assert (layout.scenario_root(SCENARIO) / "gather/web_1/logs/auth.log").exists()
        again = provider.fetch(SCENARIO)
        assert all(r.skipped for r in again)
        assert len(seen) == 4

    def test_resumes_partial_download(self, tmp_path: Path) -> None:
        payloads = self.payloads()
        provider, seen = self.setup(tmp_path, payloads)
        partial = tmp_path / "ait_ads" / "labels.csv"
        partial.parent.mkdir(parents=True)
        partial.write_bytes(payloads["labels.csv"][:5])
        provider.fetch(SCENARIO)
        assert any(r.headers.get("range") == "bytes=5-" for r in seen)
        assert (
            md5_of(partial)
            == hashlib.md5(payloads["labels.csv"], usedforsecurity=False).hexdigest()
        )

    def test_checksum_mismatch_deletes_file(self, tmp_path: Path) -> None:
        payloads = self.payloads()
        provider, _ = self.setup(tmp_path, payloads)
        tampered = dict(payloads)
        tampered["ait_ads.zip"] = b"X" * len(payloads["ait_ads.zip"])
        provider._client = httpx.Client(
            transport=httpx.MockTransport(
                lambda _: httpx.Response(200, content=tampered["ait_ads.zip"])
            )
        )
        with pytest.raises(IntegrityError, match="MD5"):
            provider.fetch(SCENARIO)
        assert not (tmp_path / "ait_ads" / "ait_ads.zip").exists()

    def test_http_errors(self, tmp_path: Path) -> None:
        provider, _ = self.setup(
            tmp_path, self.payloads(), httpx.MockTransport(lambda _: httpx.Response(404))
        )
        with pytest.raises(ExternalServiceError, match="404"):
            provider.fetch(SCENARIO)

        def boom(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        provider, _ = self.setup(tmp_path, self.payloads(), httpx.MockTransport(boom))
        with pytest.raises(ExternalServiceError, match="offline"):
            provider.fetch(SCENARIO)

    def test_zip_slip_is_refused(self, tmp_path: Path) -> None:
        payloads = self.payloads()
        payloads[f"{SCENARIO}_no-pcaps.zip"] = zip_bytes({"../../escape.txt": "x"})
        provider, _ = self.setup(tmp_path, payloads)
        with pytest.raises(IntegrityError, match="escapes"):
            provider.fetch(SCENARIO)
        assert not (tmp_path.parent / "escape.txt").exists()
