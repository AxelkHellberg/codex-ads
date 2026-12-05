from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from codex_ads.creative import build_campaign_brief, extract_brand_dna, generate_asset_prompts, write_brand_profile, write_campaign_brief


@pytest.mark.parametrize("meta", [
    '<meta content="Fresh &amp; fast" name="description">',
    '<META NAME="DESCRIPTION" CONTENT="Fresh &amp; fast">',
    "<meta content='Fresh &amp; fast' data-x='1' name='description' />",
    "<meta name=description content='Fresh &amp; fast'>",
])
def test_meta_attribute_order_case_and_quoting_are_equivalent(meta):
    result = extract_brand_dna("https://brand.test", meta)
    assert result["description"] == "Fresh & fast"


def test_title_and_headings_are_readable_text():
    result = extract_brand_dna("https://brand.test", '<title data-x="1">  Fish &amp; Chips &#169; </title><h1>Fresh <em>food</em> &amp; fast</h1><h2>One<br>two</h2>')
    assert result["brand_name"] == "Fish & Chips ©"
    assert result["headline_themes"] == ["Fresh food & fast", "One two"]


def test_first_title_description_and_six_heading_limit_are_preserved():
    html = '<title>First</title><title>Second</title><meta name="description" content="First"><meta name="description" content="Second">'
    html += "".join(f"<h2>Heading {i}</h2>" for i in range(8))
    result = extract_brand_dna("https://brand.test", html)
    assert result["brand_name"] == "First"
    assert result["description"] == "First"
    assert result["headline_themes"] == [f"Heading {i}" for i in range(6)]


def test_script_style_and_comments_do_not_supply_brand_copy():
    result = extract_brand_dna("https://brand.test", '<!-- <title>Fake</title><h1>Fake</h1> --><script>const copy = "premium growth smart";</script><style>.performance { color: red; }</style><h1>Trusted service</h1>')
    assert result["brand_name"] == "brand.test"
    assert result["headline_themes"] == ["Trusted service"]
    assert result["tone_keywords"] == ["trusted"]


def test_missing_or_blank_title_uses_host():
    for html in ["", "<title> </title>"]:
        result = extract_brand_dna("https://brand.test/page", html)
        assert result["brand_name"] == "brand.test"
        assert result["description"] == ""
        assert result["headline_themes"] == []


def test_decoded_copy_reaches_profile_and_campaign_brief(tmp_path):
    profile = extract_brand_dna("https://brand.test", '<title>Fish &amp; Chips</title><meta content="Fresh &amp; fast" name="description"><h1>Fresh <em>food</em></h1>')
    profile_path = write_brand_profile(tmp_path, profile)
    assert json.loads(profile_path.read_text())["brand_name"] == "Fish & Chips"
    brief = build_campaign_brief(profile)
    brief_path = write_campaign_brief(tmp_path, brief)
    text = brief_path.read_text()
    assert "# Campaign Brief: Fish & Chips" in text
    assert "- Positioning: Fresh & fast" in text
    assert "- Fresh food" in text
    assert "&amp;" not in text
    assert "<em>" not in text


@pytest.mark.parametrize("html, expected", [
    ("<p>pre<strong>mium</strong> service</p>", ["premium"]),
    ("<p>per<em>for<span>mance</span></em> matters</p>", ["performance"]),
    ("<p><a href='/'>tru</a>sted service</p>", ["trusted"]),
    ("<p>pre<!-- annotation -->mium service</p>", ["premium"]),
    ("<p>pre<script>smart growth</script>mium service</p>", ["premium"]),
    ("<p>pre<style>.smart { color: red }</style>mium service</p>", ["premium"]),
    ("<p><span>fast</span>er trusted service</p>", ["trusted"]),
    ("<p>premium<span>ize</span> trusted service</p>", ["trusted"]),
    ("<p>smart<span>er</span> <em>performance</em>s trusted service</p>", ["trusted"]),
])
def test_tone_keywords_follow_visible_inline_text(html, expected):
    assert extract_brand_dna("https://brand.test", html)["tone_keywords"] == expected


