#!/usr/bin/env python3
import hashlib
import json
import os
import shutil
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
        "task": "R21-T045",
        "item": "ref_list",
        "cases": [],
    }

    with tempfile.TemporaryDirectory(prefix="r21_t045_isolated_") as tmp:
        tmp_root = Path(tmp)
        isolated_home = tmp_root / "home"
        isolated_home.mkdir()

        env = os.environ.copy()
        env["HOME"] = str(isolated_home)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_AUTHOR_NAME"] = "R21-T045 Tester"
        env["GIT_AUTHOR_EMAIL"] = "r21-t045@example.com"
        env["GIT_AUTHOR_DATE"] = "2026-01-01 00:00:00 +0000"
        env["GIT_COMMITTER_NAME"] = "R21-T045 Tester"
        env["GIT_COMMITTER_EMAIL"] = "r21-t045@example.com"
        env["GIT_COMMITTER_DATE"] = "2026-01-01 00:00:00 +0000"

        report["tool_versions"] = get_tool_versions(env)

        # Case 1: Native repository test suite execution
        native_res = run_cmd(["./wyag-tests.sh"], REPO_ROOT, env)
        cases_executed += 1
        report["cases"].append({
            "name": "native_wyag_tests_sh",
            "result": native_res,
            "passed": native_res["returncode"] == 0,
        })
        assert native_res["returncode"] == 0, f"wyag-tests.sh failed: {native_res['stderr']}"

        # Case 2: Success & state comparison with required fixture files
        repo_dir = tmp_root / "sample_repo"
        repo_dir.mkdir()
        init_res = run_cmd([str(wyag_bin), "init", "."], repo_dir, env)
        assert init_res["returncode"] == 0, f"wyag init failed: {init_res['stderr']}"

        # Create notes.txt containing "alpha\n" and a file whose name contains a space
        notes_file = repo_dir / "notes.txt"
        notes_file.write_bytes(b"alpha\n")
        spaced_file = repo_dir / "second file.txt"
        spaced_file.write_bytes(b"beta\n")

        # Initial commit so refs/heads/* exists
        assert run_cmd(["git", "add", "notes.txt", "second file.txt"], repo_dir, env)["returncode"] == 0
        assert run_cmd(["git", "commit", "--no-gpg-sign", "-m", "Initial commit"], repo_dir, env)["returncode"] == 0

        # Create one staged change and one unstaged change
        notes_file.write_bytes(b"alpha\nstaged-line\n")
        assert run_cmd(["git", "add", "notes.txt"], repo_dir, env)["returncode"] == 0
        spaced_file.write_bytes(b"beta\nunstaged-line\n")

        before_state = snapshot_git_state(repo_dir)

        # Execute ref_list directly via libwyag
        prev_cwd = os.getcwd()
        try:
            os.chdir(repo_dir)
            repo_obj = libwyag.repo_find()
            actual_ref_dict = libwyag.ref_list(repo_obj)
        finally:
            os.chdir(prev_cwd)

        wyag_show_ref = run_cmd([str(wyag_bin), "show-ref"], repo_dir, env)
        git_show_ref = run_cmd(["git", "show-ref"], repo_dir, env)
        git_ls_files = run_cmd(["git", "ls-files", "--stage"], repo_dir, env)
        wyag_ls_files = run_cmd([str(wyag_bin), "ls-files"], repo_dir, env)

        after_state = snapshot_git_state(repo_dir)

        expected_heads = {}
        for line in git_show_ref["stdout"].strip().splitlines():
            sha, refname = line.split(" ", 1)
            if refname.startswith("refs/heads/"):
                expected_heads[refname.removeprefix("refs/heads/")] = sha

        expected_ref_dict = {"heads": expected_heads, "tags": {}}

        success_assertions = (
            wyag_show_ref["returncode"] == 0
            and git_show_ref["returncode"] == 0
            and wyag_show_ref["stdout"] == git_show_ref["stdout"]
            and actual_ref_dict == expected_ref_dict
            and before_state == after_state
            and sorted(wyag_ls_files["stdout"].splitlines()) == ["notes.txt", "second file.txt"]
            and len(git_ls_files["stdout"].splitlines()) == 2
        )

        cases_executed += 1
        report["cases"].append({
            "name": "ref_list_success_and_state_comparison",
            "inputs": {
                "notes.txt": "alpha\n (then staged update)",
                "second file.txt": "beta\n (then unstaged update)",
            },
            "expected": {
                "ref_list": expected_ref_dict,
                "show_ref_stdout": git_show_ref["stdout"],
            },
            "actual": {
                "ref_list": actual_ref_dict,
                "wyag_show_ref": wyag_show_ref,
                "wyag_ls_files": wyag_ls_files["stdout"].splitlines(),
            },
            "before_state": before_state,
            "after_state": after_state,
            "passed": success_assertions,
        })
        assert success_assertions, f"Success case failed: {json.dumps(report['cases'][-1], indent=2)}"

        # Case 3: Documented failure/edge-state assertion (missing refs directory)
        broken_repo_dir = tmp_root / "broken_repo"
        broken_repo_dir.mkdir()
        assert run_cmd([str(wyag_bin), "init", "."], broken_repo_dir, env)["returncode"] == 0
        shutil.rmtree(broken_repo_dir / ".git" / "refs")

        edge_res = run_cmd([str(wyag_bin), "show-ref"], broken_repo_dir, env)
        edge_passed = edge_res["returncode"] != 0 and "TypeError" in edge_res["stderr"]

        cases_executed += 1
        report["cases"].append({
            "name": "ref_list_missing_refs_dir_edge_failure",
            "inputs": {"deleted_path": ".git/refs"},
            "expected": {"returncode_nonzero": True, "error_contains": "TypeError"},
            "actual": edge_res,
            "passed": edge_passed,
        })
        assert edge_passed, f"Edge failure case did not fail as expected: {edge_res}"

    assert cases_executed >= 2, "Zero-case or incomplete test run rejected."

    (WORK_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"All {cases_executed} checks passed. Evidence written to {WORK_DIR / 'report.json'}")


if __name__ == "__main__":
    main()
