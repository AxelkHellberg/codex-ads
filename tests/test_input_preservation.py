from __future__ import annotations

import json
import os
import sys
from pathlib import Path

import pytest

from codex_ads.cli import main


PROFILE = {"brand_name": "Example", "tone_keywords": ["clear"], "color_palette": ["#123456"]}
PORTFOLIO = {"platforms": {"google": {"budget": 100, "metrics": {}}}}


def snapshot(root: Path) -> dict[str, bytes]:
    return {str(path.relative_to(root)): path.read_bytes() for path in root.rglob("*") if path.is_file()}


@pytest.mark.parametrize(
    ("command", "option", "filename", "content"),
    [
        ("audit", "--input", "ads-audit-summary.json", json.dumps(PORTFOLIO)),
        ("audit", "--input", "ADS-AUDIT-REPORT.md", json.dumps(PORTFOLIO)),
        ("audit", "--input", "ADS-ACTION-PLAN.md", json.dumps(PORTFOLIO)),
        ("audit", "--input", "ADS-QUICK-WINS.md", json.dumps(PORTFOLIO)),
        ("google", "--input", "google-audit.json", "{}"),
        ("creative", "--input", "ADS-CREATIVE-AUDIT.md", "{}"),
        ("landing", "--input", "ADS-LANDING-AUDIT.md", "{}"),
        ("budget", "--input", "ADS-BUDGET-REVIEW.md", "{}"),
        ("plan", "--input", "ADS-PLAN.md", "{}"),
        ("competitor", "--input", "ADS-COMPETITOR.md", "{}"),
        ("math", "--input", "ADS-MATH.md", "{}"),
        ("test", "--input", "ADS-TEST-PLAN.md", "{}"),
        ("report", "--summary", "ADS-REPORT.pdf", "{}"),
        ("dna", "--html-file", "brand-profile.json", "<title>Example</title>"),
        ("create", "--brand-profile", "campaign-brief.md", json.dumps(PROFILE)),
        ("create", "--context", "campaign-brief.md", "{}"),
        ("generate", "--brand-profile", "ad-assets/tiktok-video-cover.svg", json.dumps(PROFILE)),
        ("generate", "--brief", "ad-assets/asset-prompts.md", "## Angles\n- clear\n"),
        ("generate", "--brief-json", "ad-assets/asset-manifest.json", '{"angles": ["clear"]}'),
        ("photoshoot", "--brand-profile", "ad-assets/photoshoot-lifestyle.svg", json.dumps(PROFILE)),
    ],
)
def test_cli_rejects_input_output_collision_before_any_writes(
    tmp_path, monkeypatch, capsys, command, option, filename, content
):
    output = tmp_path / "output"
    source = output / filename
    source.parent.mkdir(parents=True)
    source.write_text(content, encoding="utf-8")
    profile = tmp_path / "profile.json"
    profile.write_text(json.dumps(PROFILE), encoding="utf-8")
    brief = tmp_path / "brief.md"
    brief.write_text("## Angles\n- clear\n", encoding="utf-8")
    options = {"--output-dir": str(output)}
    if command in {"create", "generate", "photoshoot"}:
        options["--brand-profile"] = str(profile)
    if command == "generate":
        options["--brief"] = str(brief)
    if command == "dna":
        options["--url"] = "https://example.invalid"
    options[option] = str(source)
    before = snapshot(tmp_path)
    monkeypatch.setattr(sys, "argv", ["codex-ads", command, *[part for pair in options.items() for part in pair]])

    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 2
    captured = capsys.readouterr()
    assert "overwrite input" in captured.err
    assert str(source) in captured.err
    assert captured.out == ""
    assert snapshot(tmp_path) == before


@pytest.mark.parametrize("alias", ["relative", "input-symlink", "output-symlink", "hardlink", "directory-symlink"])
def test_audit_preserves_input_reached_through_path_alias(tmp_path, monkeypatch, capsys, alias):
    output = tmp_path / "output"
    output.mkdir()
    target = output / "ads-audit-summary.json"
    source = tmp_path / "source.json"
    source.write_text(json.dumps(PORTFOLIO), encoding="utf-8")
    if alias == "relative":
        source.rename(target)
        monkeypatch.chdir(output)
        source = Path(".") / target.name
    elif alias == "input-symlink":
        source.rename(target)
        source.symlink_to(target)
    elif alias == "output-symlink":
        target.symlink_to(source)
    elif alias == "hardlink":
        os.link(source, target)
    else:
        source.rename(target)
        alias_dir = tmp_path / "alias"
        alias_dir.symlink_to(output, target_is_directory=True)
        source = alias_dir / target.name
    before = snapshot(tmp_path)
    monkeypatch.setattr(sys, "argv", ["codex-ads", "audit", "--input", str(source), "--output-dir", str(output)])

    with pytest.raises(SystemExit) as error:
        main()

    assert error.value.code == 2
    assert "overwrite input" in capsys.readouterr().err
    assert snapshot(tmp_path) == before


def test_generate_only_protects_the_selected_brief_input(tmp_path, monkeypatch):
    profile = tmp_path / "brand-profile.json"
    profile.write_text(json.dumps(PROFILE), encoding="utf-8")
    brief = tmp_path / "brief.json"
    brief.write_text('{"angles": ["clear"]}', encoding="utf-8")
    unused_brief = tmp_path / "ad-assets" / "asset-prompts.md"
    monkeypatch.setattr(
        sys, "argv",
        ["codex-ads", "generate", "--brand-profile", str(profile), "--brief", str(unused_brief),
         "--brief-json", str(brief), "--output-dir", str(tmp_path)],
    )

    main()

    assert unused_brief.exists()
    assert json.loads(profile.read_text())["brand_name"] == "Example"
    assert json.loads(brief.read_text())["angles"] == ["clear"]
