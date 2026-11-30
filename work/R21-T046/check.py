#!/usr/bin/env python3
from datetime import datetime, timezone, timedelta
import hashlib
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


def run_cmd(cmd, cwd, env):
    proc = subprocess.run(
        cmd,
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    return {
        "args": cmd,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def snapshot_git_state(repo_dir: Path):
    git_dir = repo_dir / ".git"
    objects = sorted(
        str(p.relative_to(git_dir / "objects"))
        for p in (git_dir / "objects").rglob("*")
        if p.is_file() and p.parent.name not in ("info", "pack")
    )
    refs = {}
    for p in sorted((git_dir / "refs").rglob("*")):
        if p.is_file():
            refs[str(p.relative_to(git_dir))] = p.read_text(encoding="utf-8").strip()
    index_path = git_dir / "index"
    index_sha256 = hashlib.sha256(index_path.read_bytes()).hexdigest() if index_path.exists() else None
    return {
        "objects": objects,
        "refs": refs,
        "index_sha256": index_sha256,
    }


def get_tool_versions(env):
    tools = {}
    for name, cmd in [
        ("python3", ["python3", "--version"]),
        ("git", ["git", "--version"]),
        ("make", ["make", "--version"]),
        ("emacs", ["emacs", "--version"]),
    ]:
        res = run_cmd(cmd, REPO_ROOT, env)
        tools[name] = (res["stdout"] or res["stderr"]).splitlines()[0] if res["returncode"] == 0 else "unavailable"
    return tools


def main():
    wyag_bin = REPO_ROOT / "wyag"
    if not wyag_bin.exists():
        raise AssertionError(f"Generated binary not found at {wyag_bin}; run 'make program' first.")

    cases_executed = 0
    report = {
        "task": "R21-T046",
        "item": "commit_create",
        "cases": [],
    }

    with tempfile.TemporaryDirectory(prefix="r21_t046_isolated_") as tmp:
        tmp_root = Path(tmp)
        isolated_home = tmp_root / "home"
        isolated_home.mkdir()

        env = os.environ.copy()
        env["HOME"] = str(isolated_home)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["TZ"] = "UTC"
        env["GIT_AUTHOR_NAME"] = "R21-T046 Tester"
        env["GIT_AUTHOR_EMAIL"] = "r21-t046@example.com"
        env["GIT_AUTHOR_DATE"] = "2026-01-01 00:00:00 +0000"
        env["GIT_COMMITTER_NAME"] = "R21-T046 Tester"
        env["GIT_COMMITTER_EMAIL"] = "r21-t046@example.com"
        env["GIT_COMMITTER_DATE"] = "2026-01-01 00:00:00 +0000"

        report["tool_versions"] = get_tool_versions(env)

        # Case 1: Native test suite
        native_res = run_cmd(["./wyag-tests.sh"], REPO_ROOT, env)
        cases_executed += 1
        report["cases"].append({
            "name": "native_wyag_tests_sh",
            "result": native_res,
            "passed": native_res["returncode"] == 0,
        })
        assert native_res["returncode"] == 0, f"wyag-tests.sh failed: {native_res['stderr']}"

        # Case 2: Characterization & Git CLI comparison with required fixtures
        repo_dir = tmp_root / "sample_repo"
        repo_dir.mkdir()
        assert run_cmd([str(wyag_bin), "init", "."], repo_dir, env)["returncode"] == 0

        # notes.txt containing "alpha\n" and a second file whose name contains a space
        notes_file = repo_dir / "notes.txt"
        notes_file.write_bytes(b"alpha\n")
        spaced_file = repo_dir / "second file.txt"
        spaced_file.write_bytes(b"beta\n")

        # Initial commit via Git CLI to establish baseline tree & state
        assert run_cmd(["git", "add", "notes.txt", "second file.txt"], repo_dir, env)["returncode"] == 0
        assert run_cmd(["git", "commit", "--no-gpg-sign", "-m", "Initial commit"], repo_dir, env)["returncode"] == 0

        # One staged change and one unstaged change
        notes_file.write_bytes(b"alpha\nstaged-change\n")
        assert run_cmd(["git", "add", "notes.txt"], repo_dir, env)["returncode"] == 0
        spaced_file.write_bytes(b"beta\nunstaged-change\n")

        before_state = snapshot_git_state(repo_dir)
        git_head = run_cmd(["git", "rev-parse", "HEAD"], repo_dir, env)["stdout"].strip()
        git_tree = run_cmd(["git", "write-tree"], repo_dir, env)["stdout"].strip()

        fixed_ts = datetime(2026, 1, 1, 0, 0, 0, tzinfo=timezone(timedelta(0)))
        author_str = "R21-T046 Tester <r21-t046@example.com>"

        prev_cwd = os.getcwd()
        try:
            os.chdir(repo_dir)
            repo_obj = libwyag.repo_find()
            wyag_index = libwyag.index_read(repo_obj)
            wyag_tree = libwyag.tree_from_index(repo_obj, wyag_index)
            assert wyag_tree == git_tree, f"Tree mismatch: {wyag_tree} != {git_tree}"

            # Root commit (parent=None)
            root_commit_sha = libwyag.commit_create(
                repo_obj, wyag_tree, None, author_str, fixed_ts, "  Root commit message  "
            )
            # Child commit (parent=git_head)
            child_commit_sha = libwyag.commit_create(
                repo_obj, wyag_tree, git_head, author_str, fixed_ts, "  Child commit message  "
            )
        finally:
            os.chdir(prev_cwd)

        # Verify created commit objects with Git CLI (git cat-file & git fsck)
        git_root_cat = run_cmd(["git", "cat-file", "-p", root_commit_sha], repo_dir, env)
        git_child_cat = run_cmd(["git", "cat-file", "-p", child_commit_sha], repo_dir, env)
        after_state = snapshot_git_state(repo_dir)
        git_fsck = run_cmd(["git", "fsck", "--full"], repo_dir, env)

        local_offset = int(fixed_ts.astimezone().utcoffset().total_seconds())
        tz_str = f"{'+' if local_offset > 0 else '-'}{local_offset // 3600:02d}{(local_offset % 3600) // 60:02d}"
        expected_root_payload = (
            f"tree {git_tree}\n"
            f"author {author_str} 1767225600 {tz_str}\n"
            f"committer {author_str} 1767225600 {tz_str}\n"
            f"\nRoot commit message\n"
        )
        expected_child_payload = (
            f"tree {git_tree}\n"
            f"parent {git_head}\n"
            f"author {author_str} 1767225600 {tz_str}\n"
            f"committer {author_str} 1767225600 {tz_str}\n"
            f"\nChild commit message\n"
        )

        success_passed = (
            git_root_cat["returncode"] == 0
            and git_child_cat["returncode"] == 0
            and git_root_cat["stdout"] == expected_root_payload
            and git_child_cat["stdout"] == expected_child_payload
            and before_state["refs"] == after_state["refs"]
            and len(after_state["objects"]) == len(before_state["objects"]) + 3 and git_fsck["returncode"] == 0
        )

        cases_executed += 1
        report["cases"].append({
            "name": "commit_create_root_and_child_characterization",
            "inputs": {
                "tree": git_tree,
                "parent_root": None,
                "parent_child": git_head,
                "author": author_str,
                "timestamp": fixed_ts.isoformat(),
            },
            "expected": {
                "root_payload": expected_root_payload,
                "child_payload": expected_child_payload,
            },
            "actual": {
                "root_commit_sha": root_commit_sha,
                "child_commit_sha": child_commit_sha,
                "git_root_cat": git_root_cat,
                "git_child_cat": git_child_cat,
                "git_fsck_returncode": git_fsck["returncode"],
            },
            "before_state": before_state,
            "after_state": after_state,
            "passed": success_passed,
        })
        assert success_passed, f"Success case failed: {json.dumps(report['cases'][-1], indent=2)}"

        # Case 3: Documented failure/edge-state assertion (invalid non-datetime timestamp)
        prev_cwd = os.getcwd()
        edge_error = None
        try:
            os.chdir(repo_dir)
            repo_obj = libwyag.repo_find()
            libwyag.commit_create(repo_obj, git_tree, None, author_str, "not-a-datetime", "msg")
        except AttributeError as exc:
            edge_error = f"{type(exc).__name__}: {exc}"
        finally:
            os.chdir(prev_cwd)

        edge_passed = edge_error is not None and "AttributeError" in edge_error
        cases_executed += 1
        report["cases"].append({
            "name": "commit_create_invalid_timestamp_edge_failure",
            "inputs": {"timestamp": "not-a-datetime"},
            "expected": {"raises": "AttributeError"},
            "actual": {"error": edge_error},
            "passed": edge_passed,
        })
        assert edge_passed, "Edge failure case did not raise AttributeError as expected"

    assert cases_executed >= 2, "Zero-case or incomplete test run rejected."

    (WORK_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"All {cases_executed} checks passed. Evidence written to {WORK_DIR / 'report.json'}")


if __name__ == "__main__":
    main()
