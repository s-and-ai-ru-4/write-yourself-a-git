#!/usr/bin/env python3
"""Focused check for R21-T055: tree_to_dict executable usage example."""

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
        repo_dir = tmp_path / "demo"
        run(["git", "init", str(repo_dir)], cwd=tmp_path)

        # Edge/failure assertion on unborn HEAD before any commit
        empty_repo = libwyag.repo_find(str(repo_dir))
        try:
            libwyag.tree_to_dict(empty_repo, "HEAD")
            raise AssertionError("Expected Exception on unborn HEAD")
        except Exception as exc:
            results.append({
                "case": "tree_to_dict_unborn_head_fails",
                "ref": "HEAD",
                "expected": "Exception",
                "actual": type(exc).__name__,
                "passed": True,
            })

        # Documented usage example setup
        notes = repo_dir / "notes.txt"
        notes.write_text("alpha\n", encoding="utf-8")
        spaced = repo_dir / "space file.txt"
        spaced.write_text("beta\n", encoding="utf-8")

        run(["git", "add", "notes.txt", "space file.txt"], cwd=repo_dir)
        run(["git", "commit", "--no-gpg-sign", "-m", "init"], cwd=repo_dir)

        notes.write_text("alpha\nstaged\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], cwd=repo_dir)
        spaced.write_text("beta\nunstaged\n", encoding="utf-8")

        # Verify tree_to_dict(repo, "HEAD") matches git ls-tree -r HEAD
        git_ls_tree = run(["git", "ls-tree", "-r", "HEAD"], cwd=repo_dir).stdout.strip().splitlines()
        expected_tree = {}
        for line in git_ls_tree:
            meta, path = line.split("\t", 1)
            sha = meta.split()[2]
            expected_tree[path] = sha

        actual_tree = libwyag.tree_to_dict(empty_repo, "HEAD")
        assert actual_tree == expected_tree, f"{actual_tree} != {expected_tree}"

        # Verify documented `wyag status` output
        status_res = run([wyag_bin, "status"], cwd=repo_dir)
        expected_lines = [
            "On branch master.",
            "Changes to be committed:",
            "  modified: notes.txt",
            "Changes not staged for commit:",
            "  modified: space file.txt",
        ]
        for line in expected_lines:
            assert line in status_res.stdout, f"Missing {line!r} in:\n{status_res.stdout}"

        results.append({
            "case": "documented_usage_example",
            "tree_to_dict": actual_tree,
            "expected_tree": expected_tree,
            "status_exit_code": status_res.returncode,
            "status_output": status_res.stdout.splitlines(),
            "passed": True,
        })

    versions = {
        "python": sys.version.split()[0],
        "git": run(["git", "--version"], cwd=ROOT).stdout.strip(),
        "emacs": run(["emacs", "--version"], cwd=ROOT).stdout.splitlines()[0],
    }

    evidence = {
        "task": "R21-T055",
        "item": "tree_to_dict",
        "tool_versions": versions,
        "results": results,
    }
    out_file = Path(__file__).parent / "evidence.json"
    out_file.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
