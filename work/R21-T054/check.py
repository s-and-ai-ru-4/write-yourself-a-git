#!/usr/bin/env python3
"""Focused check for R21-T054: index_read path quoting and argument boundaries."""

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

        # Edge state: repository with no index yet
        repo = libwyag.repo_find(str(repo_dir))
        empty_idx = libwyag.index_read(repo)
        assert len(empty_idx.entries) == 0
        results.append({
            "case": "index_read_empty_repo",
            "expected_entries": 0,
            "actual_entries": len(empty_idx.entries),
            "passed": True,
        })

        notes = repo_dir / "notes.txt"
        notes.write_text("alpha\n", encoding="utf-8")
        spaced = repo_dir / "space file.txt"
        spaced.write_text("beta\n", encoding="utf-8")
        wild = repo_dir / "wild*.txt"
        wild.write_text("gamma\n", encoding="utf-8")
        unrelated = repo_dir / "wild_unrelated.txt"
        unrelated.write_text("do not stage\n", encoding="utf-8")

        run(["git", "add", "--", "notes.txt", "space file.txt"], cwd=repo_dir)
        run(["git", "commit", "--no-gpg-sign", "-m", "init"], cwd=repo_dir)

        # Stage wild*.txt via wyag add (quoted arg, no shell globbing) and leave unrelated unstaged
        run([wyag_bin, "add", "wild*.txt"], cwd=repo_dir)
        spaced.write_text("beta\nunstaged\n", encoding="utf-8")

        idx = libwyag.index_read(repo)
        entry_names = sorted(e.name for e in idx.entries)
        git_ls = sorted(run(["git", "ls-files"], cwd=repo_dir).stdout.strip().splitlines())
        wyag_ls = sorted(run([wyag_bin, "ls-files"], cwd=repo_dir).stdout.strip().splitlines())

        assert entry_names == ["notes.txt", "space file.txt", "wild*.txt"], f"Got {entry_names}"
        assert entry_names == git_ls == wyag_ls
        assert "wild_unrelated.txt" not in entry_names
        results.append({
            "case": "index_read_preserves_spaces_and_wildcards",
            "expected": ["notes.txt", "space file.txt", "wild*.txt"],
            "actual": entry_names,
            "unrelated_excluded": "wild_unrelated.txt" not in entry_names,
            "passed": True,
        })

        # Failure assertion: nonexistent wildcard path fails without touching unrelated files
        bad_add = run([wyag_bin, "add", "missing*.txt"], cwd=repo_dir, check=False)
        assert bad_add.returncode != 0
        idx_after = libwyag.index_read(repo)
        assert sorted(e.name for e in idx_after.entries) == entry_names
        results.append({
            "case": "cli_add_missing_wildcard_fails_safely",
            "command": "wyag add 'missing*.txt'",
            "exit_code": bad_add.returncode,
            "index_unchanged": True,
            "passed": True,
        })

    versions = {
        "python": sys.version.split()[0],
        "git": run(["git", "--version"], cwd=ROOT).stdout.strip(),
        "emacs": run(["emacs", "--version"], cwd=ROOT).stdout.splitlines()[0],
    }

    evidence = {
        "task": "R21-T054",
        "item": "index_read",
        "tool_versions": versions,
        "results": results,
    }
    out_file = Path(__file__).parent / "evidence.json"
    out_file.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
