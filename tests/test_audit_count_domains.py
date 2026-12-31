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


COUNTS = [
    ("meta", "distinct_creatives", "M03", 10),
    ("youtube", "native_format_count", "Y02", 4),
    ("linkedin", "audience_size", "L02", 150000),
    ("linkedin", "creative_angles", "L04", 4),
    ("tiktok", "safe_zone_violations", "T05", 0),
    ("apple", "tap_coverage_count", "A05", 3),
]


@pytest.mark.parametrize("platform,metric,rule_id,target", COUNTS)
@pytest.mark.parametrize("offset", [0.5, 1.5])
def test_fractional_counts_are_invalid_data(platform, metric, rule_id, target, offset):
    payload = {"metrics": {metric: target + offset}}
    original = copy.deepcopy(payload)

    result = audit_platform(platform, payload)
    finding = next(item for item in result["findings"] if item["id"] == rule_id)

    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert metric in finding["evidence"]
    assert "whole-number count" in finding["evidence"]
    assert math.isfinite(result["score"])
    assert payload == original


@pytest.mark.parametrize("platform,metric,rule_id,target", COUNTS)
@pytest.mark.parametrize("use_zero", [False, True])
def test_integral_float_counts_match_integer_counts(platform, metric, rule_id, target, use_zero):
    value = 0 if use_zero else target
    integer_result = audit_platform(platform, {"metrics": {metric: value}})
    float_result = audit_platform(platform, {"metrics": {metric: float(value)}})
    integer_finding = next(item for item in integer_result["findings"] if item["id"] == rule_id)
    float_finding = next(item for item in float_result["findings"] if item["id"] == rule_id)

    assert integer_finding["score"] in {20, 100}
    assert float_finding["score"] == integer_finding["score"]
    assert float_finding["status"] == integer_finding["status"]
    assert float_finding["evidence"] == f"{metric}={float(value)}"
    assert float_result["score"] == integer_result["score"]


@pytest.mark.parametrize(
    "platform,metric,rule_id,value,status,score",
    [
        ("google", "search_term_review_days", "G06", 7.5, "warning", 60),
        ("meta", "emq_score", "M02", 8.5, "pass", 100),
        ("youtube", "hook_seconds", "Y01", 2.5, "pass", 100),
        ("tiktok", "daily_budget_vs_cpa_multiple", "T04", 50.5, "pass", 100),
        ("microsoft", "google_import_review_days", "B02", 7.5, "warning", 60),
        ("microsoft", "partner_performance_review_days", "B04", 14.5, "warning", 60),
    ],
)
def test_fractional_non_count_scalars_keep_their_thresholds(platform, metric, rule_id, value, status, score):
    result = audit_platform(platform, {"metrics": {metric: value}})
    finding = next(item for item in result["findings"] if item["id"] == rule_id)

    assert finding["status"] == status
    assert finding["score"] == score
    assert finding["evidence"] == f"{metric}={value}"


@pytest.mark.parametrize("value", ["4.5", True, math.nan, math.inf, 10**400])
def test_count_type_validation_keeps_its_existing_diagnostic(value):
    result = audit_platform("youtube", {"metrics": {"native_format_count": value}})
    finding = next(item for item in result["findings"] if item["id"] == "Y02")

    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert "finite JSON number" in finding["evidence"]


@pytest.mark.parametrize(
    "command,platform,metric,rule_id,wrapped",
    [
        ("youtube", "youtube", "native_format_count", "Y02", False),
        ("tiktok", "tiktok", "safe_zone_violations", "T05", True),
        ("audit", "linkedin", "audience_size", "L02", True),
    ],
)
def test_installed_cli_reports_fractional_counts_as_invalid_data(tmp_path, command, platform, metric, rule_id, wrapped):
    value = 150000.5 if metric == "audience_size" else 4.5 if metric == "native_format_count" else 0.5
    platform_payload = {"budget": 100, "metrics": {metric: value}}
    portfolio = {"platforms": {platform: platform_payload}}
    source = tmp_path / "input.json"
    source.write_text(json.dumps(portfolio if wrapped else platform_payload), encoding="utf-8")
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
    expected = build_portfolio_audit(portfolio) if command == "audit" else audit_platform(platform, platform_payload)
    assert summary == expected
    assert math.isfinite(summary["score"])
    platform_result = summary["platforms"][0] if command == "audit" else summary
    finding = next(item for item in platform_result["findings"] if item["id"] == rule_id)
    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert "whole-number count" in finding["evidence"]
    assert source.read_bytes() == original
