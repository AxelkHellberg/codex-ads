from __future__ import annotations

import copy
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from codex_ads.engine import PLATFORM_CONFIG, build_portfolio_audit


ROOT = Path(__file__).resolve().parents[1]
INVALID_PLATFORMS = [
    {"goolge": {}},
    {"google": {}, "goolge": {"budget": 100}},
    {"meta": {}, "linkedin-ads": {}, "bing": {}},
    {"Google": {}},
    {"": {}},
]


@pytest.mark.parametrize("platforms", INVALID_PLATFORMS)
def test_unknown_platform_names_are_rejected_without_mutating_input(platforms: dict) -> None:
    payload = {"platforms": platforms}
    original = copy.deepcopy(payload)

    with pytest.raises(ValueError, match="unsupported platform") as error:
        build_portfolio_audit(payload)

    message = str(error.value)
    for name in set(platforms) - set(PLATFORM_CONFIG):
        assert repr(name) in message
    for name in PLATFORM_CONFIG:
        assert name in message
    assert payload == original


@pytest.mark.parametrize("platforms", INVALID_PLATFORMS)
def test_audit_cli_rejects_unknown_names_before_writing_reports(tmp_path: Path, platforms: dict) -> None:
    source = tmp_path / "portfolio.json"
    source.write_text(json.dumps({"platforms": platforms}), encoding="utf-8")
    output = tmp_path / "reports"

    result = subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "audit", "--input", str(source), "--output-dir", str(output)],
        cwd=tmp_path,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        text=True,
        capture_output=True,
        timeout=30,
    )

    assert result.returncode == 2
    assert "unsupported platform" in result.stderr
    assert "Traceback" not in result.stderr
    assert not output.exists()


def test_every_supported_platform_is_retained_in_a_portfolio() -> None:
    platforms = {name: {"budget": 100, "metrics": {}} for name in PLATFORM_CONFIG}
    summary = build_portfolio_audit({"platforms": platforms})

    assert [result["platform"] for result in summary["platforms"]] == list(PLATFORM_CONFIG)
    assert summary["monthly_budget"] == len(PLATFORM_CONFIG) * 100


@pytest.mark.parametrize("payload", [{}, {"platforms": {}}])
def test_empty_portfolios_keep_the_existing_insufficient_data_result(payload: dict) -> None:
    summary = build_portfolio_audit(payload)

    assert summary["platforms"] == []
    assert summary["score"] == 0
    assert "No platform payloads" in summary["notes"][0]
