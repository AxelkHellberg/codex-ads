from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest


pytestmark = pytest.mark.skipif(os.name != "posix", reason="The C locale must use ASCII for this regression.")

ROOT = Path(__file__).resolve().parents[1]


def _run_ascii(script: str, *args: str) -> None:
    env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "src"),
        "LC_ALL": "C",
        "PYTHONCOERCECLOCALE": "0",
        "PYTHONUTF8": "0",
    }
    result = subprocess.run(
        [sys.executable, "-c", script, *args], cwd=ROOT, env=env, capture_output=True,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")


def _git(root: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=root, text=True, encoding="utf-8", capture_output=True, check=True,
    ).stdout.strip()


def _upstream(root: Path, *, unicode_metadata: bool = False, unicode_commit: bool = False) -> str:
    root.mkdir()
    (root / ".claude-plugin").mkdir()
    (root / "skills" / "ads-google").mkdir(parents=True)
    (root / ".claude-plugin" / "plugin.json").write_text(
        json.dumps({"repository": "https://example.test/upstream", "version": "café" if unicode_metadata else "1.0"}, ensure_ascii=False),
        encoding="utf-8",
    )
    (root / "README.md").write_text("Use `/ads audit`.\n", encoding="utf-8")
    (root / "skills" / "ads-google" / "SKILL.md").write_text('---\ndescription: "Google review"\n---\n', encoding="utf-8")
    _git(root, "init", "-b", "main")
    _git(root, "config", "user.name", "Test")
    _git(root, "config", "user.email", "test@example.com")
    _git(root, "add", ".")
    _git(root, "commit", "-m", "Add café metadata" if unicode_commit else "Initial metadata")
    return _git(root, "rev-parse", "HEAD")


@pytest.mark.parametrize("reader", ["mapping", "state", "skills", "readme"])
def test_sync_readers_preserve_utf8_in_ascii_locale(tmp_path: Path, reader: str) -> None:
    (tmp_path / "metadata.json").write_text('{"label": "café"}', encoding="utf-8")
    (tmp_path / "README.md").write_text("Use `/ads café`.\n", encoding="utf-8")
    skill = tmp_path / "skills" / "ads-google"
    skill.mkdir(parents=True)
    (skill / "SKILL.md").write_text('---\ndescription: "Élan review"\n---\n', encoding="utf-8")
    _run_ascii(r'''
import locale
from pathlib import Path
import sys
from codex_ads import sync
assert locale.getpreferredencoding(False).lower() in {"ascii", "ansi_x3.4-1968"}
root = Path(sys.argv[1])
reader = sys.argv[2]
if reader == "mapping":
    assert sync.load_mapping(root / "metadata.json") == {"label": "caf\u00e9"}
elif reader == "state":
    assert sync.load_state(root / "metadata.json") == {"label": "caf\u00e9"}
elif reader == "skills":
    assert "\u00c9lan" in sync._skill_inventory(root)[0]["description"]
else:
    assert sync._readme_commands(root) == ["caf\u00e9"]
''', str(tmp_path), reader)


@pytest.mark.parametrize("field", ["metadata", "commit"])
def test_snapshot_preserves_utf8_metadata_and_git_text_in_ascii_locale(tmp_path: Path, field: str) -> None:
    head = _upstream(tmp_path / "upstream", unicode_metadata=field == "metadata", unicode_commit=field == "commit")
    _run_ascii(r'''
from pathlib import Path
import sys
from codex_ads.sync import collect_upstream_snapshot
snapshot = collect_upstream_snapshot(Path(sys.argv[1]), None, sys.argv[2])
if sys.argv[3] == "metadata":
    assert snapshot["upstream_version"] == "caf\u00e9"
else:
    assert "Add caf\u00e9 metadata" in snapshot["recent_commits"][0]
''', str(tmp_path / "upstream"), head, field)


def test_generated_sync_report_preserves_utf8_in_ascii_locale(tmp_path: Path) -> None:
    _run_ascii(r'''
from pathlib import Path
import sys
from codex_ads.sync import write_generated
root = Path(sys.argv[1])
write_generated(root, {
    "upstream_repo": "https://example.test/upstream", "head_sha": "abc123",
    "upstream_version": "caf\u00e9", "commands": ["\u00c9lan"],
    "recent_commits": ["abc123 Add caf\u00e9 metadata"],
    "changed_files": ["A\tcaf\u00e9.md"],
})
''', str(tmp_path))
    generated = tmp_path / "sync" / "generated"
    report = (generated / "upstream-sync-report.md").read_text(encoding="utf-8")
    assert "café" in report
    assert "Élan" in report
    assert "A\tcafé.md" in report
    assert json.loads((generated / "upstream-commands.json").read_text(encoding="utf-8")) == ["Élan"]


def test_git_quoted_non_utf8_filename_remains_supported_in_ascii_locale(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream"
    previous = _upstream(upstream)
    _git(upstream, "config", "core.quotePath", "true")
    with open(os.fsencode(upstream) + b"/asset-\xff.txt", "wb") as stream:
        stream.write(b"placeholder\n")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-m", "Add asset")
    head = _git(upstream, "rev-parse", "HEAD")
    # This change retains Git's existing quoted name-status records. Exact binary
    # filename decoding belongs to the separate filename-inventory change.
    _run_ascii(r'''
from pathlib import Path
import sys
from codex_ads.sync import collect_upstream_snapshot
snapshot = collect_upstream_snapshot(Path(sys.argv[1]), sys.argv[2], sys.argv[3])
assert snapshot["changed_files"] == [r'A\t"asset-\377.txt"'.replace(r'\t', '\t')]
''', str(upstream), previous, head)


def test_cli_sync_preserves_utf8_metadata_in_ascii_locale(tmp_path: Path) -> None:
    upstream = tmp_path / "upstream"
    _upstream(upstream, unicode_metadata=True, unicode_commit=True)
    (upstream / "README.md").write_text("Use `/ads café`.\n", encoding="utf-8")
    (upstream / "skills" / "ads-google" / "SKILL.md").write_text('---\ndescription: "Élan review"\n---\n', encoding="utf-8")
    _git(upstream, "add", ".")
    _git(upstream, "commit", "-m", "Add Élan commands")
    head = _git(upstream, "rev-parse", "HEAD")
    repo = tmp_path / "repo"
    (repo / "sync").mkdir(parents=True)
    (repo / "sync" / "upstream-map.yaml").write_text('{"rules": [], "label": "café"}', encoding="utf-8")
    (repo / "sync" / "upstream-state.json").write_text(json.dumps({
        "upstream_repo": str(upstream), "tracked_branch": "main", "last_synced_sha": None, "label": "Élan",
    }, ensure_ascii=False), encoding="utf-8")
    _run_ascii(r'''
from pathlib import Path
import sys
from codex_ads.cli import main
import os
os.chdir(sys.argv[1])
sys.argv = ["codex-ads", "sync"]
main()
''', str(repo))
    generated = repo / "sync" / "generated"
    inventory = json.loads((generated / "upstream-inventory.json").read_text(encoding="utf-8"))
    assert inventory["head_sha"] == head
    assert inventory["upstream_version"] == "café"
    assert inventory["commands"] == ["café"]
    assert "Élan" in inventory["skills"][0]["description"]
    assert any("Élan commands" in commit for commit in inventory["recent_commits"])
    report = (generated / "upstream-sync-report.md").read_text(encoding="utf-8")
    assert "café" in report
    assert "Élan commands" in report
    state = json.loads((repo / "sync" / "upstream-state.json").read_text(encoding="utf-8"))
    assert state["last_synced_sha"] == head
    assert state["label"] == "Élan"
