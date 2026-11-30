#!/usr/bin/env python3
"""Automated verification for R21-T044: tested usage example for repo_create."""

import configparser
import doctest
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import libwyag  # noqa: E402

WYAG = ROOT / "wyag"
EVIDENCE_PATH = ROOT / "work" / "R21-T044" / "evidence.json"


def verify_repo_layout(repo_path: Path):
    gitdir = repo_path / ".git"
    for rel_dir in ("branches", "objects", "refs/heads", "refs/tags"):
        assert (gitdir / rel_dir).is_dir(), f"Missing directory: {rel_dir}"

    head = (gitdir / "HEAD").read_text(encoding="utf-8")
    assert head == "ref: refs/heads/master\n", f"Unexpected HEAD: {head!r}"

    desc = (gitdir / "description").read_text(encoding="utf-8")
    assert "Unnamed repository" in desc, f"Unexpected description: {desc!r}"

    cfg = configparser.ConfigParser()
    cfg.read(gitdir / "config", encoding="utf-8")
    assert cfg.get("core", "repositoryformatversion") == "0"
    assert cfg.get("core", "filemode") == "false"
    assert cfg.get("core", "bare") == "false"


def case_docstring_and_new_path():
    finder = doctest.DocTestFinder()
    runner = doctest.DocTestRunner(verbose=False)
    tests = finder.find(libwyag.repo_create, name="repo_create", globs=dict(libwyag.__dict__))
    for t in tests:
        runner.run(t)
    res = runner.summarize(verbose=False)
    assert res.attempted >= 1 and res.failed == 0, f"Doctest failed: {res}"

    with tempfile.TemporaryDirectory() as tmp:
        repo_path = Path(tmp) / "nested" / "new-repo"
        repo = libwyag.repo_create(str(repo_path))
        assert Path(repo.worktree) == repo_path
        verify_repo_layout(repo_path)

        reloaded = libwyag.GitRepository(str(repo_path))
        assert Path(reloaded.gitdir) == repo_path / ".git"

        git_check = subprocess.run(
            ["git", "-C", str(repo_path), "rev-parse", "--is-inside-work-tree"],
            capture_output=True,
            text=True,
            check=True,
        )
        assert git_check.stdout.strip() == "true"

    return {
        "name": "success_docstring_and_new_path",
        "status": "PASS",
        "exit_code": 0,
        "details": {
            "doctest_attempted": res.attempted,
            "doctest_failed": res.failed,
            "git_rev_parse": "true",
        },
    }


def case_existing_empty_dir_and_cli_parity():
    with tempfile.TemporaryDirectory() as tmp:
        empty_dir = Path(tmp) / "empty-dir"
        empty_dir.mkdir()
        libwyag.repo_create(str(empty_dir))
        verify_repo_layout(empty_dir)

        cli_dir = Path(tmp) / "cli-repo"
        proc = subprocess.run(
            [sys.executable, str(WYAG), "init", str(cli_dir)],
            capture_output=True,
            text=True,
        )
        assert proc.returncode == 0, f"wyag init failed: {proc.stderr}"
        verify_repo_layout(cli_dir)

        assert (empty_dir / ".git" / "HEAD").read_text() == (cli_dir / ".git" / "HEAD").read_text()
        assert (empty_dir / ".git" / "config").read_text() == (cli_dir / ".git" / "config").read_text()

    return {
        "name": "success_existing_empty_dir_and_cli_parity",
        "status": "PASS",
        "exit_code": 0,
        "details": {"wyag_init_exit": proc.returncode},
    }


def case_failure_not_dir_and_non_empty_gitdir():
    with tempfile.TemporaryDirectory() as tmp:
        file_path = Path(tmp) / "not-a-dir"
        file_path.write_text("hello\n", encoding="utf-8")

        file_err = None
        try:
            libwyag.repo_create(str(file_path))
        except Exception as exc:
            file_err = str(exc)
        assert file_err and "is not a directory!" in file_err, f"Expected dir error, got: {file_err!r}"

        cli_fail = subprocess.run(
            [sys.executable, str(WYAG), "init", str(file_path)],
            capture_output=True,
            text=True,
        )
        assert cli_fail.returncode != 0, "Expected non-zero exit from wyag init on regular file"

        existing_repo = Path(tmp) / "already-init"
        libwyag.repo_create(str(existing_repo))
        non_empty_err = None
        try:
            libwyag.repo_create(str(existing_repo))
        except Exception as exc:
            non_empty_err = str(exc)
        assert non_empty_err and "is not empty!" in non_empty_err, (
            f"Expected non-empty error, got: {non_empty_err!r}"
        )

    return {
        "name": "failure_not_dir_and_non_empty_gitdir",
        "status": "PASS",
        "exit_code": cli_fail.returncode,
        "details": {
            "not_a_directory_error": file_err,
            "not_empty_error": non_empty_err,
            "wyag_init_file_exit": cli_fail.returncode,
        },
    }


def main():
    cases = [
        case_docstring_and_new_path(),
        case_existing_empty_dir_and_cli_parity(),
        case_failure_not_dir_and_non_empty_gitdir(),
    ]
    evidence = {
        "task_id": "R21-T044",
        "symbol": "repo_create",
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "passed": all(c["status"] == "PASS" for c in cases),
        "cases": cases,
    }
    EVIDENCE_PATH.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(f"PASS: {len(cases)} cases executed and verified.")
    for c in cases:
        print(f"- [{c['status']}] {c['name']} (exit={c['exit_code']})")
    print(f"Evidence saved to {EVIDENCE_PATH.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
