from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from codex_ads.engine import PLATFORM_CONFIG, audit_platform, build_portfolio_audit


UNASSESSED = {"google": ["ads"], "tiktok": ["performance"]}


def passing_payload(name: str) -> dict:
    return {"metrics": {rule.metric: rule.target for rule in PLATFORM_CONFIG[name]["rules"]}}


@pytest.mark.parametrize("name", PLATFORM_CONFIG)
def test_passing_rules_receive_full_assessed_score(name: str) -> None:
    result = audit_platform(name, passing_payload(name))

    assert all(finding["status"] == "pass" for finding in result["findings"])
    assert result["score"] == 100
    assert result["grade"] == "A"
    assert result["unassessed_categories"] == UNASSESSED.get(name, [])
    assessed = {rule.category for rule in PLATFORM_CONFIG[name]["rules"]}
    assert result["category_breakdown"] == {category: 100 for category in assessed}


@pytest.mark.parametrize("name", PLATFORM_CONFIG)
def test_missing_metrics_keep_warning_scores_without_phantom_categories(name: str) -> None:
    result = audit_platform(name, {})

    assert result["score"] == 45
    assert result["grade"] == "D"
    assert all(finding["status"] == "warning" for finding in result["findings"])
    assert all(finding["score"] == 45 for finding in result["findings"])
    assert set(result["category_breakdown"].values()) == {45}
    assert result["unassessed_categories"] == UNASSESSED.get(name, [])


@pytest.mark.parametrize(
    ("name", "overrides", "score", "grade"),
    [
        ("google", {"enhanced_conversions_enabled": False, "wasted_spend_pct": 0.5}, 67.9, "C"),
        ("tiktok", {"native_tiktok_ratio": 0, "daily_budget_vs_cpa_multiple": 0, "safe_zone_violations": 3}, 55.6, "D"),
    ],
)
def test_mixed_findings_keep_relative_category_weights(name: str, overrides: dict, score: float, grade: str) -> None:
    payload = passing_payload(name)
    payload["metrics"].update(overrides)

    result = audit_platform(name, payload)

    assert result["score"] == score
    assert result["grade"] == grade


def test_portfolio_weights_the_assessed_platform_scores() -> None:
    google = passing_payload("google")
    google["metrics"]["enhanced_conversions_enabled"] = False
    google["metrics"]["wasted_spend_pct"] = 0.5
    google["budget"] = 300
    tiktok = passing_payload("tiktok")
    tiktok["budget"] = 100

    result = build_portfolio_audit({"platforms": {"google": google, "tiktok": tiktok}})

    assert result["score"] == 75.9
    assert result["grade"] == "B"
    assert [item["budget_share"] for item in result["platforms"]] == [0.75, 0.25]


def run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    executable = Path(sys.executable).parent / "codex-ads"
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    return subprocess.run([str(executable), *args], cwd=cwd, env=env, capture_output=True, text=True, check=True, timeout=30)


@pytest.mark.parametrize("name", PLATFORM_CONFIG)
def test_installed_platform_command_discloses_unassessed_categories(tmp_path: Path, name: str) -> None:
    source = tmp_path / "input.json"
    source.write_text(json.dumps(passing_payload(name)), encoding="utf-8")
    output = tmp_path / "output"

    run_cli(tmp_path, name, "--input", str(source), "--output-dir", str(output))
    result = json.loads((output / f"{name}-audit.json").read_text(encoding="utf-8"))

    assert result["score"] == 100
    assert result["unassessed_categories"] == UNASSESSED.get(name, [])
    assert not set(result["category_breakdown"]) & set(UNASSESSED.get(name, []))


def test_installed_audit_and_pdf_reports_disclose_coverage(tmp_path: Path) -> None:
    source = tmp_path / "input.json"
    source.write_text(json.dumps({"platforms": {name: passing_payload(name) for name in ("google", "tiktok", "meta")}}), encoding="utf-8")
    output = tmp_path / "output"

    run_cli(tmp_path, "audit", "--input", str(source), "--output-dir", str(output))
    summary = output / "ads-audit-summary.json"
    result = json.loads(summary.read_text(encoding="utf-8"))
    assert result["score"] == 100
    markdown = (output / "ADS-AUDIT-REPORT.md").read_text(encoding="utf-8")
    assert "Not assessed (no rules): `ads`" in markdown
    assert "Not assessed (no rules): `performance`" in markdown
    assert markdown.count("Not assessed (no rules)") == 2
    assert '"ads": 50.0' not in markdown
    assert '"performance": 50.0' not in markdown

    run_cli(tmp_path, "report", "--summary", str(summary), "--output-dir", str(output))
    assert (output / "ADS-REPORT.pdf").read_bytes().startswith(b"%PDF-")
    pdftotext = shutil.which("pdftotext")
    if pdftotext:
        subprocess.run([pdftotext, str(output / "ADS-REPORT.pdf"), str(output / "report.txt")], check=True, capture_output=True, timeout=30)
        text = (output / "report.txt").read_text(encoding="utf-8")
        assert "Not assessed (no rules): ads" in text
        assert "Not assessed (no rules): performance" in text
        assert text.count("Not assessed (no rules)") == 2
