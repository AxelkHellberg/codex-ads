from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, text=True, capture_output=True, check=True
    ).stdout.strip()


def _run_cli(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    env = dict(os.environ, PYTHONPATH=str(ROOT / "src"))
    return subprocess.run(
        [sys.executable, "-m", "codex_ads.cli", "sync", *args],
        cwd=cwd, env=env, text=True, capture_output=True,
    )


def _sync_checkout(tmp_path: Path, *, current: bool = False) -> tuple[Path, str]:
    upstream = tmp_path / "upstream"
    upstream.mkdir()
    _git(upstream, "init", "-b", "main")
    (upstream / ".claude-plugin").mkdir()
    (upstream / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"repository": "https://example.test/upstream", "version": "1.0.0"})
    )
    (upstream / "README.md").write_text("Use `/ads audit`.\n")
    _git(upstream, "add", ".")
    _git(upstream, "-c", "user.name=Test", "-c", "user.email=test@example.test", "commit", "-m", "fixture")
    head = _git(upstream, "rev-parse", "HEAD")

    checkout = tmp_path / "checkout with spaces"
    checkout.mkdir()
    _git(checkout, "init", "-b", "main")
    (checkout / "sync").mkdir()
    (checkout / "sync" / "upstream-map.yaml").write_text('{"rules": []}')
    (checkout / "sync" / "upstream-state.json").write_text(json.dumps({
        "upstream_repo": str(upstream),
        "tracked_branch": "main",
        "last_synced_sha": head if current else None,
    }))
    return checkout, head


@pytest.mark.parametrize("nested", [False, True])
def test_cli_sync_updates_selected_checkout(tmp_path: Path, nested: bool) -> None:
    checkout, head = _sync_checkout(tmp_path)
    cwd = checkout / "docs" / "nested" if nested else checkout
    cwd.mkdir(parents=True, exist_ok=True)

    result = _run_cli(cwd)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["head_sha"] == head
    inventory = checkout / "sync" / "generated" / "upstream-inventory.json"
    assert json.loads(inventory.read_text())["commands"] == ["audit"]
    assert json.loads((checkout / "sync" / "upstream-state.json").read_text())["last_synced_sha"] == head
    if nested:
        assert not (cwd / "sync").exists()


def test_cli_nested_noop_leaves_files_unchanged(tmp_path: Path) -> None:
    checkout, head = _sync_checkout(tmp_path, current=True)
    cwd = checkout / "docs"
    cwd.mkdir()
    state = checkout / "sync" / "upstream-state.json"
    before = state.read_bytes()

    result = _run_cli(cwd)

    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {
        "status": "noop", "head_sha": head, "message": "Upstream unchanged."
    }
    assert state.read_bytes() == before
    assert not (checkout / "sync" / "generated").exists()
    assert not (cwd / "sync").exists()


def test_cli_nested_verification_runs_at_root(tmp_path: Path) -> None:
    checkout, head = _sync_checkout(tmp_path)
    cwd = checkout / "docs" / "nested"
    cwd.mkdir(parents=True)
    (checkout / "tests").mkdir()
    (checkout / "tests" / "test_generated.py").write_text(
        "import json\nfrom pathlib import Path\n"
        "def test_generated_inventory():\n"
        "    root = Path.cwd()\n"
        "    inventory = root / 'sync/generated/upstream-inventory.json'\n"
        "    assert json.loads(inventory.read_text())['commands'] == ['audit']\n"
        "    (root / 'verified-at-root').write_text('ok')\n"
    )

    result = _run_cli(cwd, "--verify")

    assert result.returncode == 0, result.stderr
    assert (checkout / "verified-at-root").read_text() == "ok"
    assert json.loads((checkout / "sync" / "upstream-state.json").read_text())["last_synced_sha"] == head
    assert not (cwd / "sync").exists()


@pytest.mark.parametrize("git_repo", [False, True])
def test_cli_sync_rejects_unconfigured_directory(tmp_path: Path, git_repo: bool) -> None:
    if git_repo:
        _git(tmp_path, "init", "-b", "main")
    (tmp_path / "docs").mkdir()

    result = _run_cli(tmp_path / "docs")

    assert result.returncode == 2
    assert "Codex Ads checkout" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
    assert not (tmp_path / "sync").exists()
    assert not (tmp_path / "docs" / "sync").exists()
