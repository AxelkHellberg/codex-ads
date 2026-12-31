from __future__ import annotations

import copy
import json
import subprocess
import sys
from pathlib import Path

import pytest

from codex_ads.engine import PLATFORM_CONFIG, audit_platform, build_platform_audit


@pytest.mark.parametrize("name", PLATFORM_CONFIG)
@pytest.mark.parametrize("shape", ["empty", "other", "root-metrics"])
def test_wrapped_audit_requires_the_selected_platform(name, shape):
    other = next(item for item in PLATFORM_CONFIG if item != name)
    payload = {"platforms": {} if shape == "empty" else {other: {"metrics": {}}}}
    if shape == "root-metrics":
        payload["metrics"] = {"conversion_tracking_enabled": True}
    original = copy.deepcopy(payload)

    with pytest.raises(ValueError, match=rf"platforms\.{name} is required"):
        build_platform_audit(name, payload)

    assert payload == original


@pytest.mark.parametrize("name", PLATFORM_CONFIG)
def test_direct_and_selected_wrapped_audits_keep_their_results(name):
    platform = {"budget": 100, "metrics": {}}
    wrapped = {"platforms": {name: platform}, "metrics": {"unused": True}}
    original = copy.deepcopy(wrapped)

    assert build_platform_audit(name, platform) == audit_platform(name, platform)
    assert build_platform_audit(name, wrapped) == audit_platform(name, platform)
    assert build_platform_audit(name, {}) == audit_platform(name, {})
    assert wrapped == original


@pytest.mark.parametrize("name", PLATFORM_CONFIG)
@pytest.mark.parametrize("present", [False, True])
def test_installed_platform_command_selects_only_its_requested_input(tmp_path, name, present):
    source = tmp_path / "input.json"
    platform = {"budget": 250, "metrics": {}}
    other = next(item for item in PLATFORM_CONFIG if item != name)
    source.write_text(json.dumps({"platforms": {name if present else other: platform}}))
    output = tmp_path / "reports"
    command = Path(sys.executable).with_name("codex-ads")
    result = subprocess.run(
        [str(command), name, "--input", str(source), "--output-dir", str(output)],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )

    if present:
        assert result.returncode == 0, result.stderr
        assert json.loads((output / f"{name}-audit.json").read_text()) == audit_platform(name, platform)
    else:
        assert result.returncode == 2
        assert f"platforms.{name} is required" in result.stderr
        assert "Traceback" not in result.stderr
        assert not output.exists()
