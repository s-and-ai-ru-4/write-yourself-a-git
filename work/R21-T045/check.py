#!/usr/bin/env python3
"""Focused verification for R21-T045: ref_list usage example and state parity."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
WORK_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(REPO_ROOT))

import libwyag  # noqa: E402


def isolated_env():
    env = os.environ.copy()
    env.update({
        "GIT_AUTHOR_NAME": "Test Author",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test Author",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": "2026-01-01T00:00:00Z",
        "GIT_COMMITTER_DATE": "2026-01-01T00:00:00Z",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "PYTHONPATH": str(REPO_ROOT),
    })
    return env


def run_cmd(args, cwd, env):
    proc = subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
    )
    return {
        "args": args,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def tool_version(cmd):
    res = subprocess.run(cmd, text=True, capture_output=True)
    line = (res.stdout or res.stderr).strip().splitlines()
    return line[0] if line else "unknown"


def main():
    env = isolated_env()
    wyag_bin = [sys.executable, str(REPO_ROOT / "wyag")]
    evidence = {
        "task": "R21-T045",
        "item": "ref_list",
        "tool_versions": {
            "python3": tool_version([sys.executable, "--version"]),
            "git": tool_version(["git", "--version"]),
            "emacs": tool_version(["emacs", "--version"]),
        },
        "inputs": {
            "notes.txt": "alpha\n",
            "space_file": "space file.txt",
            "staged_append": "staged\n",
            "unstaged_append": "unstaged\n",
        },
        "cases": [],
    }

    with tempfile.TemporaryDirectory(prefix="r21_t045_") as tmp:
        repo_dir = Path(tmp) / "repo"
        repo_dir.mkdir()
        outside_dir = Path(tmp) / "not_a_repo"
        outside_dir.mkdir()

        # Setup isolated repo with notes.txt, a filename with a space, commit
        for cmd in [
            ["git", "init", "-b", "main"],
            ["git", "config", "user.name", "Test Author"],
            ["git", "config", "user.email", "test@example.com"],
        ]:
            r = run_cmd(cmd, repo_dir, env)
            assert r["returncode"] == 0, f"Setup failed: {r}"

        (repo_dir / "notes.txt").write_text("alpha\n", encoding="utf-8")
        (repo_dir / "space file.txt").write_text("beta\n", encoding="utf-8")

        for cmd in [
            ["git", "add", "notes.txt", "space file.txt"],
            ["git", "commit", "-m", "Initial commit"],
        ]:
            r = run_cmd(cmd, repo_dir, env)
            assert r["returncode"] == 0, f"Commit failed: {r}"

        # Before state: right after initial commit
        repo = libwyag.repo_find(str(repo_dir))
        refs_before = libwyag.ref_list(repo)
        git_rev = run_cmd(["git", "rev-parse", "refs/heads/main"], repo_dir, env)
        assert git_rev["returncode"] == 0, git_rev
        head_sha = git_rev["stdout"].strip()

        # Create one staged change and one unstaged change
        with (repo_dir / "notes.txt").open("a", encoding="utf-8") as f:
            f.write("staged\n")
        r_stage = run_cmd(["git", "add", "notes.txt"], repo_dir, env)
        assert r_stage["returncode"] == 0, r_stage

        with (repo_dir / "space file.txt").open("a", encoding="utf-8") as f:
            f.write("unstaged\n")

        # After state: refs, index, objects, status
        refs_after = libwyag.ref_list(repo)
        git_show_ref = run_cmd(["git", "show-ref"], repo_dir, env)
        wyag_show_ref = run_cmd(wyag_bin + ["show-ref"], repo_dir, env)
        git_status = run_cmd(["git", "status", "--porcelain"], repo_dir, env)
        git_ls_stage = run_cmd(["git", "ls-files", "--stage"], repo_dir, env)

        # Case 1 (Success): Documentation usage example + parity with Git CLI
        expected_refs = {"heads": {"main": head_sha}, "tags": {}}
        assert refs_before == expected_refs, f"Expected {expected_refs}, got {refs_before}"
        assert refs_after == expected_refs, f"Refs drifted after staged/unstaged changes: {refs_after}"
        assert git_show_ref["returncode"] == 0, git_show_ref
        assert wyag_show_ref["returncode"] == 0, wyag_show_ref
        assert wyag_show_ref["stdout"] == git_show_ref["stdout"], (
            f"show-ref mismatch:\nwyag={wyag_show_ref['stdout']!r}\ngit={git_show_ref['stdout']!r}"
        )

        # Compare index entries and object hashes against Git CLI
        wyag_index = {e.name: e.sha for e in libwyag.index_read(repo).entries}
        git_index = {}
        for line in git_ls_stage["stdout"].strip().splitlines():
            meta, fname = line.split("\t", 1)
            git_index[fname] = meta.split()[1]
        assert wyag_index == git_index, f"Index mismatch: wyag={wyag_index} git={git_index}"
        assert "M  notes.txt" in git_status["stdout"], f"Expected staged change: {git_status}"
        assert ' M "space file.txt"' in git_status["stdout"] or " M space file.txt" in git_status["stdout"], (
            f"Expected unstaged change: {git_status}"
        )

        # Verify docstring exists on libwyag.ref_list
        assert libwyag.ref_list.__doc__ and "Usage example" in libwyag.ref_list.__doc__, (
            "Usage example docstring missing from libwyag.ref_list"
        )

        evidence["cases"].append({
            "name": "success_ref_list_and_show_ref_parity",
            "status": "PASS",
            "args": wyag_show_ref["args"],
            "exit_status": wyag_show_ref["returncode"],
            "before_state": {"ref_list": refs_before},
            "after_state": {
                "ref_list": refs_after,
                "git_status_porcelain": git_status["stdout"].splitlines(),
                "index_shas": wyag_index,
            },
            "expected": {
                "ref_list": expected_refs,
                "show_ref_stdout": git_show_ref["stdout"].strip(),
                "index_shas": git_index,
            },
            "actual": {
                "ref_list": refs_after,
                "show_ref_stdout": wyag_show_ref["stdout"].strip(),
                "index_shas": wyag_index,
            },
        })

        # Case 2 (Success): Nested refs recursion with a lightweight tag
        tag_before = libwyag.ref_list(repo)
        r_tag = run_cmd(["git", "tag", "v1.0"], repo_dir, env)
        assert r_tag["returncode"] == 0, r_tag
        tag_after = libwyag.ref_list(repo)
        git_show_ref_2 = run_cmd(["git", "show-ref"], repo_dir, env)
        wyag_show_ref_2 = run_cmd(wyag_bin + ["show-ref"], repo_dir, env)

        expected_tag_refs = {"heads": {"main": head_sha}, "tags": {"v1.0": head_sha}}
        assert tag_after == expected_tag_refs, f"Expected {expected_tag_refs}, got {tag_after}"
        assert wyag_show_ref_2["returncode"] == 0, wyag_show_ref_2
        assert wyag_show_ref_2["stdout"] == git_show_ref_2["stdout"], (
            f"Tagged show-ref mismatch:\nwyag={wyag_show_ref_2['stdout']!r}\ngit={git_show_ref_2['stdout']!r}"
        )

        evidence["cases"].append({
            "name": "success_nested_tag_ref",
            "status": "PASS",
            "args": wyag_show_ref_2["args"],
            "exit_status": wyag_show_ref_2["returncode"],
            "before_state": {"ref_list": tag_before},
            "after_state": {"ref_list": tag_after},
            "expected": {
                "ref_list": expected_tag_refs,
                "show_ref_stdout": git_show_ref_2["stdout"].strip(),
            },
            "actual": {
                "ref_list": tag_after,
                "show_ref_stdout": wyag_show_ref_2["stdout"].strip(),
            },
        })

        # Case 3 (Failure / Edge-state): missing refs path & non-repo invocation
        missing_path = str(repo_dir / "nonexistent_refs_dir")
        raised_error = None
        try:
            libwyag.ref_list(repo, path=missing_path)
        except FileNotFoundError as exc:
            raised_error = type(exc).__name__
        assert raised_error == "FileNotFoundError", f"Expected FileNotFoundError, got {raised_error}"

        outside_res = run_cmd(wyag_bin + ["show-ref"], outside_dir, env)
        assert outside_res["returncode"] != 0, f"Expected non-zero exit outside repo: {outside_res}"

        evidence["cases"].append({
            "name": "failure_missing_path_and_outside_repo",
            "status": "PASS",
            "args": outside_res["args"],
            "exit_status": outside_res["returncode"],
            "before_state": {"missing_path": missing_path, "cwd": str(outside_dir)},
            "after_state": {
                "ref_list_exception": raised_error,
                "stderr_snippet": outside_res["stderr"].strip().splitlines()[-1] if outside_res["stderr"].strip() else "",
            },
            "expected": {"ref_list_exception": "FileNotFoundError", "outside_exit_nonzero": True},
            "actual": {"ref_list_exception": raised_error, "outside_exit_nonzero": outside_res["returncode"] != 0},
        })

    assert len(evidence["cases"]) >= 2, "Zero-case or insufficient test run rejected"

    WORK_DIR.mkdir(parents=True, exist_ok=True)
    out_file = WORK_DIR / "evidence.json"
    out_file.write_text(json.dumps(evidence, indent=2) + "\n", encoding="utf-8")

    print(f"PASS: {len(evidence['cases'])} cases executed and verified.")
    for case in evidence["cases"]:
        print(f"  - [{case['status']}] {case['name']} (exit={case['exit_status']})")
    print(f"Evidence saved to {out_file.relative_to(REPO_ROOT)}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAIL: {exc}", file=sys.stderr)
        sys.exit(1)
