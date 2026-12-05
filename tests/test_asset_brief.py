from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from codex_ads.creative import build_campaign_brief, generate_asset_prompts


ROOT = Path(__file__).resolve().parents[1]
PROFILE = {
    "brand_name": "Example",
    "tone_keywords": ["clear"],
    "color_palette": ["#ffffff", "#000000", "#eeeeee"],
}


@pytest.mark.parametrize("brief", [None, [], "proof", 1])
def test_generation_requires_brief_object(tmp_path: Path, brief: object) -> None:
    output = tmp_path / "output"
    with pytest.raises(ValueError, match="brief must be a JSON object"):
        generate_asset_prompts(output, PROFILE, brief)
    assert not output.exists()


@pytest.mark.parametrize(
    "brief",
    [
        {},
        {"angles": None},
        {"angles": []},
        {"angles": "proof"},
        {"angles": {"0": "proof"}},
        {"angles": [123]},
        {"angles": [False]},
        {"angles": [None]},
        {"angles": [""]},
        {"angles": [" \t\n"]},
        {"angles": ["proof", 123]},
    ],
)
def test_invalid_angles_fail_before_output(tmp_path: Path, brief: dict) -> None:
    output = tmp_path / "output"
    with pytest.raises(ValueError, match=r"brief\.angles must be a nonempty list of nonempty strings"):
        generate_asset_prompts(output, PROFILE, brief)
    assert not output.exists()


@pytest.mark.parametrize("placeholder", [True, False])
@pytest.mark.parametrize(
    "angles, expected",
    [
        (["Proof with café & customer results"], ["Proof with café & customer results"] * 4),
        (["  proof  ", "clarity"], ["  proof  ", "clarity", "  proof  ", "clarity"]),
        (["proof", "clarity", "speed"], ["proof", "clarity", "speed", "proof"]),
        (["proof", "clarity", "speed", "value"], ["proof", "clarity", "speed", "value"]),
        (["proof", "clarity", "speed", "value", "fifth"], ["proof", "clarity", "speed", "value"]),
    ],
)
def test_angles_follow_asset_order(
    tmp_path: Path, placeholder: bool, angles: list[str], expected: list[str]
) -> None:
    original_angles = list(angles)
    result = generate_asset_prompts(
        tmp_path, PROFILE, {"angles": angles}, placeholder=placeholder
    )
    manifest = json.loads(result["manifest"].read_text())
    assets = manifest["assets"]
    assert [(asset["name"], asset["width"], asset["height"]) for asset in assets] == [
        ("google-square", 1200, 1200),
        ("meta-reel", 1080, 1920),
        ("linkedin-feed", 1200, 1200),
        ("tiktok-video-cover", 1080, 1920),
    ]
    for asset, angle in zip(assets, expected):
        assert asset["prompt"] == (
            "Create a paid media asset for Example with tone clear "
            f"and angle {angle}."
        )
        assert ("placeholder_path" in asset) is placeholder
        if placeholder:
            assert asset["placeholder_path"] == f"{asset['name']}.svg"
    markdown = result["prompts"].read_text()
    assert [line for line in markdown.splitlines() if line.startswith("Create ")] == [
        asset["prompt"] for asset in assets
    ]
    assert len(list(result["asset_dir"].glob("*.svg"))) == (4 if placeholder else 0)
    assert angles == original_angles


@pytest.mark.parametrize("themes", [[], ["proof", "clarity", "speed", "value"]])
def test_campaign_brief_angles_reach_asset_prompts(tmp_path: Path, themes: list[str]) -> None:
    profile = {**PROFILE, "headline_themes": themes}
    brief = build_campaign_brief(profile)
    result = generate_asset_prompts(tmp_path, profile, brief)
    assets = json.loads(result["manifest"].read_text())["assets"]
    expected = themes or ["proof", "clarity", "speed", "proof"]
    assert [asset["prompt"].rsplit("angle ", 1)[1] for asset in assets] == [
        f"{angle}." for angle in expected
    ]


def run_generate(tmp_path: Path, brief: object) -> subprocess.CompletedProcess:
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(PROFILE))
    brief_path = tmp_path / "brief.json"
    brief_path.write_text(json.dumps(brief))
    return subprocess.run(
        [
            sys.executable, "-m", "codex_ads.cli", "generate",
            "--brand-profile", str(profile_path), "--brief-json", str(brief_path),
            "--output-dir", str(tmp_path / "output"),
        ],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize("brief", [{"angles": "proof"}, {"angles": []}, []])
def test_cli_rejects_malformed_json_brief_without_assets(tmp_path: Path, brief: object) -> None:
    result = run_generate(tmp_path, brief)
    assert result.returncode != 0
    assert "ValueError: brief" in result.stderr
    assert not (tmp_path / "output").exists()


def test_cli_generates_assets_from_valid_json_brief(tmp_path: Path) -> None:
    result = run_generate(tmp_path, {"angles": ["full customer proof", "clarity"]})
    assert result.returncode == 0, result.stderr
    paths = json.loads(result.stdout)
    manifest = json.loads(Path(paths["manifest"]).read_text())
    assert len(manifest["assets"]) == 4
    assert [asset["prompt"].rsplit("angle ", 1)[1] for asset in manifest["assets"]] == [
        "full customer proof.", "clarity.", "full customer proof.", "clarity."
    ]
