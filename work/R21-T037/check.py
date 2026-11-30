#!/usr/bin/env python3
"""Execute the documented commit_create example and compare it with Git."""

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


def normalize_commit(raw):
    headers, message = raw.split("\n\n", 1)
    normalized = []
    for line in headers.splitlines():
        if line.startswith("parent "):
            line = "parent <present>"
        elif line.startswith(("author ", "committer ")):
            match = re.fullmatch(r"(author|committer) (.*) \d+ [+-]\d{4}", line)
            if not match:
                raise AssertionError(f"Unrecognized commit identity line: {line!r}")
            line = f"{match.group(1)} {match.group(2)}"
        normalized.append(line)
    return "\n".join(normalized) + "\n\n" + message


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
            "PATH": f"{ROOT}{os.pathsep}{env.get('PATH', '')}",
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
    org = (ROOT / "write-yourself-a-git.org").read_text(encoding="utf-8")
    heading = org.index("*** A tested commit example")
    match = re.search(
        r"#\+BEGIN_SRC sh :eval never\s*\n(.*?)\n#\+END_SRC",
        org[heading:],
        re.S | re.I,
    )
    if match is None:
        raise SystemExit("R21-T037 shell example block was not found")
    example_script = match.group(1) + "\n"
    example_commands = [
        line.strip()
        for line in example_script.splitlines()
        if line.strip() and not line.lstrip().startswith("#")
    ]
    inputs = {
        "documented_example_commands": example_commands,
        "fixture": {
            "notes.txt": ["alpha\n", "alpha staged\n"],
            "second file.txt": ["before\n", "after\n"],
        },
        "expected_final_status": {"second file.txt": " M"},
        "normalization": (
            "Compare tree ids, identity, parent presence, message, index, and status; "
            "normalize author/committer timestamps and parent hashes across repos."
        ),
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
        with tempfile.TemporaryDirectory(prefix="R21-T037-home-") as home:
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

            with tempfile.TemporaryDirectory(prefix="R21-T037-example-") as temp:
                sandbox = Path(temp) / "sandbox"
                sandbox.mkdir()
                example = run(
                    ["bash", "-e", "-x", "-c", example_script], sandbox, env
                )
                record("documented shell example succeeds", 0, example["exit_status"])
                wyag_repo = sandbox / "commit-example"
                actual_output = example["stdout"]
                expected_output = (
                    "Update notes only\n"
                    "alpha staged\n"
                    "before\n"
                    ' M "second file.txt"\n'
                )
                record("documented output matches the example", expected_output, actual_output)
                trace = [
                    line[2:]
                    for line in example["stderr"].splitlines()
                    if line.startswith("+ wyag ") or line.startswith("+ git ")
                ]
                record("documented commands executed", True, len(trace) >= 9)

                def git(repo, *args, input_text=None, command_env=env):
                    return run(
                        [GIT, "-C", repo, *args],
                        repo,
                        command_env,
                        input_text=input_text,
                    )

                wyag_head = git(wyag_repo, "rev-parse", "HEAD")
                wyag_commit = git(wyag_repo, "cat-file", "commit", "HEAD")
                wyag_tree = git(wyag_repo, "ls-tree", "-r", "-z", "HEAD")
                wyag_index = git(wyag_repo, "ls-files", "--stage", "-z")
                wyag_status = git(wyag_repo, "status", "--porcelain=v1", "-z")
                wyag_parent = git(wyag_repo, "rev-parse", "HEAD^")
                wyag_parent_notes = git(wyag_repo, "show", "HEAD^:notes.txt")
                wyag_parent_second = git(wyag_repo, "show", "HEAD^:second file.txt")
                wyag_refs = git(wyag_repo, "show-ref", "--head")
                record("documented HEAD ref exists", True, wyag_head["exit_status"] == 0)
                record("documented commit has one parent", True, wyag_parent["exit_status"] == 0)
                record("documented commit body", "Update notes only\n", wyag_commit["stdout"].split("\n\n", 1)[1])
                record("documented parent notes", "alpha\n", wyag_parent_notes["stdout"])
                record("documented parent second file", "before\n", wyag_parent_second["stdout"])
                record("staged notes are committed", "alpha staged\n", git(wyag_repo, "show", "HEAD:notes.txt")["stdout"])
                record("unstaged second file is excluded", "before\n", git(wyag_repo, "show", "HEAD:second file.txt")["stdout"])
                record("unstaged edit remains in worktree", "after\n", (wyag_repo / "second file.txt").read_text(encoding="utf-8"))
                record(
                    "staged and unstaged state after commit",
                    {"second file.txt": " M"},
                    parse_status(wyag_status["stdout"]),
                    edge_state=True,
                )
                record("WYAG HEAD ref points to commit", True, wyag_head["stdout"].strip() in wyag_refs["stdout"])

                reference = Path(temp) / "git-reference"
                reference.mkdir()
                ref_env = env.copy()
                ref_env.update(
                    {
                        "GIT_AUTHOR_DATE": "2010-01-01T00:02:03+01:00",
                        "GIT_COMMITTER_DATE": "2010-01-01T00:02:03+01:00",
                    }
                )
                git_init = git(reference, "init", "--quiet")
                record("Git reference repo initialized", 0, git_init["exit_status"])
                git(reference, "config", "user.name", "R21-T037 Example")
                git(reference, "config", "user.email", "r21-t037@example.invalid")
                (reference / "notes.txt").write_text("alpha\n", encoding="utf-8")
                (reference / "second file.txt").write_text("before\n", encoding="utf-8")
                git(reference, "add", "--", "notes.txt", "second file.txt")
                first_ref_commit = run(
                    [GIT, "-C", reference, "commit", "--quiet", "--no-gpg-sign", "-m", "Record initial files"],
                    reference,
                    ref_env,
                )
                record("Git reference initial commit succeeds", 0, first_ref_commit["exit_status"])
                (reference / "notes.txt").write_text("alpha staged\n", encoding="utf-8")
                git(reference, "add", "--", "notes.txt")
                (reference / "second file.txt").write_text("after\n", encoding="utf-8")
                second_ref_commit = run(
                    [GIT, "-C", reference, "commit", "--quiet", "--no-gpg-sign", "-m", "Update notes only"],
                    reference,
                    ref_env,
                )
                record("Git reference second commit succeeds", 0, second_ref_commit["exit_status"])

                ref_head = git(reference, "rev-parse", "HEAD")
                ref_commit = git(reference, "cat-file", "commit", "HEAD")
                ref_tree = git(reference, "ls-tree", "-r", "-z", "HEAD")
                ref_index = git(reference, "ls-files", "--stage", "-z")
                ref_status = git(reference, "status", "--porcelain=v1", "-z")
                record("WYAG and Git commit tree match", parse_tree(ref_tree["stdout"]), parse_tree(wyag_tree["stdout"]))
                record("commit object matches after timestamp normalization", normalize_commit(ref_commit["stdout"]), normalize_commit(wyag_commit["stdout"]))
                record("index entries match Git", parse_index(ref_index["stdout"]), parse_index(wyag_index["stdout"]))
                record("worktree status matches Git", parse_status(ref_status["stdout"]), parse_status(wyag_status["stdout"]))
                record("Git HEAD ref points to commit", True, ref_head["stdout"].strip() in git(reference, "show-ref", "--head")["stdout"])

                missing_identity = run(
                    [
                        sys.executable,
                        "-c",
                        "from datetime import datetime; from libwyag import repo_find,commit_create; "
                        "commit_create(repo_find(), '0'*40, None, None, datetime.now(), 'missing identity')",
                    ],
                    wyag_repo,
                    env,
                )
                record(
                    "missing identity is rejected with a clear error",
                    True,
                    missing_identity["exit_status"] != 0
                    and "commit author identity is not configured" in missing_identity["stderr"],
                    edge_state=True,
                )
                head_after_failure = git(wyag_repo, "rev-parse", "HEAD")
                index_after_failure = git(wyag_repo, "ls-files", "--stage", "-z")
                status_after_failure = git(wyag_repo, "status", "--porcelain=v1", "-z")
                refs_after_failure = git(wyag_repo, "show-ref", "--head")
                record("failed commit leaves HEAD unchanged", wyag_head["stdout"], head_after_failure["stdout"])
                record("failed commit leaves index unchanged", parse_index(wyag_index["stdout"]), parse_index(index_after_failure["stdout"]))
                record("failed commit leaves status unchanged", parse_status(wyag_status["stdout"]), parse_status(status_after_failure["stdout"]))
                record("failed commit leaves refs unchanged", wyag_refs["stdout"], refs_after_failure["stdout"])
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
        "at least one documented edge assertion",
        True,
        any(case["passed"] and case["edge_state"] for case in CASES),
        edge_state=True,
    )
    results = {
        "passed": not FAILURES,
        "commands": COMMANDS,
        "documented_commands_executed": trace if "trace" in locals() else [],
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
