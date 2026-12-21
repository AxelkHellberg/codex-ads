from __future__ import annotations

from pathlib import Path

import pytest

from codex_ads import sync
from test_sync_options import _checkout, _files, _git, _run


def _unsafe_checkout(repo: Path, remote: Path, situation: str) -> None:
    if situation == "feature":
        _git(repo, "switch", "-c", "unrelated-feature")
    elif situation == "detached":
        _git(repo, "switch", "--detach")
    elif situation == "ahead":
        (repo / "unrelated.txt").write_text("Unpublished user work.\n")
        _git(repo, "add", "unrelated.txt")
        _git(repo, "commit", "-m", "Unpublished user work")
    elif situation == "behind":
        before = _git(repo, "rev-parse", "HEAD")
        (repo / "remote.txt").write_text("New remote work.\n")
        _git(repo, "add", "remote.txt")
        _git(repo, "commit", "-m", "New remote work")
        _git(repo, "push", "origin", "main")
        _git(repo, "reset", "--hard", before)
    elif situation == "missing-main":
        _git(remote, "update-ref", "-d", "refs/heads/main")
    elif situation == "missing-origin":
        _git(repo, "remote", "remove", "origin")
    else:
        raise AssertionError(situation)


@pytest.mark.parametrize("entry", ["console", "script"])
@pytest.mark.parametrize("situation", ["feature", "detached", "ahead", "behind", "missing-main", "missing-origin"])
def test_push_rejects_unsafe_publication_base_before_changing_checkout(
    tmp_path: Path, entry: str, situation: str,
) -> None:
    repo, remote, _ = _checkout(tmp_path)
    _unsafe_checkout(repo, remote, situation)
    (repo / "notes.txt").write_text("Staged user work.\n")
    _git(repo, "add", "notes.txt")
    before_files = _files(repo)
    before_head = _git(repo, "rev-parse", "HEAD")
    before_index = _git(repo, "ls-files", "--stage")
    before_remote = _git(remote, "for-each-ref")

    result = _run(repo, entry, "--commit", "--push", "--verify")

    assert result.returncode == 2, result.stderr
    assert "--push requires" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
    assert _files(repo) == before_files
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(repo, "ls-files", "--stage") == before_index
    assert _git(remote, "for-each-ref") == before_remote


def test_preflight_precedes_configuration_and_upstream_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    repo, remote, _ = _checkout(tmp_path)
    _unsafe_checkout(repo, remote, "ahead")

    def unexpected(*args, **kwargs):
        pytest.fail("Unsafe publication must stop before reading configuration or upstream work.")

    monkeypatch.setattr(sync, "load_mapping", unexpected)
    monkeypatch.setattr(sync, "upstream_head", unexpected)
    with pytest.raises(ValueError, match="--push requires"):
        sync.sync_repo(repo, commit=True, push=True)


@pytest.mark.parametrize("entry", ["console", "script"])
def test_commit_only_remains_supported_on_feature_branch(tmp_path: Path, entry: str) -> None:
    repo, remote, upstream_head = _checkout(tmp_path)
    before_remote = _git(remote, "rev-parse", "refs/heads/main")
    _git(repo, "switch", "-c", "local-sync-work")

    result = _run(repo, entry, "--commit")

    assert result.returncode == 0, result.stderr
    assert _git(repo, "branch", "--show-current") == "local-sync-work"
    assert _git(repo, "rev-parse", "HEAD") != before_remote
    assert upstream_head in (repo / "sync/upstream-state.json").read_text()
    assert _git(remote, "rev-parse", "refs/heads/main") == before_remote


@pytest.mark.parametrize("entry", ["console", "script"])
def test_push_preflight_checks_unchanged_upstream_too(tmp_path: Path, entry: str) -> None:
    repo, remote, _ = _checkout(tmp_path, current=True)
    _unsafe_checkout(repo, remote, "ahead")
    before_files = _files(repo)
    result = _run(repo, entry, "--commit", "--push")
    assert result.returncode == 2, result.stderr
    assert "--push requires" in result.stderr
    assert _files(repo) == before_files


@pytest.mark.parametrize("entry", ["console", "script"])
@pytest.mark.parametrize("multiple", [False, True])
def test_push_checks_actual_push_destination(tmp_path: Path, entry: str, multiple: bool) -> None:
    repo, remote, _ = _checkout(tmp_path)
    alternate = tmp_path / "other.git"
    _git(tmp_path, "init", "--bare", str(alternate))
    if multiple:
        _git(repo, "config", "--add", "remote.origin.pushurl", str(remote))
    _git(repo, "config", "--add", "remote.origin.pushurl", str(alternate))
    before_files = _files(repo)
    before_head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, entry, "--commit", "--push")

    assert result.returncode == 2, result.stderr
    assert "--push requires" in result.stderr
    assert "Traceback" not in result.stderr
    assert _files(repo) == before_files
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(remote, "rev-parse", "refs/heads/main") == before_head
    assert _git(alternate, "for-each-ref") == ""