@pytest.mark.parametrize("html", [
    "<p>fast</p><p>growth</p>",
    "<div>fast</div><div>growth</div>",
    "<h1>fast</h1><h2>growth</h2>",
    "<ul><li>fast</li><li>growth</li></ul>",
    "<table><tr><td>fast</td><td>growth</td></tr></table>",
    "<blockquote>fast</blockquote>growth",
    "<section>fast</section>growth",
    "fast<br>growth",
    "fast<br/>growth",
    "fast<hr>growth",
    "<title>fast</title>growth",
    "<span>fast </span><em>growth</em>",
    "<span>fast</span> <em>growth</em>",
    "fast&nbsp;growth",
])
def test_separate_visible_words_keep_their_boundaries(html):
    assert extract_brand_dna("https://brand.test", html)["tone_keywords"] == ["fast", "growth"]


def test_inline_tone_text_reaches_the_cli_profile_and_campaign(tmp_path):
    root = Path(__file__).resolve().parents[1]
    html = tmp_path / "brand.html"
    html.write_text(
        "<title>Brand</title><h1>pre<strong>mium</strong> service</h1>"
        "<p>per<em>formance</em> from a <span>tru</span>sted team</p>",
        encoding="utf-8",
    )
    output = tmp_path / "output"
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "dna", "--url", "https://brand.test",
         "--html-file", str(html), "--output-dir", str(output)],
        cwd=root, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    profile_path = output / "brand-profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    assert profile["tone_keywords"] == ["performance", "premium", "trusted"]
    assert profile["headline_themes"] == ["premium service"]

    subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "create", "--brand-profile", str(profile_path),
         "--output-dir", str(output)],
        cwd=root, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    brief = (output / "campaign-brief.md").read_text(encoding="utf-8")
    assert "- Tone: performance, premium, trusted" in brief
    assert "Brand delivers performance, premium, trusted outcomes" in brief


@pytest.mark.parametrize("empty_heading", [
    "<h1></h1>",
    "<h1> \n\t&nbsp; </h1>",
    '<h1><img src="logo.svg" alt="Brand logo"></h1>',
    '<h1><!-- placeholder --><script>smart</script><style>.fast {}</style></h1>',
])
def test_empty_headings_do_not_become_campaign_angles(empty_heading):
    profile = extract_brand_dna(
        "https://brand.test", "<title>Brand</title>" + empty_heading + "<h2>Trusted service</h2>",
    )
    assert profile["headline_themes"] == ["Trusted service"]
    assert build_campaign_brief(profile)["angles"] == ["Trusted service"]


def test_empty_headings_do_not_consume_the_six_heading_limit():
    html = "<h1> </h1>" * 6
    html += "".join(f"<h2>Heading {i}</h2>" for i in range(8))
    profile = extract_brand_dna("https://brand.test", html)
    assert profile["headline_themes"] == [f"Heading {i}" for i in range(6)]


def test_only_empty_headings_keep_default_campaign_angles():
    profile = extract_brand_dna("https://brand.test", "<h1> </h1><h2><br></h2>")
    assert profile["headline_themes"] == []
    assert build_campaign_brief(profile)["angles"] == ["proof", "clarity", "speed"]


def test_nonempty_headline_reaches_cli_campaign_and_asset_prompts(tmp_path):
    root = Path(__file__).resolve().parents[1]
    html = tmp_path / "brand.html"
    html.write_text(
        '<title>Brand</title><h1><img src="logo.svg" alt="Brand"></h1>'
        '<h2>Trusted <em>service</em></h2>', encoding="utf-8",
    )
    output = tmp_path / "output"
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "dna", "--url", "https://brand.test",
         "--html-file", str(html), "--output-dir", str(output)],
        cwd=root, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    profile_path = output / "brand-profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "create", "--brand-profile", str(profile_path),
         "--output-dir", str(output)],
        cwd=root, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    brief_text = (output / "campaign-brief.md").read_text(encoding="utf-8")
    angles_text = brief_text.split("## Angles\n", 1)[1].split("## Concepts\n", 1)[0]
    assert angles_text.strip() == "- Trusted service"

    assets = generate_asset_prompts(output, profile, build_campaign_brief(profile))
    manifest = json.loads(assets["manifest"].read_text(encoding="utf-8"))
    assert len(manifest["assets"]) == 4
    assert all("angle Trusted service." in asset["prompt"] for asset in manifest["assets"])


