from __future__ import annotations

import json
import subprocess
from pathlib import Path

import pytest

from codex_ads import sync as sync_module
from test_sync_checkpoints import git, make_consumer, make_upstream


STATE_PATH = "sync/upstream-state.json"


def consumer_repo(tmp_path: Path, *, tracked_state: bool = True) -> tuple[Path, str]:
    upstream, previous, head = make_upstream(tmp_path, 1)
    repo = make_consumer(tmp_path, upstream, previous)
    # Deliberately noncanonical bytes must survive a failed local commit.
    state_path = repo / STATE_PATH
    state_path.write_bytes(state_path.read_bytes() + b"  \r\n")
    (repo / "notes.txt").write_text("Confirmed notes.\n")
    git(repo, "init", "-b", "main")
    git(repo, "config", "user.name", "Test")
    git(repo, "config", "user.email", "test@example.test")
    git(repo, "add", "notes.txt", "sync/upstream-map.yaml")
    if tracked_state:
        git(repo, "add", STATE_PATH)
    git(repo, "commit", "-m", "Initial consumer")
    return repo, head


@pytest.mark.parametrize("tracked_state", [False, True])
def test_failed_commit_restores_checkpoint_and_index_then_allows_retry(
    tmp_path: Path, tracked_state: bool
) -> None:
    repo, head = consumer_repo(tmp_path, tracked_state=tracked_state)
    state = repo / STATE_PATH
    before_state = state.read_bytes()
    if tracked_state:
        # Preserve an existing staged checkpoint independently of its worktree.
        state.write_bytes(before_state + b"\n")
        git(repo, "add", STATE_PATH)
        state.write_bytes(before_state)
    (repo / "notes.txt").write_text("Unrelated staged notes.\n")
    git(repo, "add", "notes.txt")
    before_index = git(repo, "ls-files", "--stage", "--", STATE_PATH)
    before_notes = git(repo, "diff", "--cached", "--binary", "--", "notes.txt")
    before_head = git(repo, "rev-parse", "HEAD")
    hook = repo / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o700)

    with pytest.raises(subprocess.CalledProcessError):
        sync_module.sync_repo(repo, commit=True)

    assert git(repo, "rev-parse", "HEAD") == before_head
    assert state.read_bytes() == before_state
    assert git(repo, "ls-files", "--stage", "--", STATE_PATH) == before_index
    assert git(repo, "diff", "--cached", "--binary", "--", "notes.txt") == before_notes
    hook.unlink()

    assert sync_module.sync_repo(repo, commit=True)["status"] == "updated"
    assert git(repo, "rev-list", "--count", "HEAD") == "2"
    assert json.loads(git(repo, "show", f"HEAD:{STATE_PATH}"))["last_synced_sha"] == head
    assert json.loads(state.read_text())["last_synced_sha"] == head
    assert git(repo, "diff", "--cached", "--binary", "--", "notes.txt") == before_notes
    assert git(repo, "diff", "--cached", "--name-only").splitlines() == ["notes.txt"]
    assert sync_module.sync_repo(repo, commit=True)["status"] == "noop"


def test_failed_staging_restores_checkpoint(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    repo, _ = consumer_repo(tmp_path)
    state = repo / STATE_PATH
    before_state = state.read_bytes()
    before_index = git(repo, "ls-files", "--stage", "--", STATE_PATH)
    real_run = sync_module._run

    def fail_add(cmd: list[str], *args, **kwargs):
        if cmd[:2] == ["git", "add"]:
            raise subprocess.CalledProcessError(128, cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(sync_module, "_run", fail_add)
    with pytest.raises(subprocess.CalledProcessError):
        sync_module.sync_repo(repo, commit=True)

    assert state.read_bytes() == before_state
    assert git(repo, "ls-files", "--stage", "--", STATE_PATH) == before_index


def test_failed_commit_restores_absent_checkpoint(tmp_path: Path) -> None:
    repo, _ = consumer_repo(tmp_path)
    git(repo, "rm", STATE_PATH)
    before_index = git(repo, "diff", "--cached", "--binary")
    hook = repo / ".git/hooks/pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o700)

    with pytest.raises(subprocess.CalledProcessError):
        sync_module._commit_and_push(
            repo, "Candidate checkpoint", False, checkpoint_state={"last_synced_sha": "candidate"},
        )

    assert not (repo / STATE_PATH).exists()
    assert git(repo, "diff", "--cached", "--binary") == before_index


def test_push_failure_keeps_committed_checkpoint(tmp_path: Path) -> None:
    repo, head = consumer_repo(tmp_path)
    before_head = git(repo, "rev-parse", "HEAD")
    remote = tmp_path / "remote.git"
    git(tmp_path, "init", "--bare", str(remote))
    git(repo, "remote", "add", "origin", str(remote))
    git(repo, "push", "origin", "main")
    hook = remote / "hooks/pre-receive"
    hook.write_text("#!/bin/sh\nexit 1\n")
    hook.chmod(0o700)

    with pytest.raises(subprocess.CalledProcessError):
        sync_module.sync_repo(repo, commit=True, push=True)

    assert git(repo, "rev-parse", "HEAD") != before_head
    assert git(remote, "rev-parse", "main") == before_head
    assert json.loads((repo / STATE_PATH).read_text())["last_synced_sha"] == head
    assert (repo / STATE_PATH).read_bytes() == git(repo, "show", f"HEAD:{STATE_PATH}").encode() + b"\n"
    # A subsequent run does not automatically replay an unresolved push.
    with pytest.raises(ValueError, match="local HEAD to match origin main exactly"):
        sync_module.sync_repo(repo, commit=True, push=True)
    assert git(remote, "rev-parse", "main") == before_head


def test_changed_head_after_commit_error_keeps_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, head = consumer_repo(tmp_path)
    before_head = git(repo, "rev-parse", "HEAD")
    real_run = sync_module._run

    def commit_then_error(cmd: list[str], *args, **kwargs):
        result = real_run(cmd, *args, **kwargs)
        if cmd[:2] == ["git", "commit"]:
            raise subprocess.CalledProcessError(1, cmd)
        return result

    monkeypatch.setattr(sync_module, "_run", commit_then_error)
    with pytest.raises(subprocess.CalledProcessError):
        sync_module.sync_repo(repo, commit=True)

    assert git(repo, "rev-parse", "HEAD") != before_head
    assert json.loads((repo / STATE_PATH).read_text())["last_synced_sha"] == head
    assert json.loads(git(repo, "show", f"HEAD:{STATE_PATH}"))["last_synced_sha"] == head


def test_unavailable_head_readback_does_not_roll_back_checkpoint(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    repo, head = consumer_repo(tmp_path)
    real_run = sync_module._run
    failed = False

    def fail_commit_and_readback(cmd: list[str], *args, **kwargs):
        nonlocal failed
        if cmd[:2] == ["git", "commit"]:
            failed = True
            raise subprocess.CalledProcessError(1, cmd)
        if failed and cmd[:3] == ["git", "rev-parse", "HEAD"]:
            raise subprocess.CalledProcessError(128, cmd)
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(sync_module, "_run", fail_commit_and_readback)
    with pytest.raises(subprocess.CalledProcessError):
        sync_module.sync_repo(repo, commit=True)

    assert json.loads((repo / STATE_PATH).read_text())["last_synced_sha"] == head
