#!/usr/bin/env python3
"""Focused check for R21-T050: object_read argument boundaries."""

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

    # 1. Native test suite check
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
        run(["git", "commit", "--no-gpg-sign", "-m", "init"], cwd=repo_dir)

        # Staged change and unstaged change
        notes.write_text("alpha\nstaged\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], cwd=repo_dir)
        spaced.write_text("beta\nunstaged\n", encoding="utf-8")

        git_sha = run(["git", "hash-object", "notes.txt"], cwd=repo_dir).stdout.strip()
        wyag_sha = run([wyag_bin, "hash-object", "-w", "notes.txt"], cwd=repo_dir).stdout.strip()
        assert wyag_sha == git_sha, f"SHA mismatch: {wyag_sha} != {git_sha}"

        repo = libwyag.repo_find(str(repo_dir))

        # Case A: Minimum accepted argument list object_read(repo, sha)
        obj = libwyag.object_read(repo, wyag_sha)
        assert obj is not None and obj.fmt == b"blob", f"Unexpected object: {obj}"
        assert obj.serialize() == b"alpha\nstaged\n", f"Unexpected content: {obj.serialize()}"
        git_cat = run(["git", "cat-file", "blob", git_sha], cwd=repo_dir).stdout
        assert git_cat == obj.serialize().decode("utf-8")
        results.append({
            "case": "object_read_minimum_valid",
            "args": ["repo", wyag_sha],
            "expected": "GitBlob('alpha\\nstaged\\n')",
            "actual": repr(obj.serialize()),
            "passed": True,
        })

        # Case B: Missing object edge case returns None
        missing = libwyag.object_read(repo, "0" * 40)
        assert missing is None, f"Expected None for missing sha, got {missing}"
        results.append({
            "case": "object_read_missing_sha",
            "args": ["repo", "0" * 40],
            "expected": "None",
            "actual": repr(missing),
            "passed": True,
        })

        # Case C: Documented invalid combinations
        try:
            libwyag.object_read(repo)
            raise AssertionError("Expected TypeError when sha is omitted")
        except TypeError as exc:
            results.append({
                "case": "object_read_missing_required_arg",
                "args": ["repo"],
                "expected": "TypeError",
                "actual": type(exc).__name__,
                "passed": True,
            })

        cli_invalid = run([wyag_bin, "cat-file", "blob"], cwd=repo_dir, check=False)
        assert cli_invalid.returncode != 0, "Expected non-zero exit for missing OBJECT arg"
        results.append({
            "case": "cli_cat_file_missing_object_arg",
            "command": "wyag cat-file blob",
            "exit_code": cli_invalid.returncode,
            "expected": "non-zero exit",
            "passed": True,
        })

    versions = {
        "python": sys.version.split()[0],
        "git": run(["git", "--version"], cwd=ROOT).stdout.strip(),
        "emacs": run(["emacs", "--version"], cwd=ROOT).stdout.splitlines()[0],
    }

    evidence = {
        "task": "R21-T050",
        "item": "object_read",
        "tool_versions": versions,
        "results": results,
    }
    out_file = Path(__file__).parent / "evidence.json"
    out_file.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
