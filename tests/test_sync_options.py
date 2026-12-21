from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from codex_ads import sync


ROOT = Path(__file__).resolve().parents[1]


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, check=True, text=True, capture_output=True,
    ).stdout.strip()


def _files(root: Path) -> dict[str, bytes]:
    return {
        str(path.relative_to(root)): path.read_bytes()
        for path in root.rglob("*")
        if path.is_file() and ".git" not in path.relative_to(root).parts
    }


def _checkout(tmp_path: Path, *, current: bool = False) -> tuple[Path, Path, str]:
    upstream = tmp_path / "upstream"
    (upstream / ".claude-plugin").mkdir(parents=True)
    (upstream / ".claude-plugin" / "plugin.json").write_text('{"version": "1.0"}')
    (upstream / "README.md").write_text("Use `/ads audit`.\n")
    _git(upstream, "init", "-b", "main")
    _git(upstream, "add", ".")
    _git(upstream, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
         "commit", "-m", "Initial upstream")
    head = _git(upstream, "rev-parse", "HEAD")

    repo = tmp_path / "consumer"
    (repo / "sync" / "generated").mkdir(parents=True)
    (repo / "sync" / "upstream-map.yaml").write_text('{"rules": []}')
    (repo / "sync" / "upstream-state.json").write_text(json.dumps({
        "upstream_repo": upstream.as_uri(), "tracked_branch": "main",
        "last_synced_sha": head if current else None,
    }) + "\r\n")
    for name in sync.GENERATED_FILENAMES:
        (repo / "sync" / "generated" / name).write_text(f"Confirmed {name}.\n")
    (repo / "scripts").mkdir()
    shutil.copyfile(ROOT / "scripts" / "sync_upstream.py", repo / "scripts" / "sync_upstream.py")
    (repo / "test_inventory.py").write_text(
        "import json\nfrom pathlib import Path\n"
        "def test_proposed_inventory():\n"
        "    root = Path.cwd()\n"
        f"    assert json.loads((root / 'sync/generated/upstream-inventory.json').read_text())['head_sha'] == {head!r}\n"
        "    (root / 'verified.txt').write_text('verified')\n"
    )
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Fixture")
    _git(repo, "config", "user.email", "fixture@example.test")
    _git(repo, "add", ".")
    _git(repo, "commit", "-m", "Initial consumer")
    remote = tmp_path / "consumer.git"
    _git(tmp_path, "init", "--bare", str(remote))
    _git(repo, "remote", "add", "origin", str(remote))
    _git(repo, "push", "origin", "main")
    return repo, remote, head


def _command(repo: Path, entry: str) -> list[str]:
    if entry == "script":
        return [sys.executable, str(repo / "scripts" / "sync_upstream.py")]
    executable = Path(sys.executable).with_name("codex-ads.exe" if os.name == "nt" else "codex-ads")
    if not executable.is_file():
        located = shutil.which("codex-ads")
        assert located, "Install the project before running console-entry-point tests."
        executable = Path(located)
    return [str(executable), "sync"]


def _run(repo: Path, entry: str, *flags: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [*_command(repo, entry), *flags], cwd=repo,
        env=dict(os.environ, PYTHONPATH=str(ROOT / "src")),
        text=True, capture_output=True, timeout=30,
    )


@pytest.mark.parametrize("verify", [False, True])
@pytest.mark.parametrize("configured", [False, True])
def test_api_rejects_push_without_commit_before_configuration_or_subprocesses(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verify: bool, configured: bool,
) -> None:
    repo = tmp_path / "consumer"
    if configured:
        (repo / "sync").mkdir(parents=True)
        (repo / "sync" / "upstream-map.yaml").write_text('{"rules": []}')
        (repo / "sync" / "upstream-state.json").write_text('{"last_synced_sha": null}\r\n')
    before = _files(repo)

    def unexpected(*args, **kwargs):
        pytest.fail("Invalid publication options must be rejected before reading configuration or running commands.")

    monkeypatch.setattr(sync, "load_mapping", unexpected)
    monkeypatch.setattr(sync, "_run", unexpected)
    with pytest.raises(ValueError, match="--push requires --commit"):
        sync.sync_repo(repo, verify=verify, push=True)

    assert _files(repo) == before
    assert repo.exists() == configured


@pytest.mark.parametrize("entry", ["console", "script"])
@pytest.mark.parametrize("verify", [False, True])
@pytest.mark.parametrize("current", [False, True])
def test_entry_points_reject_push_without_commit_without_changing_checkout(
    tmp_path: Path, entry: str, verify: bool, current: bool,
) -> None:
    repo, remote, _ = _checkout(tmp_path, current=current)
    before_files = _files(repo)
    before_head = _git(repo, "rev-parse", "HEAD")
    before_index = _git(repo, "ls-files", "--stage")

    result = _run(repo, entry, "--push", *(["--verify"] if verify else []))

    assert result.returncode == 2, result.stderr
    assert "--push requires --commit" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
    assert _files(repo) == before_files
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(repo, "ls-files", "--stage") == before_index
    assert _git(remote, "rev-parse", "refs/heads/main") == before_head


@pytest.mark.parametrize("entry", ["console", "script"])
@pytest.mark.parametrize("verify", [False, True])
def test_combined_commit_and_push_updates_local_remote(
    tmp_path: Path, entry: str, verify: bool,
) -> None:
    repo, remote, upstream_head = _checkout(tmp_path)
    before_head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, entry, "--commit", "--push", *(["--verify"] if verify else []))

    assert result.returncode == 0, result.stderr
    after_head = _git(repo, "rev-parse", "HEAD")
    assert after_head != before_head
    assert _git(remote, "rev-parse", "refs/heads/main") == after_head
    assert json.loads(_git(remote, "show", "refs/heads/main:sync/upstream-state.json"))["last_synced_sha"] == upstream_head
    assert json.loads((repo / "sync/generated/upstream-inventory.json").read_text())["head_sha"] == upstream_head
    assert (repo / "verified.txt").exists() == verify
