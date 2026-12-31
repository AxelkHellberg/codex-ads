from __future__ import annotations

import copy
import json
import math
import os
from pathlib import Path
import subprocess
import sys

import pytest

from codex_ads.engine import audit_platform, build_portfolio_audit


SCALARS = [
    ("google", "search_term_review_days", "G06", 8, "warning", 60),
    ("meta", "emq_score", "M02", 8, "pass", 100),
    ("meta", "distinct_creatives", "M03", 10, "pass", 100),
    ("youtube", "hook_seconds", "Y01", 4, "warning", 60),
    ("youtube", "native_format_count", "Y02", 4, "pass", 100),
    ("linkedin", "audience_size", "L02", 150000, "pass", 100),
    ("linkedin", "creative_angles", "L04", 4, "pass", 100),
    ("tiktok", "daily_budget_vs_cpa_multiple", "T04", 50, "pass", 100),
    ("tiktok", "safe_zone_violations", "T05", 1, "warning", 60),
    ("microsoft", "google_import_review_days", "B02", 8, "warning", 60),
    ("microsoft", "partner_performance_review_days", "B04", 15, "warning", 60),
    ("apple", "tap_coverage_count", "A05", 3, "pass", 100),
]


@pytest.mark.parametrize("platform,metric,rule_id,valid,status,score", SCALARS)
@pytest.mark.parametrize("value", [-1, -0.5])
def test_negative_scalar_metrics_are_invalid_data(platform, metric, rule_id, valid, status, score, value):
    payload = {"metrics": {metric: value}}
    original = copy.deepcopy(payload)

    result = audit_platform(platform, payload)
    finding = next(item for item in result["findings"] if item["id"] == rule_id)

    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert metric in finding["evidence"]
    assert "nonnegative" in finding["evidence"]
    assert math.isfinite(result["score"])
    assert payload == original


@pytest.mark.parametrize("platform,metric,rule_id,valid,status,score", SCALARS)
def test_valid_scalar_thresholds_are_unchanged(platform, metric, rule_id, valid, status, score):
    finding = next(
        item for item in audit_platform(platform, {"metrics": {metric: valid}})["findings"]
        if item["id"] == rule_id
    )

    assert finding["status"] == status
    assert finding["score"] == score
    assert finding["evidence"] == f"{metric}={valid}"


@pytest.mark.parametrize("platform,metric,rule_id,valid,status,score", SCALARS)
def test_zero_scalar_metrics_are_valid(platform, metric, rule_id, valid, status, score):
    finding = next(
        item for item in audit_platform(platform, {"metrics": {metric: 0}})["findings"]
        if item["id"] == rule_id
    )

    assert finding["status"] == ("pass" if rule_id in {"G06", "Y01", "T05", "B02", "B04"} else "fail")
    assert finding["score"] == (100 if finding["status"] == "pass" else 20)
    assert finding["evidence"] == f"{metric}=0"


@pytest.mark.parametrize(
    "command,platform,metric,rule_id,wrapped",
    [
        ("google", "google", "search_term_review_days", "G06", False),
        ("youtube", "youtube", "hook_seconds", "Y01", True),
        ("tiktok", "tiktok", "safe_zone_violations", "T05", False),
        ("audit", "microsoft", "partner_performance_review_days", "B04", True),
    ],
)
def test_installed_cli_reports_negative_scalars_as_warnings(tmp_path, command, platform, metric, rule_id, wrapped):
    platform_payload = {"budget": 100, "metrics": {metric: -1}}
    portfolio = {"platforms": {platform: platform_payload}}
    payload = portfolio if wrapped else platform_payload
    source = tmp_path / "input.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    original = source.read_bytes()
    output = tmp_path / "reports"
    entry_point = Path(sys.executable).with_name("codex-ads.exe" if os.name == "nt" else "codex-ads")

    result = subprocess.run(
        [str(entry_point), command, "--input", str(source), "--output-dir", str(output)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert result.returncode == 0, result.stderr
    assert "Traceback" not in result.stderr
    target = output / ("ads-audit-summary.json" if command == "audit" else f"{platform}-audit.json")
    summary = json.loads(target.read_text(encoding="utf-8"))
    assert summary == (build_portfolio_audit(portfolio) if command == "audit" else audit_platform(platform, platform_payload))
    platform_result = summary["platforms"][0] if command == "audit" else summary
    finding = next(item for item in platform_result["findings"] if item["id"] == rule_id)
    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert "nonnegative" in finding["evidence"]
    assert source.read_bytes() == original
