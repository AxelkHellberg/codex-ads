from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from codex_ads.creative import BrandProfileError, build_campaign_brief, write_campaign_brief


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("profile, field", [
    (None, "profile"),
    ([], "profile"),
    ({}, "profile.brand_name"),
    ({"brand_name": None}, "profile.brand_name"),
    ({"brand_name": 123}, "profile.brand_name"),
    ({"brand_name": False}, "profile.brand_name"),
    ({"brand_name": ["Northstar"]}, "profile.brand_name"),
    ({"brand_name": ""}, "profile.brand_name"),
    ({"brand_name": " \t\n"}, "profile.brand_name"),
    ({"brand_name": "Northstar", "description": None}, "profile.description"),
    ({"brand_name": "Northstar", "description": 123}, "profile.description"),
    ({"brand_name": "Northstar", "description": False}, "profile.description"),
    ({"brand_name": "Northstar", "description": ["Clear outcomes"]}, "profile.description"),
    ({"brand_name": "Northstar", "description": {"text": "Clear outcomes"}}, "profile.description"),
])
def test_campaign_rejects_invalid_brand_metadata(profile, field: str) -> None:
    with pytest.raises(BrandProfileError, match=rf"^{field.replace('.', '[.]')} must be"):
        build_campaign_brief(profile)


@pytest.mark.parametrize("description", [None, "", " \t", "  Café products & clear outcomes  "])
def test_campaign_preserves_brand_text_and_optional_positioning(tmp_path: Path, description) -> None:
    profile = {"brand_name": " Café Northstar "}
    if description is not None:
        profile["description"] = description
    brief = build_campaign_brief(profile)
    assert brief["brand_name"] == profile["brand_name"]
    assert brief["positioning"] == profile.get("description", "")
    assert brief["concepts"][0]["headline"] == " Café Northstar  for acquisition"
    text = write_campaign_brief(tmp_path, brief).read_text()
    assert "# Campaign Brief:  Café Northstar \n" in text
    assert f"- Positioning: {profile.get('description', '')}\n" in text


def run_create(tmp_path: Path, profile: dict) -> subprocess.CompletedProcess[str]:
    path = tmp_path / "profile.json"
    path.write_text(json.dumps(profile))
    return subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "create", "--brand-profile", str(path),
         "--output-dir", str(tmp_path / "output")],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("profile, field", [
    ({"tone_keywords": ["clear"]}, "profile.brand_name"),
    ({"brand_name": None}, "profile.brand_name"),
    ({"brand_name": " \t"}, "profile.brand_name"),
    ({"brand_name": "Northstar", "description": None}, "profile.description"),
    ({"brand_name": "Northstar", "description": ["Clear outcomes"]}, "profile.description"),
])
@pytest.mark.parametrize("existing_output", [False, True])
def test_create_metadata_errors_do_not_write_briefs(tmp_path: Path, profile: dict, field: str, existing_output: bool) -> None:
    output = tmp_path / "output"
    target = output / "campaign-brief.md"
    if existing_output:
        output.mkdir()
        target.write_bytes(b"Previously reviewed campaign brief\n")
    result = run_create(tmp_path, profile)
    assert result.returncode == 2
    assert f"{field} must be" in result.stderr
    assert "Traceback" not in result.stderr
    if existing_output:
        assert target.read_bytes() == b"Previously reviewed campaign brief\n"
    else:
        assert not output.exists()


def test_create_keeps_valid_brand_metadata(tmp_path: Path) -> None:
    profile = {"brand_name": " Café Northstar ", "description": "  Clear outcomes & products  "}
    result = run_create(tmp_path, profile)
    assert result.returncode == 0, result.stderr
    text = (tmp_path / "output" / "campaign-brief.md").read_text()
    assert "# Campaign Brief:  Café Northstar \n" in text
    assert "- Positioning:   Clear outcomes & products  \n" in text
