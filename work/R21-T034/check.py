#!/usr/bin/env python3
"""Run native tests and record ls-files/path-quoting checks for R21-T034."""

import json
import getpass
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


ROOT = Path(__file__).resolve().parents[2]
EVIDENCE = Path(__file__).resolve().parent
WYAG = ROOT / "wyag"
CASES = []
COMMANDS = []
FAILURES = []


def run(argv, cwd, env):
    args = [str(arg) for arg in argv]
    result = subprocess.run(
        args, cwd=cwd, env=env, text=True, capture_output=True, check=False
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


def record(name, expected, actual):
    passed = expected == actual
    CASES.append(
        {"name": name, "passed": passed, "expected": expected, "actual": actual}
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
    return {
        "available": True,
        "executable": executable,
        "exit_status": result.returncode,
        "version": (result.stdout or result.stderr).splitlines()[0],
    }


def parse_wyag_verbose(output):
    entries = {}
    current_name = None
    for line in output.splitlines():
        if line.startswith("Index file format "):
            continue
        if line.startswith("  on blob: "):
            entries[current_name]["oid"] = line.rsplit(" ", 1)[1]
        elif line.startswith("  regular file with perms: "):
            perms = int(line.rsplit(" ", 1)[1], 8)
            entries[current_name]["mode"] = f"{0o100000 + perms:06o}"
        elif line and not line.startswith(" "):
            current_name = line
            entries[current_name] = {}
    return {
        name: (entry["mode"], entry["oid"])
        for name, entry in entries.items()
    }


def parse_git_index(output):
    entries = {}
    for row in output.split("\0"):
        if not row:
            continue
        metadata, name = row.split("\t", 1)
        mode, oid, stage = metadata.split()
        entries[name] = (mode, oid, stage)
    return entries


def sanitize(value):
    if isinstance(value, str):
        value = value.replace(str(ROOT), "$REPO").replace(
            getpass.getuser(), "$USER"
        )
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
            "staged_notes.txt": "alpha staged\n",
            "unstaged_second_file.txt": "after\n",
            "path with spaces.txt": "quoted path\n",
            "literal*.txt": "literal wildcard\n",
            "literal-match.txt": "unrelated match\n",
        },
        "wyag_add_arguments": ["path with spaces.txt", "literal*.txt"],
        "expected_missing_path_argument": "missing*.txt",
        "normalization": (
            "fixed author/committer identity and dates; compare index names, "
            "modes, and blob ids while ignoring filesystem timestamps"
        ),
        "checks": [
            "native shell test runner succeeds and executes path quoting case",
            "exact indexed paths and index object ids match Git CLI",
            "staged and unstaged state is preserved",
            "ref state does not change while adding files",
            "quoted missing wildcard fails without changing the index",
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
        with tempfile.TemporaryDirectory(prefix="R21-T034-home-") as home:
            home_path = Path(home)
            xdg = home_path / "xdg"
            xdg.mkdir()
            git_config = home_path / "gitconfig"
            git_config.write_text("", encoding="utf-8")
            env = os.environ.copy()
            env.update(
                {
                    "HOME": str(home_path),
                    "XDG_CONFIG_HOME": str(xdg),
                    "GIT_CONFIG_GLOBAL": str(git_config),
                    "GIT_CONFIG_NOSYSTEM": "1",
                }
            )

            build = run(["make", "program"], ROOT, env)
            record("make program exit status", 0, build["exit_status"])
            native = run(["make", "test"], ROOT, env)
            native_output = native["stdout"] + native["stderr"]
            native_test_names = [
                line.split("./wyag-tests.sh ", 1)[1]
                for line in native_output.splitlines()
                if "./wyag-tests.sh " in line
                and line.split("./wyag-tests.sh ", 1)[0].split()[0].isdigit()
            ]
            record("native make test exit status", 0, native["exit_status"])
            record("native test cases executed", True, len(native_test_names) > 0)
            record(
                "native path-quoting case executed",
                True,
                "ls-files path quoting" in native_output
                and "argument[0]=<path with spaces.txt>" in native_output
                and "argument[1]=<literal*.txt>" in native_output,
            )
            record(
                "native missing-wildcard edge assertion executed",
                True,
                "PASS: missing wildcard path rejected without changing the index"
                in native_output,
            )

            with tempfile.TemporaryDirectory(prefix="R21-T034-repo-") as temp:
                repo = Path(temp) / "repo"
                repo.mkdir()

                def git(*args):
                    return run(["git", "-C", repo, *args], repo, env)

                def wyag(*args):
                    return run([WYAG, *args], repo, env)

                init = git("init", "--quiet")
                record("temporary repository initialized", 0, init["exit_status"])

                git("config", "user.name", "R21-T034 Test")
                git("config", "user.email", "r21-t034@example.invalid")
                (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
                (repo / "second file.txt").write_text("before\n", encoding="utf-8")
                git("add", "--", "notes.txt", "second file.txt")

                commit_env = env.copy()
                commit_env.update(
                    {
                        "GIT_AUTHOR_DATE": "2010-01-01T00:02:03+01:00",
                        "GIT_COMMITTER_DATE": "2010-01-01T00:02:03+01:00",
                    }
                )
                commit = run(
                    [
                        "git",
                        "-C",
                        repo,
                        "commit",
                        "--quiet",
                        "--no-gpg-sign",
                        "-m",
                        "Initial path quoting state",
                    ],
                    repo,
                    commit_env,
                )
                record("baseline commit created", 0, commit["exit_status"])

                (repo / "notes.txt").write_text(
                    "alpha staged\n", encoding="utf-8"
                )
                stage_notes = git("add", "--", "notes.txt")
                record("notes change staged with Git CLI", 0, stage_notes["exit_status"])
                (repo / "second file.txt").write_text("after\n", encoding="utf-8")

                status_before_quoted_add = git("status", "--porcelain=v1", "-z")
                status_before_map = {
                    row[3:]: row[:2]
                    for row in status_before_quoted_add["stdout"].split("\0")
                    if row
                }
                record(
                    "staged/unstaged fixture state",
                    {"notes.txt": "M ", "second file.txt": " M"},
                    status_before_map,
                )
                staged_blob = git("cat-file", "blob", ":notes.txt")
                record(
                    "staged notes blob content",
                    "alpha staged\n",
                    staged_blob["stdout"],
                )
                refs_before = git("show-ref", "--head")
                head_before = git("rev-parse", "HEAD")

                (repo / "path with spaces.txt").write_text(
                    "quoted path\n", encoding="utf-8"
                )
                (repo / "literal*.txt").write_text(
                    "literal wildcard\n", encoding="utf-8"
                )
                (repo / "literal-match.txt").write_text(
                    "unrelated match\n", encoding="utf-8"
                )

                add_args = inputs["wyag_add_arguments"]
                add_result = wyag("add", *add_args)
                record("wyag add exact path arguments", 0, add_result["exit_status"])
                record(
                    "actual argument boundaries",
                    add_args,
                    add_result["argv"][-len(add_args) :],
                )

                names = wyag("ls-files")
                actual_names = names["stdout"].splitlines()
                git_names = git("ls-files")
                record(
                    "ls-files exact paths match Git CLI",
                    git_names["stdout"].splitlines(),
                    actual_names,
                )
                record(
                    "path with spaces remains one indexed name",
                    1,
                    actual_names.count("path with spaces.txt"),
                )
                record(
                    "wildcard remains literal in indexed name",
                    1,
                    actual_names.count("literal*.txt"),
                )
                record(
                    "unrelated wildcard match excluded",
                    False,
                    "literal-match.txt" in actual_names,
                )

                verbose = wyag("ls-files", "--verbose")
                git_index = git("ls-files", "--stage", "-z")
                wyag_entries = parse_wyag_verbose(verbose["stdout"])
                git_entries = {
                    name: (mode, oid)
                    for name, (mode, oid, _stage) in parse_git_index(
                        git_index["stdout"]
                    ).items()
                }
                record(
                    "Wyag index names, modes, and object ids match Git",
                    git_entries,
                    wyag_entries,
                )

                for name in (
                    "notes.txt",
                    "second file.txt",
                    "path with spaces.txt",
                    "literal*.txt",
                ):
                    wyag_hash = wyag("hash-object", name)
                    git_hash = git("hash-object", "--", name)
                    record(
                        f"blob hash matches Git for {name}",
                        git_hash["stdout"].strip(),
                        wyag_hash["stdout"].strip(),
                    )

                refs_after = git("show-ref", "--head")
                head_after = git("rev-parse", "HEAD")
                record(
                    "refs unchanged after wyag add",
                    refs_before["stdout"],
                    refs_after["stdout"],
                )
                record(
                    "HEAD unchanged after wyag add",
                    head_before["stdout"],
                    head_after["stdout"],
                )

                index_before_failure = git("ls-files", "--stage", "-z")
                missing = wyag("add", inputs["expected_missing_path_argument"])
                record(
                    "quoted missing wildcard is rejected",
                    True,
                    missing["exit_status"] != 0
                    and "Not a file, or outside the worktree"
                    in (missing["stdout"] + missing["stderr"]),
                )
                index_after_failure = git("ls-files", "--stage", "-z")
                record(
                    "missing wildcard leaves index unchanged",
                    parse_git_index(index_before_failure["stdout"]),
                    parse_git_index(index_after_failure["stdout"]),
                )

    except Exception as error:
        FAILURES.append("harness execution")
        CASES.append(
            {
                "name": "harness execution",
                "passed": False,
                "expected": "complete all requested checks",
                "actual": f"{type(error).__name__}: {error}",
            }
        )

    successful = sum(1 for case in CASES if case["passed"])
    unsuccessful = sum(1 for case in CASES if not case["passed"])
    record(
        "nonzero assertion count",
        True,
        successful + unsuccessful > 0,
    )
    record("successful assertion executed", True, successful > 0)
    record("failure/edge-state assertion executed", True, any(
        case["name"] == "quoted missing wildcard is rejected"
        and case["passed"]
        for case in CASES
    ))

    result_data = {
        "commands": COMMANDS,
        "native_test_names": native_test_names,
        "cases": CASES,
        "passed": not FAILURES,
        "failure_names": FAILURES,
        "assertion_counts": {
            "total": len(CASES),
            "passed": sum(1 for case in CASES if case["passed"]),
            "failed": sum(1 for case in CASES if not case["passed"]),
        },
    }
    (EVIDENCE / "results.json").write_text(
        json.dumps(sanitize(result_data), indent=2) + "\n", encoding="utf-8"
    )

    for case in CASES:
        print(
            f"{'PASS' if case['passed'] else 'FAIL'}: {case['name']}"
            f" | expected={case['expected']!r} actual={case['actual']!r}"
        )
    for command in COMMANDS:
        if command["argv"][0].endswith("wyag") or command["argv"][:2] in (
            ["make", "program"],
            ["make", "test"],
        ):
            print(
                f"COMMAND argv={command['argv']!r} "
                f"exit_status={command['exit_status']}"
            )
    print(f"Assertions: {result_data['assertion_counts']}")
    print(f"Evidence: {EVIDENCE}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())
