#!/usr/bin/env python3
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
from contextlib import redirect_stdout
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
        "task": "R21-T049",
        "item": "cmd_status_head_index",
        "cases": [],
    }

    with tempfile.TemporaryDirectory(prefix="r21_t049_isolated_") as tmp:
        tmp_root = Path(tmp)
        isolated_home = tmp_root / "home"
        isolated_home.mkdir()

        env = os.environ.copy()
        env["HOME"] = str(isolated_home)
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_AUTHOR_NAME"] = "R21-T049 Tester"
        env["GIT_AUTHOR_EMAIL"] = "r21-t049@example.com"
        env["GIT_AUTHOR_DATE"] = "2026-01-01 00:00:00 +0000"
        env["GIT_COMMITTER_NAME"] = "R21-T049 Tester"
        env["GIT_COMMITTER_EMAIL"] = "r21-t049@example.com"
        env["GIT_COMMITTER_DATE"] = "2026-01-01 00:00:00 +0000"

        report["tool_versions"] = get_tool_versions(env)

        # Case 1: Native test suite (includes cmd_status_head_index regression test)
        native_res = run_cmd(["./wyag-tests.sh"], REPO_ROOT, env)
        cases_executed += 1
        report["cases"].append({
            "name": "native_wyag_tests_sh_with_cmd_status_head_index_regression",
            "result": native_res,
            "passed": (
                native_res["returncode"] == 0
                and "cmd_status_head_index modified condition regression" in native_res["stdout"]
            ),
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

        # One staged change (notes.txt) and one unstaged change (second file.txt)
        notes_file.write_bytes(b"alpha\nstaged-change\n")
        assert run_cmd(["git", "add", "notes.txt"], repo_dir, env)["returncode"] == 0
        spaced_file.write_bytes(b"beta\nunstaged-change\n")

        before_state = snapshot_git_state(repo_dir)
        wyag_status = run_cmd([str(wyag_bin), "status"], repo_dir, env)
        git_status = run_cmd(["git", "status", "--porcelain"], repo_dir, env)
        after_state = snapshot_git_state(repo_dir)

        expected_wyag_stdout = (
            "On branch master.\n"
            "Changes to be committed:\n"
            "  modified: notes.txt\n\n"
            "Changes not staged for commit:\n"
            "  modified: second file.txt\n\n"
            "Untracked files:\n"
        )

        success_passed = (
            wyag_status["returncode"] == 0
            and wyag_status["stdout"] == expected_wyag_stdout
            and git_status["stdout"] == "M  notes.txt\n M \"second file.txt\"\n"
            and before_state == after_state
        )

        cases_executed += 1
        report["cases"].append({
            "name": "cmd_status_head_index_staged_and_unstaged_fixtures",
            "inputs": {
                "notes.txt": "alpha\nstaged-change\n (staged)",
                "second file.txt": "beta\nunstaged-change\n (unstaged)",
            },
            "expected": {
                "wyag_status_stdout": expected_wyag_stdout,
                "git_status_porcelain": "M  notes.txt\n M \"second file.txt\"\n",
            },
            "actual": {
                "wyag_status": wyag_status,
                "git_status": git_status,
            },
            "before_state": before_state,
            "after_state": after_state,
            "passed": success_passed,
        })
        assert success_passed, f"Success case failed: {json.dumps(report['cases'][-1], indent=2)}"

        # Case 3: Temporary one-condition mutant rejection check (mutating != to == in temporary libwyag copy)
        libwyag_src = (REPO_ROOT / "libwyag.py").read_text(encoding="utf-8")
        target_cond = "if head[entry.name] != entry.sha:"
        mutated_cond = "if head[entry.name] == entry.sha:"
        assert target_cond in libwyag_src, "Target condition not found in libwyag.py"
        mutant_src = libwyag_src.replace(target_cond, mutated_cond, 1)

        mutant_dir = tmp_root / "mutant_mod"
        mutant_dir.mkdir()
        (mutant_dir / "libwyag.py").write_text(mutant_src, encoding="utf-8")

        mutant_probe = (
            "import io, os, sys\n"
            "from contextlib import redirect_stdout\n"
            f"sys.path.insert(0, {str(mutant_dir)!r})\n"
            "import libwyag\n"
            f"os.chdir({str(repo_dir)!r})\n"
            "r = libwyag.repo_find()\n"
            "idx = libwyag.index_read(r)\n"
            "buf = io.StringIO()\n"
            "with redirect_stdout(buf):\n"
            "    libwyag.cmd_status_head_index(r, idx)\n"
            "out = buf.getvalue()\n"
            "assert '  modified: notes.txt' in out and '  modified: second file.txt' not in out, out\n"
        )
        mutant_res = run_cmd([sys.executable, "-c", mutant_probe], tmp_root, env)

        mutant_rejected = mutant_res["returncode"] != 0 and "AssertionError" in mutant_res["stderr"]
        cases_executed += 1
        report["cases"].append({
            "name": "cmd_status_head_index_one_condition_mutant_rejected",
            "inputs": {
                "original_condition": target_cond,
                "mutant_condition": mutated_cond,
            },
            "expected": {
                "mutant_rejected_nonzero": True,
                "error_type": "AssertionError",
            },
            "actual": mutant_res,
            "passed": mutant_rejected,
        })
        assert mutant_rejected, f"Mutant was not rejected as expected: {mutant_res}"

    assert cases_executed >= 2, "Zero-case or incomplete test run rejected."

    (WORK_DIR / "report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"All {cases_executed} checks passed. Evidence written to {WORK_DIR / 'report.json'}")


if __name__ == "__main__":
    main()