@pytest.mark.parametrize("situation", ["feature", "ahead"])
def test_commit_helper_guards_checkpoint_before_writing(tmp_path: Path, situation: str) -> None:
    repo, remote, _ = _checkout(tmp_path)
    _unsafe_checkout(repo, remote, situation)
    (repo / "sync/generated/upstream-inventory.json").write_text("Candidate inventory.\n")
    before_files = _files(repo)
    before_head = _git(repo, "rev-parse", "HEAD")
    before_remote = _git(remote, "rev-parse", "refs/heads/main")

    with pytest.raises(ValueError, match="--push requires"):
        sync._commit_and_push(repo, "Candidate sync", True, checkpoint_state={"candidate": True})

    assert _files(repo) == before_files
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(remote, "rev-parse", "refs/heads/main") == before_remote


@pytest.mark.parametrize("change", ["branch", "remote"])
def test_publication_base_is_checked_again_after_verification(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, change: str,
) -> None:
    repo, remote, _ = _checkout(tmp_path)
    before_state = (repo / "sync/upstream-state.json").read_bytes()
    before_head = _git(repo, "rev-parse", "HEAD")
    before_index = _git(repo, "ls-files", "--stage")

    remote_after = before_head

    def change_base(root: Path) -> None:
        nonlocal remote_after
        if change == "branch":
            _git(root, "switch", "-c", "user-work-during-verification")
        else:
            # Advance the bare remote without updating the consumer's tracking ref.
            tree = _git(remote, "rev-parse", "refs/heads/main^{tree}")
            remote_after = _git(remote, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test",
                                "commit-tree", tree, "-p", before_head, "-m", "Concurrent remote work")
            _git(remote, "update-ref", "refs/heads/main", remote_after)

    monkeypatch.setattr(sync, "run_verification", change_base)
    with pytest.raises(ValueError, match="--push requires"):
        sync.sync_repo(repo, verify=True, commit=True, push=True)

    assert (repo / "sync/upstream-state.json").read_bytes() == before_state
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(repo, "ls-files", "--stage") == before_index
    assert _git(remote, "rev-parse", "refs/heads/main") == remote_after


@pytest.mark.parametrize("query", [1, 2])
@pytest.mark.parametrize("change", ["branch", "head", "push-url"])
def test_checkout_changes_during_remote_query_are_rejected(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, query: int, change: str,
) -> None:
    repo, remote, _ = _checkout(tmp_path)
    before_state = (repo / "sync/upstream-state.json").read_bytes()
    before_remote = _git(remote, "rev-parse", "refs/heads/main")
    real_run = sync._run
    queries = 0

    def change_during_query(command: list[str], *args, **kwargs):
        nonlocal queries
        result = real_run(command, *args, **kwargs)
        if command[:3] == ["git", "ls-remote", "--exit-code"]:
            queries += 1
            if queries == query:
                if change == "push-url":
                    _git(repo, "config", "remote.origin.pushurl", str(tmp_path / "changed-origin.git"))
                else:
                    if change == "branch":
                        _git(repo, "switch", "-c", "user-work-during-query")
                    (repo / "unrelated.txt").write_text("User work during remote query.\n")
                    _git(repo, "add", "unrelated.txt")
                    _git(repo, "commit", "-m", "User work during remote query")
        return result

    monkeypatch.setattr(sync, "_run", change_during_query)
    with pytest.raises(ValueError, match="--push requires"):
        sync.sync_repo(repo, commit=True, push=True)

    assert queries == query
    assert (repo / "sync/upstream-state.json").read_bytes() == before_state
    assert _git(remote, "rev-parse", "refs/heads/main") == before_remote
    assert _git(repo, "diff", "--cached", "--name-only") == ""


def test_chained_url_rewrites_cannot_verify_a_different_remote(tmp_path: Path) -> None:
    repo, remote, _ = _checkout(tmp_path)
    before_remote = _git(remote, "rev-parse", "refs/heads/main")
    (repo / "unrelated.txt").write_text("Unpublished user work.\n")
    _git(repo, "add", "unrelated.txt")
    _git(repo, "commit", "-m", "Unpublished user work")
    alternate = tmp_path / "other.git"
    _git(tmp_path, "init", "--bare", str(alternate))
    _git(repo, "push", str(alternate), "HEAD:main")
    _git(repo, "remote", "set-url", "origin", "fixture:consumer")
    _git(repo, "config", f"url.{remote}.insteadOf", "fixture:consumer")
    _git(repo, "config", f"url.{alternate}.insteadOf", str(remote))
    before_files = _files(repo)
    before_head = _git(repo, "rev-parse", "HEAD")

    result = _run(repo, "console", "--commit", "--push")

    assert result.returncode == 2, result.stderr
    assert "--push requires" in result.stderr
    assert _files(repo) == before_files
    assert _git(repo, "rev-parse", "HEAD") == before_head
    assert _git(remote, "rev-parse", "refs/heads/main") == before_remote


def test_single_stable_url_rewrite_can_publish(tmp_path: Path) -> None:
    repo, remote, upstream_head = _checkout(tmp_path)
    before_head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "remote", "set-url", "origin", "fixture:consumer")
    _git(repo, "config", f"url.{remote}.insteadOf", "fixture:consumer")

    result = _run(repo, "console", "--commit", "--push")

    assert result.returncode == 0, result.stderr
    assert _git(repo, "rev-parse", "HEAD") != before_head
    assert _git(remote, "rev-parse", "refs/heads/main") == _git(repo, "rev-parse", "HEAD")
    assert upstream_head in (repo / "sync/upstream-state.json").read_text()
