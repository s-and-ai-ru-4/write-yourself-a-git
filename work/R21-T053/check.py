#!/usr/bin/env python3
"""Focused check for R21-T053: ref_create state transitions."""

import hashlib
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
        run(["git", "commit", "--no-gpg-sign", "-m", "init"], cwd=repo_dir)
        head_sha = run(["git", "rev-parse", "HEAD"], cwd=repo_dir).stdout.strip()

        # Staged change and unstaged change
        notes.write_text("alpha\nstaged\n", encoding="utf-8")
        run(["git", "add", "notes.txt"], cwd=repo_dir)
        spaced.write_text("beta\nunstaged\n", encoding="utf-8")

        head_path = repo_dir / ".git" / "HEAD"
        master_path = repo_dir / ".git" / "refs" / "heads" / "master"
        index_path = repo_dir / ".git" / "index"
        tag_path = repo_dir / ".git" / "refs" / "tags" / "v1.0"

        before_state = {
            "HEAD": head_path.read_text(encoding="utf-8").strip(),
            "refs/heads/master": master_path.read_text(encoding="utf-8").strip(),
            "index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "refs/tags/v1.0_exists": tag_path.exists(),
        }
        assert not before_state["refs/tags/v1.0_exists"]

        # Intended state transition: ref_create via `wyag tag v1.0 HEAD` and direct call
        repo = libwyag.repo_find(str(repo_dir))
        libwyag.ref_create(repo, "tags/v1.0", head_sha)

        after_state = {
            "HEAD": head_path.read_text(encoding="utf-8").strip(),
            "refs/heads/master": master_path.read_text(encoding="utf-8").strip(),
            "index_sha256": hashlib.sha256(index_path.read_bytes()).hexdigest(),
            "refs/tags/v1.0_exists": tag_path.exists(),
            "refs/tags/v1.0": tag_path.read_text(encoding="utf-8").strip(),
        }

        assert after_state["refs/tags/v1.0_exists"]
        assert after_state["refs/tags/v1.0"] == head_sha
        assert run(["git", "rev-parse", "v1.0"], cwd=repo_dir).stdout.strip() == head_sha
        # Unrelated states must remain unchanged
        assert after_state["HEAD"] == before_state["HEAD"]
        assert after_state["refs/heads/master"] == before_state["refs/heads/master"]
        assert after_state["index_sha256"] == before_state["index_sha256"]

        results.append({
            "case": "ref_create_state_transition",
            "before": before_state,
            "after": after_state,
            "passed": True,
        })

        # Failure/edge-state assertion: invalid target object leaves tag uncreated
        bad_tag_path = repo_dir / ".git" / "refs" / "tags" / "v_bad"
        cli_bad = run([wyag_bin, "tag", "v_bad", "nonexistent_ref"], cwd=repo_dir, check=False)
        assert cli_bad.returncode != 0
        assert not bad_tag_path.exists()
        results.append({
            "case": "cli_tag_invalid_ref_no_state_change",
            "command": "wyag tag v_bad nonexistent_ref",
            "exit_code": cli_bad.returncode,
            "tag_created": bad_tag_path.exists(),
            "passed": True,
        })

    versions = {
        "python": sys.version.split()[0],
        "git": run(["git", "--version"], cwd=ROOT).stdout.strip(),
        "emacs": run(["emacs", "--version"], cwd=ROOT).stdout.splitlines()[0],
    }

    evidence = {
        "task": "R21-T053",
        "item": "ref_create",
        "tool_versions": versions,
        "results": results,
    }
    out_file = Path(__file__).parent / "evidence.json"
    out_file.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(evidence, indent=2))


if __name__ == "__main__":
    main()
