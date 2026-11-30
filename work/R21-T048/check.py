#!/usr/bin/env python3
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
    index_version = int.from_bytes(index_path.read_bytes()[4:8], "big") if index_path.exists() else None
    index_sha256 = hashlib.sha256(index_path.read_bytes()).hexdigest() if index_path.exists() else None
    return {
        "objects": objects,
        "refs": refs,
        "index_version": index_version,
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
        "task": "R21-T048",
        "item": "index_read",
        "cases": [],
    }

    with tempfile.TemporaryDirectory(prefix="r21_t048_isolated_") as tmp:
        tmp_root = Path(tmp)
        isolated_home = tmp_root / "home"
        isolated_home.mkdir()

        env = os.environ.copy()
        env["HOME"] = str(isolated_home)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_AUTHOR_NAME"] = "R21-T048 Tester"
        env["GIT_AUTHOR_EMAIL"] = "r21-t048@example.com"
        env["GIT_AUTHOR_DATE"] = "2026-01-01 00:00:00 +0000"
        env["GIT_COMMITTER_NAME"] = "R21-T048 Tester"
        env["GIT_COMMITTER_EMAIL"] = "r21-t048@example.com"
        env["GIT_COMMITTER_DATE"] = "2026-01-01 00:00:00 +0000"

        report["tool_versions"] = get_tool_versions(env)

        # Case 1: Native test suite (includes index_read failure & recovery check)
        native_res = run_cmd(["./wyag-tests.sh"], REPO_ROOT, env)
        cases_executed += 1
        report["cases"].append({
            "name": "native_wyag_tests_sh_with_index_read_failure_recovery",
            "result": native_res,
            "passed": native_res["returncode"] == 0 and "index_read failure branch and recovery" in native_res["stdout"],
        })
        assert native_res["returncode"] == 0, f"wyag-tests.sh failed: {native_res['stderr']}"

        # Build temporary repository with required fixtures:
        # notes.txt containing "alpha\n", a second file whose name contains a space,
        # one staged change and one unstaged change.
        repo_dir = tmp_root / "sample_repo"
        repo_dir.mkdir()
        assert run_cmd([str(wyag_bin), "init", "."], repo_dir, env)["returncode"] == 0

        notes_file = repo_dir / "notes.txt"
        notes_file.write_bytes(b"alpha\n")
        spaced_file = repo_dir / "second file.txt"
        spaced_file.write_bytes(b"beta\n")

        assert run_cmd(["git", "add", "notes.txt", "second file.txt"], repo_dir, env)["returncode"] == 0
        assert run_cmd(["git", "commit", "--no-gpg-sign", "-m", "Initial commit"], repo_dir, env)["returncode"] == 0

        notes_file.write_bytes(b"alpha\nstaged-change\n")
        assert run_cmd(["git", "add", "notes.txt"], repo_dir, env)["returncode"] == 0
        spaced_file.write_bytes(b"beta\nunstaged-change\n")

        # Case 2: Reach actual failure branch (index version 4) and verify non-zero exit & diagnostic
        assert run_cmd(["git", "update-index", "--index-version", "4"], repo_dir, env)["returncode"] == 0
        before_fail_state = snapshot_git_state(repo_dir)
        fail_res = run_cmd([str(wyag_bin), "ls-files"], repo_dir, env)
        after_fail_state = snapshot_git_state(repo_dir)

        fail_passed = (
            before_fail_state["index_version"] == 4
            and fail_res["returncode"] != 0
            and "wyag only supports index file version 2 (got version 4)" in fail_res["stderr"]
            and "git update-index --index-version 2" in fail_res["stderr"]
            and before_fail_state == after_fail_state
        )

        cases_executed += 1
        report["cases"].append({
            "name": "index_read_version_4_failure_branch",
            "inputs": {"index_version": 4, "command": [str(wyag_bin), "ls-files"]},
            "expected": {
                "returncode_nonzero": True,
                "diagnostic_substring": "wyag only supports index file version 2 (got version 4)",
            },
            "actual": fail_res,
            "before_state": before_fail_state,
            "after_state": after_fail_state,
            "passed": fail_passed,
        })
        assert fail_passed, f"Failure branch check failed: {json.dumps(report['cases'][-1], indent=2)}"

        # Case 3: Corrected invocation after converting index back to v2, compared with Git CLI
        assert run_cmd(["git", "update-index", "--index-version", "2"], repo_dir, env)["returncode"] == 0
        before_ok_state = snapshot_git_state(repo_dir)
        ok_res = run_cmd([str(wyag_bin), "ls-files"], repo_dir, env)
        git_ls_files = run_cmd(["git", "ls-files"], repo_dir, env)
        after_ok_state = snapshot_git_state(repo_dir)

        prev_cwd = os.getcwd()
        try:
            os.chdir(repo_dir)
            repo_obj = libwyag.repo_find()
            parsed_index = libwyag.index_read(repo_obj)
            parsed_names = [e.name for e in parsed_index.entries]
        finally:
            os.chdir(prev_cwd)

        ok_passed = (
            before_ok_state["index_version"] == 2
            and ok_res["returncode"] == 0
            and ok_res["stdout"] == git_ls_files["stdout"]
            and parsed_names == ["notes.txt", "second file.txt"]
            and before_ok_state == after_ok_state
        )

        cases_executed += 1
        report["cases"].append({
            "name": "index_read_version_2_corrected_invocation",
            "inputs": {"index_version": 2, "command": [str(wyag_bin), "ls-files"]},
            "expected": {
                "returncode": 0,
                "stdout": git_ls_files["stdout"],
                "entries": ["notes.txt", "second file.txt"],
            },
            "actual": {
                "wyag_ls_files": ok_res,
                "git_ls_files": git_ls_files,
                "parsed_entries": parsed_names,
            },
            "before_state": before_ok_state,
            "after_state": after_ok_state,
            "passed": ok_passed,
        })
        assert ok_passed, f"Recovery check failed: {json.dumps(report['cases'][-1], indent=2)}"

    assert cases_executed >= 2, "Zero-case or incomplete test run rejected."

    (WORK_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"All {cases_executed} checks passed. Evidence written to {WORK_DIR / 'report.json'}")


if __name__ == "__main__":
    main()
