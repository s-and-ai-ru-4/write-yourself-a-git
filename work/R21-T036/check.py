#!/usr/bin/env python3
"""Run native and tree_to_dict characterization checks for R21-T036."""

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
        if not row:
            continue
        metadata, name = row.split("\t", 1)
        mode, kind, oid = metadata.split()
        if kind == "blob":
            entries[name] = oid
    return entries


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
            "PYTHONPATH": str(ROOT),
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
        "characterization": [
            "flatten HEAD recursively and compare path-to-blob ids with git ls-tree",
            "empty tree maps to an empty dictionary",
            "missing tree object fails without changing index, refs, or worktree",
        ],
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
        with tempfile.TemporaryDirectory(prefix="R21-T036-home-") as home:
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

            with tempfile.TemporaryDirectory(prefix="R21-T036-repo-") as temp:
                repo = Path(temp) / "repo"
                repo.mkdir()

                def git(*args, input_text=None):
                    return run(
                        [GIT, "-C", repo, *args], repo, env, input_text=input_text
                    )

                init = git("init", "--quiet")
                record("temporary Git repository initialized", 0, init["exit_status"])
                git("config", "user.name", "R21-T036 Test")
                git("config", "user.email", "r21-t036@example.invalid")
                (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
                (repo / "second file.txt").write_text("before\n", encoding="utf-8")
                (repo / "nested").mkdir()
                (repo / "nested" / "inside.txt").write_text(
                    "nested tree leaf\n", encoding="utf-8"
                )
                git("add", "--", ".")
                fixed_dates = env.copy()
                fixed_dates.update(
                    {
                        "GIT_AUTHOR_DATE": "2010-01-01T00:02:03+01:00",
                        "GIT_COMMITTER_DATE": "2010-01-01T00:02:03+01:00",
                    }
                )
                commit = run(
                    [GIT, "-C", repo, "commit", "--quiet", "--no-gpg-sign", "-m", "base"],
                    repo,
                    fixed_dates,
                )
                record("baseline commit created", 0, commit["exit_status"])

                (repo / "notes.txt").write_text("alpha staged\n", encoding="utf-8")
                staged = git("add", "--", "notes.txt")
                record("notes change staged", 0, staged["exit_status"])
                (repo / "second file.txt").write_text("after\n", encoding="utf-8")

                status_before = git("status", "--porcelain=v1", "-z")
                expected_status = {
                    "notes.txt": "M ",
                    "second file.txt": " M",
                }
                record(
                    "staged and unstaged fixture state",
                    expected_status,
                    parse_status(status_before["stdout"]),
                )
                index_before = git("ls-files", "--stage", "-z")
                refs_before = git("show-ref", "--head")
                worktree_before = {
                    "notes.txt": (repo / "notes.txt").read_text(encoding="utf-8"),
                    "second file.txt": (repo / "second file.txt").read_text(
                        encoding="utf-8"
                    ),
                }

                tree_map_code = (
                    "import json,sys; from libwyag import repo_find,tree_to_dict; "
                    "print(json.dumps(tree_to_dict(repo_find(),sys.argv[1]), sort_keys=True))"
                )
                wyag_tree = run(
                    [sys.executable, "-c", tree_map_code, "HEAD"], repo, env
                )
                git_tree = git("ls-tree", "-r", "-z", "HEAD")
                try:
                    actual_tree = json.loads(wyag_tree["stdout"])
                except json.JSONDecodeError as error:
                    actual_tree = f"invalid JSON: {error}: {wyag_tree['stdout']!r}"
                record(
                    "recursive HEAD paths and blob ids match Git",
                    parse_tree(git_tree["stdout"]),
                    actual_tree,
                )
                record("tree_to_dict HEAD call succeeds", 0, wyag_tree["exit_status"])

                empty_tree = git("mktree", input_text="")
                empty_sha = empty_tree["stdout"].strip()
                record("empty Git tree created", 0, empty_tree["exit_status"])
                empty_map = run(
                    [sys.executable, "-c", tree_map_code, empty_sha], repo, env
                )
                try:
                    actual_empty = json.loads(empty_map["stdout"])
                except json.JSONDecodeError as error:
                    actual_empty = f"invalid JSON: {error}: {empty_map['stdout']!r}"
                record("empty tree maps to no paths", {}, actual_empty, edge_state=True)
                record("empty tree lookup succeeds", 0, empty_map["exit_status"], edge_state=True)

                missing = run(
                    [sys.executable, "-c", tree_map_code, "f" * 40], repo, env
                )
                record(
                    "missing tree object fails clearly",
                    True,
                    missing["exit_status"] != 0,
                    edge_state=True,
                )
                status_after = git("status", "--porcelain=v1", "-z")
                index_after = git("ls-files", "--stage", "-z")
                refs_after = git("show-ref", "--head")
                worktree_after = {
                    "notes.txt": (repo / "notes.txt").read_text(encoding="utf-8"),
                    "second file.txt": (repo / "second file.txt").read_text(
                        encoding="utf-8"
                    ),
                }
                record(
                    "status unchanged after tree lookups",
                    parse_status(status_before["stdout"]),
                    parse_status(status_after["stdout"]),
                )
                record(
                    "index unchanged after tree lookups",
                    parse_index(index_before["stdout"]),
                    parse_index(index_after["stdout"]),
                )
                record(
                    "refs unchanged after tree lookups",
                    refs_before["stdout"],
                    refs_after["stdout"],
                )
                record(
                    "worktree unchanged after tree lookups",
                    worktree_before,
                    worktree_after,
                )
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

    record("at least one successful assertion", True, any(c["passed"] for c in CASES))
    record(
        "at least one documented edge assertion",
        True,
        any(c["passed"] and c["edge_state"] for c in CASES),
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
