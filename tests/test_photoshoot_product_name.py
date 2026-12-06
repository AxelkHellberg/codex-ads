from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

from codex_ads.creative import BrandProfileError, generate_photoshoot_set


ROOT = Path(__file__).resolve().parents[1]
PROFILE = {
    "brand_name": "Northstar",
    "tone_keywords": ["clear", "credible"],
    "color_palette": ["#112233", "#445566", "#778899"],
}
STYLES = ["studio", "floating", "ingredient", "in-use", "lifestyle"]


def snapshot(output: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(output)): path.read_bytes()
        for path in output.rglob("*") if path.is_file()
    }


def prepare_output(output: Path, existing: bool) -> dict[str, bytes]:
    if existing:
        generate_photoshoot_set(output, PROFILE, "Reviewed product")
    return snapshot(output)


@pytest.mark.parametrize("product_name", [None, False, 42, [], {}, "", " \t\r\n"])
@pytest.mark.parametrize("existing", [False, True])
def test_invalid_product_name_leaves_output_untouched(tmp_path: Path, product_name, existing: bool) -> None:
    output = tmp_path / "output"
    original = prepare_output(output, existing)
    with pytest.raises(BrandProfileError, match="^product_name must be a nonempty string$"):
        generate_photoshoot_set(output, PROFILE, product_name)
    assert output.exists() == existing
    assert snapshot(output) == original


def run_photoshoot(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    profile_path = tmp_path / "profile.json"
    profile_path.write_text(json.dumps(PROFILE))
    return subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "photoshoot",
         "--brand-profile", str(profile_path), "--output-dir", str(tmp_path / "output"), *args],
        cwd=ROOT,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        capture_output=True,
        text=True,
        check=False,
        timeout=20,
    )


@pytest.mark.parametrize("product_name", ["", " \t\r\n"])
@pytest.mark.parametrize("existing", [False, True])
def test_cli_rejects_blank_product_names_before_writing(tmp_path: Path, product_name: str, existing: bool) -> None:
    output = tmp_path / "output"
    original = prepare_output(output, existing)
    result = run_photoshoot(tmp_path, "--product-name", product_name)
    assert result.returncode == 2
    assert "product_name must be a nonempty string" in result.stderr
    assert "Traceback" not in result.stderr
    assert output.exists() == existing
    assert snapshot(output) == original


def assert_product_output(output: Path, product_name: str) -> None:
    asset_dir = output / "ad-assets"
    manifest = json.loads((asset_dir / "photoshoot-prompts.json").read_text())
    assert manifest["product_name"] == product_name
    assert [record["style"] for record in manifest["styles"]] == STYLES
    for record in manifest["styles"]:
        assert record["prompt"] == (
            f"Photograph {product_name} in a {record['style']} setup for Northstar "
            "using clear, credible direction."
        )
        root = ET.parse(asset_dir / record["placeholder_path"]).getroot()
        assert root.find("{http://www.w3.org/2000/svg}text").text == product_name[:32]


@pytest.mark.parametrize("product_name", ["Product", "  Café Box  ", "A" * 64])
def test_api_keeps_valid_product_names_verbatim(tmp_path: Path, product_name: str) -> None:
    generate_photoshoot_set(tmp_path, PROFILE, product_name)
    assert_product_output(tmp_path, product_name)


@pytest.mark.parametrize("product_name", [None, "  Café Box  "])
def test_cli_keeps_default_and_supplied_product_names(tmp_path: Path, product_name) -> None:
    args = [] if product_name is None else ["--product-name", product_name]
    result = run_photoshoot(tmp_path, *args)
    assert result.returncode == 0, result.stderr
    assert_product_output(tmp_path / "output", "Product" if product_name is None else product_name)
