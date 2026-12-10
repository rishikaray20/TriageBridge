"""`tb experiment test-sample`: build the pre-registered test sample once (ADR 0019).

Reads test-split labels through the label-aware builder in `evaluation`, so it refuses to
run without `--confirm-test`. The defaults are the sizes in `docs/preregistration.md`
section 6; the file is written once and never replaced.
"""

from __future__ import annotations

from typing import Annotated

import typer

from triagebench.evaluation.test_sample import TestSampleRequest
from triagebench.interfaces.cli.common import fail, ok, open_container

EXIT_REFUSED = 2
SAMPLE_NAME = "test_sample_v1"


def build_test_sample(
    confirm_test: Annotated[
        bool, typer.Option("--confirm-test", help="Allow reading test-split labels.")
    ] = False,
    attacks: Annotated[int, typer.Option(help="Attack alerts per test scenario (A).")] = 10,
    benign: Annotated[int, typer.Option(help="Benign alerts per test scenario (B).")] = 5,
    cap: Annotated[int, typer.Option(help="At most this many per (rule id, label) (K).")] = 3,
    seed: Annotated[int, typer.Option(help="Sampling seed.")] = 20261205,
    label_method: Annotated[str, typer.Option(help="Primary label method.")] = "ait-event-v1",
) -> None:
    """Draw the stratified test sample and write config/test_sample.json once."""
    if not confirm_test:
        typer.secho(
            "refused: building the test sample reads test-split labels; it needs the owner's "
            "approval of docs/preregistration.md and --confirm-test",
            fg=typer.colors.RED,
            err=True,
        )
        raise typer.Exit(code=EXIT_REFUSED)
    with open_container() as container:
        request = TestSampleRequest(
            SAMPLE_NAME, container.test_scenarios(), label_method, attacks, benign, cap, seed
        )
        sample = container.test_sample_builder().build(request)
        for short in sample.shortfalls:
            kind = "attack" if short.is_attack else "benign"
            typer.echo(f"shortfall: {short.scenario} {kind} {short.drawn}/{short.requested}")
        if not sample.alerts:
            fail("the test sample is empty")
        digest = container.alert_sets().write_test_sample(sample.to_document())
        ok(f"test sample: {len(sample.alerts)} alerts, sha256 {digest}")
