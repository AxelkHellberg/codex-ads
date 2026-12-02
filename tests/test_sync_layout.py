from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from codex_ads import sync as sync_module


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, text=True, capture_output=True, check=True
    ).stdout.strip()


def _write(root: Path, relative: str, text: str) -> None:
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _plugin(root: Path, prefix: str, version: str) -> None:
    content_root = root / prefix
    _write(content_root, ".claude-plugin/plugin.json", json.dumps({
        "repository": "https://example.com/upstream", "version": version,
    }))
    _write(content_root, "skills/ads-google/SKILL.md", '---\ndescription: "Google review"\n---\n')
    _write(content_root, "agents/audit-google.md", "agent\n")
    _write(content_root, "scripts/report.py", "# fixture\n")


def _commit(root: Path, message: str) -> str:
    _git(root, "add", ".")
    _git(root, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
         "commit", "-m", message)
    return _git(root, "rev-parse", "HEAD")


def _upstream(tmp_path: Path, prefix: str = ".") -> tuple[Path, str]:
    root = tmp_path / "upstream"
    root.mkdir()
    _git(root, "init", "-b", "main")
    _write(root, "README.md", "Use `/ads audit` and `/ads report`.\n")
    _plugin(root, prefix, "2.0.0" if prefix == "." else "3.0.0")
    return root, _commit(root, "Initial plugin")


@pytest.mark.parametrize("prefix,version", [(".", "2.0.0"), ("plugins/paid-ads", "3.0.0")])
def test_snapshot_reads_the_selected_plugin_layout(tmp_path: Path, prefix: str, version: str) -> None:
    root, head = _upstream(tmp_path, prefix)
    if prefix != ".":
        # Other marketplace content must not become the paid-ads inventory.
        _plugin(root, "plugins/other", "99.0.0")
        _write(root, "skills/unrelated/SKILL.md", 'description: "Unrelated"\n')
        _write(root / prefix, "README.md", "Install `/ads unrelated`.\n")
        head = _commit(root, "Other marketplace content")

    snapshot = sync_module.collect_upstream_snapshot(root, None, head)

    assert snapshot["upstream_version"] == version
    assert snapshot["upstream_repo"] == "https://example.com/upstream"
    assert snapshot["upstream_plugin_root"] == prefix
    assert snapshot["commands"] == ["audit", "report"]
    assert snapshot["skills"] == [{"directory": "ads-google", "description": "Google review"}]
    assert snapshot["agents"] == ["audit-google.md"]
    assert snapshot["scripts"] == ["report.py"]
    manifest = ".claude-plugin/plugin.json" if prefix == "." else f"{prefix}/.claude-plugin/plugin.json"
    assert f"A\t{manifest}" in snapshot["changed_files"]


def test_legacy_manifest_takes_precedence_when_both_layouts_exist(tmp_path: Path) -> None:
    root, _ = _upstream(tmp_path)
    _plugin(root, "plugins/paid-ads", "3.0.0")
    head = _commit(root, "Additional nested plugin")

    snapshot = sync_module.collect_upstream_snapshot(root, None, head)

    assert snapshot["upstream_plugin_root"] == "."
    assert snapshot["upstream_version"] == "2.0.0"


def test_invalid_legacy_metadata_is_not_hidden_by_nested_fallback(tmp_path: Path) -> None:
    root, _ = _upstream(tmp_path)
    _write(root, ".claude-plugin/plugin.json", "not json")
    _plugin(root, "plugins/paid-ads", "3.0.0")
    head = _commit(root, "Invalid legacy metadata")

    with pytest.raises(json.JSONDecodeError):
        sync_module.collect_upstream_snapshot(root, None, head)


def test_unknown_layout_is_rejected_instead_of_using_other_marketplace_plugins(tmp_path: Path) -> None:
    root, _ = _upstream(tmp_path, "plugins/other")

    with pytest.raises(FileNotFoundError, match="paid-ads"):
        sync_module.collect_upstream_snapshot(root, None, _git(root, "rev-parse", "HEAD"))


def _target(tmp_path: Path, upstream: Path, checkpoint: str | None) -> Path:
    target = tmp_path / "target"
    _write(target, "sync/upstream-map.yaml", (
        Path(__file__).resolve().parents[1] / "sync/upstream-map.yaml"
    ).read_text(encoding="utf-8"))
    _write(target, "sync/upstream-state.json", json.dumps({
        "upstream_repo": str(upstream), "tracked_branch": "main",
        "last_synced_sha": checkpoint,
    }))
    return target


def test_sync_of_relocated_plugin_keeps_repository_paths_and_resolves_mapping(tmp_path: Path) -> None:
    upstream, previous = _upstream(tmp_path)
    plugin = upstream / "plugins/paid-ads"
    plugin.mkdir(parents=True)
    for name in (".claude-plugin", "skills", "agents", "scripts"):
        (upstream / name).rename(plugin / name)
    _write(plugin, ".claude-plugin/plugin.json", json.dumps({"version": "3.0.0"}))
    _write(plugin, "skills/ads/SKILL.md", "# Main skill\n")
    head = _commit(upstream, "Relocate plugin")
    target = _target(tmp_path, upstream, previous)
    original_mapping = (target / "sync/upstream-map.yaml").read_bytes()

    result = sync_module.sync_repo(target)

    assert result["status"] == "updated"
    inventory = json.loads((target / "sync/generated/upstream-inventory.json").read_text())
    assert inventory["head_sha"] == head
    assert inventory["upstream_plugin_root"] == "plugins/paid-ads"
    assert any("plugins/paid-ads/" in change for change in inventory["changed_files"])
    assert any("Relocate plugin" in commit for commit in inventory["recent_commits"])
    sources = {rule["transform"]: rule["source"] for rule in inventory["mapping_rules"]}
    assert sources == {
        "readme_command_inventory": "README.md",
        "command_surface_reference": "plugins/paid-ads/skills/ads/SKILL.md",
        "skill_inventory": "plugins/paid-ads/skills/*/SKILL.md",
        "agent_inventory": "plugins/paid-ads/agents/*.md",
        "script_inventory": "plugins/paid-ads/scripts/*.py",
        "plugin_metadata": "plugins/paid-ads/.claude-plugin/plugin.json",
    }
    assert (target / "sync/upstream-map.yaml").read_bytes() == original_mapping
    assert json.loads((target / "sync/upstream-state.json").read_text())["last_synced_sha"] == head


def test_legacy_sync_retains_mapping_sources(tmp_path: Path) -> None:
    upstream, head = _upstream(tmp_path)
    target = _target(tmp_path, upstream, None)
    expected = json.loads((target / "sync/upstream-map.yaml").read_text())["rules"]

    sync_module.sync_repo(target)

    inventory = json.loads((target / "sync/generated/upstream-inventory.json").read_text())
    assert inventory["mapping_rules"] == expected
    assert inventory["head_sha"] == head


def test_missing_plugin_leaves_checkpoint_and_existing_inventory_unchanged(tmp_path: Path) -> None:
    upstream, head = _upstream(tmp_path, "plugins/other")
    target = _target(tmp_path, upstream, None)
    _write(target, "sync/generated/upstream-inventory.json", '{"confirmed": true}\n')
    before = {path: path.read_bytes() for path in target.rglob("*") if path.is_file()}

    with pytest.raises(FileNotFoundError):
        sync_module.sync_repo(target)

    assert {path: path.read_bytes() for path in target.rglob("*") if path.is_file()} == before
