#!/usr/bin/env python3
"""Verify tree_checkout's destination failure and corrected invocation."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(__file__).resolve().parent
WYAG = ROOT / "wyag"
GIT = shutil.which("git")
CASES = []
COMMANDS = []
FAILURES = []


def run(argv, cwd, env, *, input_text=None):
    args = [str(arg) for arg in argv]
    result = subprocess.run(
        args,
        cwd=cwd,
        env=env,
        input=input_text,
        text=True,
        capture_output=True,
        check=False,
    )
    entry = {
        "argv": args,
        "cwd": str(cwd),
        "exit_status": result.returncode,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }
    COMMANDS.append(entry)
    return entry


def record(name, expected, actual, *, edge_state=False):
    passed = expected == actual
    CASES.append(
        {
            "name": name,
            "passed": passed,
            "edge_state": edge_state,
            "expected": expected,
            "actual": actual,
        }
    )
    if not passed:
        FAILURES.append(name)


def tool_version(name, args):
    executable = shutil.which(name)
    if executable is None:
        return {"available": False}
    result = subprocess.run(
        [executable, *args], text=True, capture_output=True, check=False
    )
    output = result.stdout or result.stderr
    return {
        "available": True,
        "executable": executable,
        "exit_status": result.returncode,
        "version": output.splitlines()[0] if output else "",
    }


def parse_status(output):
    return {row[3:]: row[:2] for row in output.split("\0") if row}


def parse_index(output):
    entries = {}
    for row in output.split("\0"):
        if row:
            metadata, name = row.split("\t", 1)
            mode, oid, stage = metadata.split()
            entries[name] = (mode, oid, stage)
    return entries


def parse_tree(output):
    entries = {}
    for row in output.split("\0"):
        if row:
            metadata, name = row.split("\t", 1)
            mode, kind, oid = metadata.split()
            if kind == "blob":
                entries[name] = oid
    return entries


def snapshot(path):
    if not path.exists():
        return {"exists": False}
    if not path.is_dir():
        return {"exists": True, "kind": "file", "content": path.read_text(encoding="utf-8")}
    return {
        "exists": True,
        "kind": "directory",
        "files": {
            str(child.relative_to(path)): child.read_text(encoding="utf-8")
            for child in sorted(path.rglob("*"))
            if child.is_file()
        },
    }


def clean_env(home):
    env = os.environ.copy()
    for key in list(env):
        if (
            key in {"GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"}
            or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
        ):
            env.pop(key)
    env.update(
        {
            "HOME": str(home),
            "XDG_CONFIG_HOME": str(home / "xdg"),
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_CONFIG_NOSYSTEM": "1",
        }
    )
    return env


def sanitize(value):
    if isinstance(value, str):
        value = value.replace(str(ROOT), "$REPO")
        for temp_root in sorted(
            {tempfile.gettempdir(), str(Path(tempfile.gettempdir()).resolve())},
            key=len,
            reverse=True,
        ):
            value = value.replace(temp_root, "$TMP")
        return value
    if isinstance(value, list):
        return [sanitize(item) for item in value]
    if isinstance(value, dict):
        return {key: sanitize(item) for key, item in value.items()}
    return value


def main():
    EVIDENCE.mkdir(parents=True, exist_ok=True)
    inputs = {
        "fixture": {
            "notes.txt": "alpha\n",
            "second file.txt": "before\n",
            "nested/inside.txt": "nested tree leaf\n",
        },
        "staged_change": {"notes.txt": "alpha staged\n"},
        "unstaged_change": {"second file.txt": "after\n"},
        "failure_invocation": ["wyag", "checkout", "HEAD", "../not-empty"],
        "corrected_invocation": ["wyag", "checkout", "HEAD", "../fresh-output"],
        "expected_failure": "nonempty destination is rejected before writing",
    }
    (EVIDENCE / "inputs.json").write_text(
        json.dumps(inputs, indent=2) + "\n", encoding="utf-8"
    )
    versions = {
        "python": {"available": True, "version": sys.version.splitlines()[0]},
        "git": tool_version("git", ["--version"]),
        "make": tool_version("make", ["--version"]),
        "emacs": tool_version("emacs", ["--version"]),
    }
    (EVIDENCE / "tool-versions.json").write_text(
        json.dumps(sanitize(versions), indent=2) + "\n", encoding="utf-8"
    )

    native_test_names = []
    try:
        with tempfile.TemporaryDirectory(prefix="R21-T038-home-") as home:
            env = clean_env(Path(home))
            build = run(["make", "program"], ROOT, env)
            record("make program exit status", 0, build["exit_status"])
            native = run(["make", "test"], ROOT, env)
            native_output = native["stdout"] + native["stderr"]
            record("make test exit status", 0, native["exit_status"])
            native_test_names = re.findall(
                r"^\d+ \.\/wyag-tests\.sh (.+)$", native_output, re.M
            )
            record("native test cases executed", True, bool(native_test_names))

            with tempfile.TemporaryDirectory(prefix="R21-T038-repo-") as temp:
                repo = Path(temp) / "repo"
                repo.mkdir()

                def git(*args, input_text=None):
                    return run(
                        [GIT, "-C", repo, *args], repo, env, input_text=input_text
                    )

                init = git("init", "--quiet")
                record("temporary Git repository initialized", 0, init["exit_status"])
                git("config", "user.name", "R21-T038 Test")
                git("config", "user.email", "r21-t038@example.invalid")
                (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
                (repo / "second file.txt").write_text("before\n", encoding="utf-8")
                (repo / "nested").mkdir()
                (repo / "nested" / "inside.txt").write_text(
                    "nested tree leaf\n", encoding="utf-8"
                )
                git("add", "--", ".")
                commit_env = env.copy()
                commit_env.update(
                    {
                        "GIT_AUTHOR_DATE": "2010-01-01T00:02:03+01:00",
                        "GIT_COMMITTER_DATE": "2010-01-01T00:02:03+01:00",
                    }
                )
                commit = run(
                    [GIT, "-C", repo, "commit", "--quiet", "--no-gpg-sign", "-m", "checkout fixture"],
                    repo,
                    commit_env,
                )
                record("baseline commit created", 0, commit["exit_status"])
                (repo / "notes.txt").write_text("alpha staged\n", encoding="utf-8")
                staged = git("add", "--", "notes.txt")
                record("notes change staged", 0, staged["exit_status"])
                (repo / "second file.txt").write_text("after\n", encoding="utf-8")

                status_before = git("status", "--porcelain=v1", "-z")
                expected_status = {"notes.txt": "M ", "second file.txt": " M"}
                record(
                    "staged and unstaged fixture state",
                    expected_status,
                    parse_status(status_before["stdout"]),
                )
                index_before = git("ls-files", "--stage", "-z")
                refs_before = git("show-ref", "--head")
                head_before = git("rev-parse", "HEAD")
                tree_before = git("ls-tree", "-r", "-z", "HEAD")
                worktree_before = {
                    "notes.txt": (repo / "notes.txt").read_text(encoding="utf-8"),
                    "second file.txt": (repo / "second file.txt").read_text(encoding="utf-8"),
                    "nested/inside.txt": (repo / "nested" / "inside.txt").read_text(encoding="utf-8"),
                }

                blocked = Path(temp) / "not-empty"
                blocked.mkdir()
                (blocked / "keep.txt").write_text("keep me\n", encoding="utf-8")
                blocked_before = snapshot(blocked)
                failure = run([WYAG, "checkout", "HEAD", "../not-empty"], repo, env)
                record("nonempty destination exits with failure", 1, failure["exit_status"], edge_state=True)
                record(
                    "nonempty destination diagnostic explains recovery",
                    True,
                    "destination is not empty" in failure["stderr"]
                    and "choose an empty directory or move its contents first" in failure["stderr"],
                    edge_state=True,
                )
                record("failed checkout preserves destination contents", blocked_before, snapshot(blocked))

                success = run([WYAG, "checkout", "HEAD", "../fresh-output"], repo, env)
                output_dir = Path(temp) / "fresh-output"
                record("corrected checkout succeeds", 0, success["exit_status"])
                expected_tree = parse_tree(tree_before["stdout"])
                actual_tree = {}
                for path in sorted(output_dir.rglob("*")):
                    if path.is_file():
                        hashed = run([GIT, "hash-object", path], repo, env)
                        actual_tree[str(path.relative_to(output_dir))] = hashed[
                            "stdout"
                        ].strip()
                record("corrected checkout restores committed tree", expected_tree, actual_tree)
                expected_contents = {
                    "notes.txt": "alpha\n",
                    "second file.txt": "before\n",
                    "nested/inside.txt": "nested tree leaf\n",
                }
                actual_contents = {
                    str(path.relative_to(output_dir)): path.read_text(encoding="utf-8")
                    for path in sorted(output_dir.rglob("*"))
                    if path.is_file()
                }
                record("checkout file contents match committed state", expected_contents, actual_contents)

                status_after = git("status", "--porcelain=v1", "-z")
                index_after = git("ls-files", "--stage", "-z")
                refs_after = git("show-ref", "--head")
                head_after = git("rev-parse", "HEAD")
                worktree_after = {
                    "notes.txt": (repo / "notes.txt").read_text(encoding="utf-8"),
                    "second file.txt": (repo / "second file.txt").read_text(encoding="utf-8"),
                    "nested/inside.txt": (repo / "nested" / "inside.txt").read_text(encoding="utf-8"),
                }
                record("repository status unchanged", parse_status(status_before["stdout"]), parse_status(status_after["stdout"]))
                record("index unchanged", parse_index(index_before["stdout"]), parse_index(index_after["stdout"]))
                record("refs unchanged", refs_before["stdout"], refs_after["stdout"])
                record("HEAD unchanged", head_before["stdout"], head_after["stdout"])
                record("source worktree unchanged", worktree_before, worktree_after)
                record("committed tree remains unchanged", parse_tree(tree_before["stdout"]), parse_tree(git("ls-tree", "-r", "-z", "HEAD")["stdout"]))
    except Exception as error:
        FAILURES.append("harness execution")
        CASES.append(
            {
                "name": "harness execution",
                "passed": False,
                "edge_state": False,
                "expected": "complete all requested checks",
                "actual": f"{type(error).__name__}: {error}",
            }
        )

    record("at least one successful assertion", True, any(case["passed"] for case in CASES))
    record(
        "at least one documented failure or edge assertion",
        True,
        any(case["passed"] and case["edge_state"] for case in CASES),
        edge_state=True,
    )
    results = {
        "passed": not FAILURES,
        "commands": COMMANDS,
        "native_test_names": native_test_names,
        "cases": CASES,
        "failure_names": FAILURES,
        "assertion_counts": {
            "total": len(CASES),
            "passed": sum(case["passed"] for case in CASES),
            "failed": sum(not case["passed"] for case in CASES),
        },
    }
    (EVIDENCE / "results.json").write_text(
        json.dumps(sanitize(results), indent=2) + "\n", encoding="utf-8"
    )
    for case in CASES:
        print(
            f"{'PASS' if case['passed'] else 'FAIL'}: {case['name']} "
            f"| expected={case['expected']!r} actual={case['actual']!r}"
        )
    for command in COMMANDS:
        print(
            f"COMMAND argv={command['argv']!r} exit_status={command['exit_status']}"
        )
    print(f"Assertions: {results['assertion_counts']}")
    print(f"Evidence: {EVIDENCE}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
