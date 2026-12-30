from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "generate_report.py"
SUMMARY = b'{"goal": "Lead generation", "score": 88, "grade": "B"}\n'


def run_report(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=cwd,
        env={**os.environ, "PYTHONPATH": str(ROOT / "src")},
        text=True,
        capture_output=True,
        timeout=30,
    )


@pytest.mark.parametrize(
    "alias",
    ["direct", "relative", "input-symlink", "output-symlink", "hardlink", "directory-symlink"],
)
def test_report_script_preserves_summary_when_output_aliases_input(tmp_path: Path, alias: str) -> None:
    output = tmp_path / "output"
    output.mkdir()
    target = output / "ADS-REPORT.pdf"
    source = tmp_path / "summary.json"
    source.write_bytes(SUMMARY)
    if alias in {"direct", "relative"}:
        source.rename(target)
        source = target if alias == "direct" else Path("output") / target.name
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
    before = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    result = run_report(tmp_path, "--summary", str(source), "--output-dir", str(output))

    assert result.returncode == 2
    assert "overwrite input" in result.stderr
    assert "Traceback" not in result.stderr
    assert result.stdout == ""
    after = {path.relative_to(tmp_path): path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert after == before


@pytest.mark.parametrize("destination", ["separate", "same-directory", "default-directory"])
def test_report_script_writes_pdf_without_changing_summary(tmp_path: Path, destination: str) -> None:
    source = tmp_path / "summary.json"
    source.write_bytes(SUMMARY)
    output = tmp_path / "reports" if destination == "separate" else tmp_path
    args = ["--summary", str(source)]
    if destination != "default-directory":
        args.extend(["--output-dir", str(output)])

    result = run_report(tmp_path, *args)

    assert result.returncode == 0, result.stderr
    assert source.read_bytes() == SUMMARY
    assert (output / "ADS-REPORT.pdf").read_bytes().startswith(b"%PDF-")
    assert result.stdout.strip() == str(output / "ADS-REPORT.pdf") or (
        destination == "default-directory" and result.stdout.strip() == "ADS-REPORT.pdf"
    )
    assert result.stderr == ""
