#!/usr/bin/env python3
"""Focused check for R21-T052: log_graphviz argument boundaries."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import libwyag  # noqa: E402


def run(cmd, cwd, check=True):
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": "wyag-check",
        "GIT_AUTHOR_EMAIL": "wyag@example.com",
        "GIT_AUTHOR_DATE": "2020-01-01 00:00:00 +0000",
        "GIT_COMMITTER_NAME": "wyag-check",
        "GIT_COMMITTER_EMAIL": "wyag@example.com",
        "GIT_COMMITTER_DATE": "2020-01-01 00:00:00 +0000",
    })
    return subprocess.run(cmd, cwd=cwd, env=env, text=True, capture_output=True, check=check)


def main():
    results = []
    wyag_bin = str(ROOT / "wyag")

    native = run(["./wyag-tests.sh"], cwd=ROOT, check=False)
    assert native.returncode == 0, f"wyag-tests.sh failed: {native.stderr}"
    results.append({
        "case": "native_wyag_tests",
        "command": "./wyag-tests.sh",
        "exit_code": native.returncode,
        "passed": True,
    })

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        repo_dir = tmp_path / "repo"
        run(["git", "init", str(repo_dir)], cwd=tmp_path)

        notes = repo_dir / "notes.txt"
        notes.write_text("alpha\n", encoding="utf-8")
        spaced = repo_dir / "space file.txt"
        spaced.write_text("beta\n", encoding="utf-8")

        run(["git", "add", "notes.txt", "space file.txt"], cwd=repo_dir)
        run(["git", "commit", "--no-gpg-sign", "-m", "first commit"], cwd=repo_dir)
        first_sha = run(["git", "rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()

        notes.write_text("alpha\nsecond\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], cwd=repo_dir)
        run(["git", "commit", "--no-gpg-sign", "-m", "second commit"], cwd=repo_dir)
        head_sha = run(["git", "rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()

        # Staged change and unstaged change in worktree
        notes.write_text("alpha\nsecond\nstaged\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], cwd=repo_dir)
        spaced.write_text("beta\nunstaged\n", encoding="utf-8")

        git_commits = run(["git", "log", "--format=%H"], cwd=repo_dir).stdout.strip().splitlines()
        assert git_commits == [head_sha, first_sha]

        # Case A: Minimum accepted CLI args (`wyag log` defaults to HEAD)
        cli_default = run([wyag_bin, "log"], cwd=repo_dir)
        assert f"c_{head_sha}" in cli_default.stdout
        assert f"c_{first_sha}" in cli_default.stdout
        assert f"c_{head_sha} -> c_{first_sha};" in cli_default.stdout
        results.append({
            "case": "cli_log_minimum_no_args",
            "command": "wyag log",
            "exit_code": cli_default.returncode,
            "expected_commits": git_commits,
            "passed": True,
        })

        # Case B: Optional commit argument (`wyag log <first_sha>`) + direct log_graphviz
        cli_opt = run([wyag_bin, "log", first_sha], cwd=repo_dir)
        assert f"c_{first_sha}" in cli_opt.stdout
        assert f"c_{head_sha}" not in cli_opt.stdout

        repo = libwyag.repo_find(str(repo_dir))
        buf = io.StringIO()
        seen = set()
        with contextlib.redirect_stdout(buf):
            libwyag.log_graphviz(repo, head_sha, seen)
        assert seen == {head_sha, first_sha}
        assert "first commit" in buf.getvalue() and "second commit" in buf.getvalue()
        results.append({
            "case": "log_graphviz_optional_commit_arg",
            "args": ["repo", first_sha, "set()"],
            "cli_command": f"wyag log {first_sha}",
            "seen_count": len(seen),
            "passed": True,
        })

        # Case C: Documented invalid combinations
        cli_invalid = run([wyag_bin, "log", "HEAD", "extra"], cwd=repo_dir, check=False)
        assert cli_invalid.returncode != 0, "Expected non-zero exit for extra positional arg"
        try:
            libwyag.log_graphviz(repo, head_sha)
            raise AssertionError("Expected TypeError when seen is omitted")
        except TypeError as exc:
            results.append({
                "case": "log_graphviz_invalid_args",
                "cli_command": "wyag log HEAD extra",
                "cli_exit_code": cli_invalid.returncode,
                "python_exception": type(exc).__name__,
                "passed": True,
            })

    versions = {
        "python": sys.version.split()[0],
        "git": run(["git", "--version"], cwd=ROOT).stdout.strip(),
        "emacs": run(["emacs", "--version"], cwd=ROOT).stdout.splitlines()[0],
    }

    evidence = {
        "task": "R21-T052",
        "item": "log_graphviz",
        "tool_versions": versions,
        "results": results,
    }
    out_file = Path(__file__).parent / "evidence.json"
    out_file.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
