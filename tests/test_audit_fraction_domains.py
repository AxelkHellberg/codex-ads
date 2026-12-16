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


ROOT = Path(__file__).resolve().parents[1]
FRACTIONS = [
    ("google", "wasted_spend_pct", "G03", "max"),
    ("meta", "fatigue_index", "M04", "max"),
    ("meta", "learning_limited_pct", "M05", "max"),
    ("meta", "audience_overlap_pct", "M06", "max"),
    ("youtube", "video_completion_rate", "Y03", "min"),
    ("linkedin", "form_completion_rate", "L03", "min"),
    ("linkedin", "campaigns_under_min_budget_pct", "L05", "max"),
    ("tiktok", "native_tiktok_ratio", "T01", "min"),
    ("microsoft", "rsa_asset_coverage_pct", "B05", "min"),
    ("apple", "cpp_coverage_pct", "A02", "min"),
    ("apple", "search_match_broad_pct", "A04", "max"),
]


@pytest.mark.parametrize("platform,metric,rule_id,evaluator", FRACTIONS)
@pytest.mark.parametrize("value", [-0.1, 1.1])
def test_out_of_range_fractions_are_actionable_warnings(platform, metric, rule_id, evaluator, value):
    payload = {"metrics": {metric: value}}
    original = copy.deepcopy(payload)

    result = audit_platform(platform, payload)
    finding = next(item for item in result["findings"] if item["id"] == rule_id)

    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert metric in finding["evidence"]
    assert "between 0 and 1" in finding["evidence"]
    assert payload == original


@pytest.mark.parametrize("platform,metric,rule_id,evaluator", FRACTIONS)
@pytest.mark.parametrize("value", [0, 1, 0.0, 1.0])
def test_fraction_boundaries_keep_their_threshold_results(platform, metric, rule_id, evaluator, value):
    result = audit_platform(platform, {"metrics": {metric: value}})
    finding = next(item for item in result["findings"] if item["id"] == rule_id)
    passing = (value == 0) if evaluator == "max" else (value == 1)

    assert finding["status"] == ("pass" if passing else "fail")
    assert finding["score"] == (100 if passing else 20)
    assert finding["evidence"] == f"{metric}={value}"


@pytest.mark.parametrize(
    "platform,metric,rule_id,value,status,score",
    [
        ("google", "search_term_review_days", "G06", 30, "fail", 20),
        ("meta", "emq_score", "M02", 8, "pass", 100),
        ("meta", "distinct_creatives", "M03", 10, "pass", 100),
        ("youtube", "hook_seconds", "Y01", 3, "pass", 100),
        ("tiktok", "daily_budget_vs_cpa_multiple", "T04", 50, "pass", 100),
    ],
)
def test_scalar_metrics_are_not_treated_as_fractions(platform, metric, rule_id, value, status, score):
    finding = next(
        item for item in audit_platform(platform, {"metrics": {metric: value}})["findings"]
        if item["id"] == rule_id
    )
    assert finding["status"] == status
    assert finding["score"] == score


def test_valid_fraction_thresholds_keep_existing_scores():
    result = audit_platform("google", {"metrics": {"wasted_spend_pct": 0.08}})
    finding = next(item for item in result["findings"] if item["id"] == "G03")
    assert finding["status"] == "warning"
    assert finding["score"] == 60
    assert finding["evidence"] == "wasted_spend_pct=0.08"


@pytest.mark.parametrize("command,shape", [("google", "direct"), ("tiktok", "wrapped"), ("audit", "portfolio")])
@pytest.mark.parametrize("value", [-0.1, 1.1])
def test_cli_outputs_fraction_warnings_without_aborting_the_audit(tmp_path, command, shape, value):
    platform = "google" if command in {"google", "audit"} else "tiktok"
    metric = "wasted_spend_pct" if platform == "google" else "native_tiktok_ratio"
    rule_id = "G03" if platform == "google" else "T01"
    platform_payload = {"budget": 100, "metrics": {metric: value}}
    portfolio = {"platforms": {platform: platform_payload}}
    payload = platform_payload if shape == "direct" else portfolio
    source = tmp_path / "input.json"
    source.write_text(json.dumps(payload), encoding="utf-8")
    output = tmp_path / "reports"

    completed = subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", command, "--input", str(source), "--output-dir", str(output)],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr
    assert "Traceback" not in completed.stderr
    target = output / ("ads-audit-summary.json" if command == "audit" else f"{platform}-audit.json")
    data = json.loads(target.read_text(encoding="utf-8"))
    expected = build_portfolio_audit(portfolio) if command == "audit" else audit_platform(platform, platform_payload)
    assert data == expected
    result = data["platforms"][0] if command == "audit" else data
    finding = next(item for item in result["findings"] if item["id"] == rule_id)
    assert finding["status"] == "warning"
    assert finding["score"] == 45
    assert "between 0 and 1" in finding["evidence"]
    assert any(item["id"] == rule_id for item in result["quick_wins"])
    assert math.isfinite(data["score"])
    assert json.loads(source.read_text(encoding="utf-8")) == payload