@pytest.mark.parametrize("hidden", [
    '<title>Hidden title</title><meta name="description" content="Hidden description"><h1>premium hidden offer</h1>',
    '<template><h1>premium nested offer</h1></template><h2>smart hidden offer</h2>',
    '<script>const markup = "</template>";</script><style>.fast {}</style><h1>growth hidden offer</h1>',
])
def test_inert_templates_do_not_supply_brand_copy(hidden):
    profile = extract_brand_dna(
        "https://brand.test",
        f'<template>{hidden}</template><title>Visible Brand</title>'
        '<meta name="description" content="Visible description"><h1>Trusted service</h1>',
    )
    assert profile["brand_name"] == "Visible Brand"
    assert profile["description"] == "Visible description"
    assert profile["headline_themes"] == ["Trusted service"]
    assert profile["tone_keywords"] == ["trusted"]


def test_template_headings_do_not_consume_the_visible_heading_limit():
    html = "<template>" + "<h1>premium hidden offer</h1>" * 6 + "</template>"
    html += "".join(f"<h2>Heading {index}</h2>" for index in range(8))
    profile = extract_brand_dna("https://brand.test", html)
    assert profile["headline_themes"] == [f"Heading {index}" for index in range(6)]


@pytest.mark.parametrize("hidden", [
    "<template>fast</template>",
    "<template><template>fast</template>growth</template>",
])
def test_inline_template_content_does_not_change_visible_words(hidden):
    profile = extract_brand_dna(
        "https://brand.test", f"<h1>pre{hidden}mium service</h1>",
    )
    assert profile["headline_themes"] == ["premium service"]
    assert profile["tone_keywords"] == ["premium"]


def test_templates_without_visible_copy_keep_defaults():
    profile = extract_brand_dna(
        "https://brand.test", "<template><title>Hidden</title><h1>premium hidden offer</h1></template>",
    )
    assert profile["brand_name"] == "brand.test"
    assert profile["headline_themes"] == []
    assert profile["tone_keywords"] == ["clear", "credible", "performance"]
    assert build_campaign_brief(profile)["angles"] == ["proof", "clarity", "speed"]


def test_visible_copy_after_nested_templates_reaches_offline_cli_workflow(tmp_path):
    root = Path(__file__).resolve().parents[1]
    html = tmp_path / "brand.html"
    html.write_text(
        '<template><h1>premium hidden offer</h1><template><h2>fast hidden offer</h2>'
        '</template><meta name="description" content="Hidden"></template>'
        '<title>Visible Brand</title><meta name="description" content="Visible description">'
        '<h1>Trusted service</h1>', encoding="utf-8",
    )
    output = tmp_path / "output"
    env = {**os.environ, "PYTHONPATH": str(root / "src")}
    subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "dna", "--url", "https://brand.test",
         "--html-file", str(html), "--output-dir", str(output)],
        cwd=root, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    profile_path = output / "brand-profile.json"
    profile = json.loads(profile_path.read_text(encoding="utf-8"))
    assert profile["headline_themes"] == ["Trusted service"]
    assert profile["tone_keywords"] == ["trusted"]
    subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "create", "--brand-profile", str(profile_path),
         "--output-dir", str(output)],
        cwd=root, env=env, check=True, capture_output=True, text=True, timeout=30,
    )
    brief_text = (output / "campaign-brief.md").read_text(encoding="utf-8")
    assert "Hidden" not in brief_text
    assert "premium" not in brief_text
    assert "- Trusted service" in brief_text
    assets = generate_asset_prompts(output, profile, build_campaign_brief(profile))
    manifest = json.loads(assets["manifest"].read_text(encoding="utf-8"))
    assert all("angle Trusted service." in asset["prompt"] for asset in manifest["assets"])
    assert all("tone trusted" in asset["prompt"] for asset in manifest["assets"])
