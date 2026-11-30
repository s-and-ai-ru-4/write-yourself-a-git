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
        "task": "R21-T047",
        "item": "repo_file",
        "cases": [],
    }

    with tempfile.TemporaryDirectory(prefix="r21_t047_isolated_") as tmp:
        tmp_root = Path(tmp)
        isolated_home = tmp_root / "home"
        isolated_home.mkdir()

        # Minimal isolated environment showing check_repo_file runs independently of unrelated services/config
        env = os.environ.copy()
        env["HOME"] = str(isolated_home)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_AUTHOR_NAME"] = "R21-T047 Tester"
        env["GIT_AUTHOR_EMAIL"] = "r21-t047@example.com"
        env["GIT_AUTHOR_DATE"] = "2026-01-01 00:00:00 +0000"
        env["GIT_COMMITTER_NAME"] = "R21-T047 Tester"
        env["GIT_COMMITTER_EMAIL"] = "r21-t047@example.com"
        env["GIT_COMMITTER_DATE"] = "2026-01-01 00:00:00 +0000"

        report["tool_versions"] = get_tool_versions(env)

        # Case 1: Native test suite (invoking wyag-tests.sh which includes repo_file focused check)
        native_res = run_cmd(["./wyag-tests.sh"], REPO_ROOT, env)
        cases_executed += 1
        report["cases"].append({
            "name": "native_wyag_tests_sh_with_repo_file_check",
            "result": native_res,
            "passed": native_res["returncode"] == 0 and "repo_file focused check" in native_res["stdout"],
        })
        assert native_res["returncode"] == 0, f"wyag-tests.sh failed: {native_res['stderr']}"
        assert "repo_file focused check" in native_res["stdout"], "Focused check step did not run in wyag-tests.sh"

        # Case 2: Standalone repeatable check_repo_file() & Git CLI state comparison with required fixtures
        repo_dir = tmp_root / "sample_repo"
        repo_dir.mkdir()
        assert run_cmd([str(wyag_bin), "init", "."], repo_dir, env)["returncode"] == 0

        # notes.txt containing "alpha\n" and a second file whose name contains a space
        notes_file = repo_dir / "notes.txt"
        notes_file.write_bytes(b"alpha\n")
        spaced_file = repo_dir / "second file.txt"
        spaced_file.write_bytes(b"beta\n")

        assert run_cmd(["git", "add", "notes.txt", "second file.txt"], repo_dir, env)["returncode"] == 0
        assert run_cmd(["git", "commit", "--no-gpg-sign", "-m", "Initial commit"], repo_dir, env)["returncode"] == 0

        # One staged change and one unstaged change
        notes_file.write_bytes(b"alpha\nstaged-change\n")
        assert run_cmd(["git", "add", "notes.txt"], repo_dir, env)["returncode"] == 0
        spaced_file.write_bytes(b"beta\nunstaged-change\n")

        before_state = snapshot_git_state(repo_dir)
        before_tmp_entries = sorted(p.name for p in Path(tempfile.gettempdir()).glob("wyag_repo_file_check_*"))

        # Run standalone check_repo_file() repeatedly with scrubbed environment
        scrubbed_env = {"PATH": env["PATH"], "HOME": str(isolated_home), "PYTHONPATH": str(REPO_ROOT)}
        standalone_res = run_cmd(
            [sys.executable, "-c", "import libwyag; assert libwyag.check_repo_file() is True; print('OK')"],
            tmp_root,
            scrubbed_env,
        )

        # Also test repo_file directly on the temporary repository
        prev_cwd = os.getcwd()
        try:
            os.chdir(repo_dir)
            repo_obj = libwyag.repo_find()
            missing_ref = libwyag.repo_file(repo_obj, "refs", "remotes", "origin", "HEAD", mkdir=False)
            created_ref = libwyag.repo_file(repo_obj, "refs", "remotes", "origin", "HEAD", mkdir=True)
        finally:
            os.chdir(prev_cwd)

        git_status = run_cmd(["git", "status", "--short"], repo_dir, env)
        after_state = snapshot_git_state(repo_dir)
        after_tmp_entries = sorted(p.name for p in Path(tempfile.gettempdir()).glob("wyag_repo_file_check_*"))

        expected_ref_path = str((repo_dir / ".git" / "refs" / "remotes" / "origin" / "HEAD").resolve())
        actual_ref_path = str(Path(created_ref).resolve()) if created_ref else None

        success_passed = (
            standalone_res["returncode"] == 0
            and standalone_res["stdout"].strip() == "OK"
            and missing_ref is None
            and actual_ref_path == expected_ref_path
            and (repo_dir / ".git" / "refs" / "remotes" / "origin").is_dir()
            and not (repo_dir / ".git" / "refs" / "remotes" / "origin" / "HEAD").exists()
            and before_state["objects"] == after_state["objects"]
            and before_state["refs"] == after_state["refs"]
            and before_tmp_entries == after_tmp_entries
            and git_status["returncode"] == 0
        )

        cases_executed += 1
        report["cases"].append({
            "name": "repo_file_repeatable_check_and_git_state",
            "inputs": {
                "missing_call": ["refs", "remotes", "origin", "HEAD", {"mkdir": False}],
                "mkdir_call": ["refs", "remotes", "origin", "HEAD", {"mkdir": True}],
            },
            "expected": {
                "missing_ref": None,
                "created_ref": expected_ref_path,
                "standalone_stdout": "OK",
                "temp_cleanup": True,
            },
            "actual": {
                "missing_ref": missing_ref,
                "created_ref": actual_ref_path,
                "standalone_result": standalone_res,
                "git_status_short": git_status["stdout"],
            },
            "before_state": before_state,
            "after_state": after_state,
            "passed": success_passed,
        })
        assert success_passed, f"Success case failed: {json.dumps(report['cases'][-1], indent=2)}"

        # Case 3: Documented failure/edge-state assertion (regular file blocking directory creation)
        blocker_file = repo_dir / ".git" / "not_a_dir_blocker"
        blocker_file.write_text("blocker\n", encoding="utf-8")

        edge_error = None
        prev_cwd = os.getcwd()
        try:
            os.chdir(repo_dir)
            repo_obj = libwyag.repo_find()
            libwyag.repo_file(repo_obj, "not_a_dir_blocker", "child", mkdir=True)
        except Exception as exc:
            edge_error = f"{type(exc).__name__}: {exc}"
        finally:
            os.chdir(prev_cwd)

        edge_passed = edge_error is not None and "Not a directory" in edge_error
        cases_executed += 1
        report["cases"].append({
            "name": "repo_file_blocked_parent_dir_edge_failure",
            "inputs": {"path": ["not_a_dir_blocker", "child"], "mkdir": True},
            "expected": {"raises_containing": "Not a directory"},
            "actual": {"error": edge_error},
            "passed": edge_passed,
        })
        assert edge_passed, f"Edge failure case did not raise expected error: {edge_error}"

    assert cases_executed >= 2, "Zero-case or incomplete test run rejected."

    (WORK_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"All {cases_executed} checks passed. Evidence written to {WORK_DIR / 'report.json'}")


if __name__ == "__main__":
    main()
