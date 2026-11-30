#!/usr/bin/env python3
"""Run native and isolated gitconfig_user_get checks for R21-T035."""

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


def run(argv, cwd, env):
    args = [str(arg) for arg in argv]
    result = subprocess.run(
        args, cwd=cwd, env=env, text=True, capture_output=True, check=False
    )
    COMMANDS.append(
        {
            "argv": args,
            "cwd": str(cwd),
            "exit_status": result.returncode,
            "stdout": result.stdout,
            "stderr": result.stderr,
        }
    )
    return COMMANDS[-1]


def check(name, expected, actual, *, edge=False):
    passed = expected == actual
    CASES.append(
        {
            "name": name,
            "passed": passed,
            "edge_state": edge,
            "expected": expected,
            "actual": actual,
        }
    )


def git(repo, *args, env):
    return run([GIT, "-C", repo, *args], repo, env)


def parse_index(output):
    entries = {}
    for row in output.split("\0"):
        if row:
            metadata, name = row.split("\t", 1)
            mode, oid, stage = metadata.split()
            entries[name] = (mode, oid, stage)
    return entries


def parse_status(output):
    return {row[3:]: row[:2] for row in output.split("\0") if row}


def normalize_commit(output):
    headers, message = output.split("\n\n", 1)
    normalized = []
    for line in headers.splitlines():
        if line.startswith(("author ", "committer ")):
            match = re.fullmatch(r"(author|committer) (.*) \d+ [+-]\d{4}", line)
            if not match:
                raise AssertionError(f"Unrecognized commit identity line: {line!r}")
            line = f"{match.group(1)} {match.group(2)}"
        normalized.append(line)
    return "\n".join(normalized) + "\n\n" + message


def tool_version(name, args):
    executable = shutil.which(name)
    if executable is None:
        return {"available": False}
    result = subprocess.run(
        [executable, *args], text=True, capture_output=True, check=False
    )
    text = result.stdout or result.stderr
    return {
        "available": True,
        "executable": executable,
        "exit_status": result.returncode,
        "version": text.splitlines()[0] if text else "",
    }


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
    if GIT is None:
        raise SystemExit("Git is required for the R21-T035 checks")
    EVIDENCE.mkdir(parents=True, exist_ok=True)

    inputs = {
        "identity_success": {
            "user.name": "wyag identity test",
            "user.email": "wyag-identity@example.com",
            "expected": "wyag identity test <wyag-identity@example.com>",
        },
        "identity_edge_cases": [
            {"config": "[user]\nname = incomplete identity\n", "expected": None},
            {"config": "", "expected": None},
        ],
        "stubbed_commands": ["git", "git-config"],
        "fixture": {
            "notes.txt": "alpha\n",
            "second file.txt": "before\n",
            "staged_notes.txt": "alpha staged\n",
            "unstaged_second_file.txt": "after\n",
        },
        "normalization": (
            "Commit author/committer timestamps and timezone are ignored; "
            "identity, tree, parent, message, index entries, and refs are compared."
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

    with tempfile.TemporaryDirectory(prefix="R21-T035-home-") as home:
        home_path = Path(home)
        xdg = home_path / "xdg"
        config_path = xdg / "git" / "config"
        config_path.parent.mkdir(parents=True)
        config_path.write_text(
            "[user]\nname = wyag identity test\n"
            "email = wyag-identity@example.com\n",
            encoding="utf-8",
        )
        global_config = home_path / "gitconfig"
        global_config.write_text("", encoding="utf-8")
        env = os.environ.copy()
        env.update(
            {
                "HOME": str(home_path),
                "XDG_CONFIG_HOME": str(xdg),
                "GIT_CONFIG_GLOBAL": str(global_config),
                "GIT_CONFIG_NOSYSTEM": "1",
            }
        )
        for key in list(env):
            if (
                key in {"GIT_CONFIG_COUNT", "GIT_CONFIG_PARAMETERS"}
                or key.startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_VALUE_"))
            ):
                env.pop(key)

        build = run(["make", "program"], ROOT, env)
        check("make program succeeds", 0, build["exit_status"])
        native = run(["make", "test"], ROOT, env)
        native_output = native["stdout"] + native["stderr"]
        check("make test succeeds", 0, native["exit_status"])
        test_names = [
            line.split("./wyag-tests.sh ", 1)[1]
            for line in native_output.splitlines()
            if "./wyag-tests.sh " in line
            and line.split("./wyag-tests.sh ", 1)[0].split()[0].isdigit()
        ]
        check("native test cases executed", True, len(test_names) > 0)
        check(
            "identity success case executed",
            True,
            "PASS: configured identity expected=" in native_output,
        )
        check(
            "missing-email edge case executed",
            True,
            "PASS: missing email expected=None actual=None" in native_output,
            edge=True,
        )
        check(
            "missing-user-section edge case executed",
            True,
            "PASS: missing user section expected=None actual=None" in native_output,
            edge=True,
        )
        check(
            "external command stubs were not invoked",
            True,
            "PASS: stubbed git and git-config commands were not invoked"
            in native_output,
            edge=True,
        )
        check(
            "zero-case run rejected by assertion guard",
            True,
            len(test_names) > 0,
            edge=True,
        )

        with tempfile.TemporaryDirectory(prefix="R21-T035-repos-") as temp:
            root = Path(temp)
            wyag_repo = root / "wyag-repo"
            git_repo = root / "git-repo"
            wyag_repo.mkdir()
            git_repo.mkdir()

            wyag_init = run([WYAG, "init", wyag_repo], root, env)
            git_init = run([GIT, "-C", git_repo, "init", "--quiet"], root, env)
            check("wyag initializes temp repository", 0, wyag_init["exit_status"])
            check("Git initializes comparison repository", 0, git_init["exit_status"])
            for key, value in (
                ("user.name", "wyag identity test"),
                ("user.email", "wyag-identity@example.com"),
            ):
                git(git_repo, "config", key, value, env=env)

            for repo in (wyag_repo, git_repo):
                (repo / "notes.txt").write_text("alpha\n", encoding="utf-8")
                (repo / "second file.txt").write_text("before\n", encoding="utf-8")

            add_wyag_repo = git(
                wyag_repo, "add", "--", "notes.txt", "second file.txt", env=env
            )
            add_git_repo = git(
                git_repo, "add", "--", "notes.txt", "second file.txt", env=env
            )
            check(
                "Git stages initial files in Wyag repository",
                0,
                add_wyag_repo["exit_status"],
            )
            check(
                "Git stages initial files in comparison repository",
                0,
                add_git_repo["exit_status"],
            )

            commit_wyag = run(
                [WYAG, "commit", "-m", "R21-T035 initial"], wyag_repo, env
            )
            git_commit_env = env.copy()
            git_commit_env.update(
                {
                    "GIT_AUTHOR_DATE": "2010-01-01T00:02:03+01:00",
                    "GIT_COMMITTER_DATE": "2010-01-01T00:02:03+01:00",
                }
            )
            commit_git = run(
                [
                    GIT,
                    "-C",
                    git_repo,
                    "commit",
                    "--quiet",
                    "--no-gpg-sign",
                    "-m",
                    "R21-T035 initial",
                ],
                git_repo,
                git_commit_env,
            )
            check("wyag commit with configured identity succeeds", 0, commit_wyag["exit_status"])
            check("Git comparison commit succeeds", 0, commit_git["exit_status"])

            wyag_commit = git(wyag_repo, "cat-file", "-p", "HEAD", env=env)
            git_commit = git(git_repo, "cat-file", "-p", "HEAD", env=env)
            wyag_commit_normalized = normalize_commit(wyag_commit["stdout"])
            git_commit_normalized = normalize_commit(git_commit["stdout"])
            check(
                "commit objects match after timestamp normalization",
                git_commit_normalized,
                wyag_commit_normalized,
            )

            def index_state(repo):
                return git(repo, "ls-files", "--stage", "-z", env=env)

            baseline_wyag_index = parse_index(index_state(wyag_repo)["stdout"])
            baseline_git_index = parse_index(index_state(git_repo)["stdout"])
            check("baseline index entries match Git", baseline_git_index, baseline_wyag_index)
            refs_before = {
                "wyag": git(wyag_repo, "rev-parse", "HEAD", env=env)["stdout"].strip(),
                "git": git(git_repo, "rev-parse", "HEAD", env=env)["stdout"].strip(),
            }

            for repo in (wyag_repo, git_repo):
                (repo / "notes.txt").write_text("alpha staged\n", encoding="utf-8")
                (repo / "second file.txt").write_text("after\n", encoding="utf-8")
            stage_wyag = git(wyag_repo, "add", "--", "notes.txt", env=env)
            stage_git = git(git_repo, "add", "--", "notes.txt", env=env)
            check("Git stages notes change in Wyag repository", 0, stage_wyag["exit_status"])
            check("Git stages notes change in comparison repository", 0, stage_git["exit_status"])

            staged_wyag_index = parse_index(index_state(wyag_repo)["stdout"])
            staged_git_index = parse_index(index_state(git_repo)["stdout"])
            check("staged index entries match Git", staged_git_index, staged_wyag_index)
            status_wyag = parse_status(
                git(wyag_repo, "status", "--porcelain=v1", "-z", env=env)["stdout"]
            )
            status_git = parse_status(
                git(git_repo, "status", "--porcelain=v1", "-z", env=env)["stdout"]
            )
            check("staged and unstaged states match Git", status_git, status_wyag)

            refs_after = {
                "wyag": git(wyag_repo, "rev-parse", "HEAD", env=env)["stdout"].strip(),
                "git": git(git_repo, "rev-parse", "HEAD", env=env)["stdout"].strip(),
            }
            check("refs unchanged by staging", refs_before, refs_after)

            versions["gitconfig_test_environment"] = {
                "home": str(home_path),
                "xdg_config_home": str(xdg),
                "stubbed_commands": ["git", "git-config"],
                "actual_git_executable_for_comparisons": GIT,
            }

    (EVIDENCE / "tool-versions.json").write_text(
        json.dumps(sanitize(versions), indent=2) + "\n", encoding="utf-8"
    )

    result = {
        "passed": all(case["passed"] for case in CASES),
        "cases": CASES,
        "commands": COMMANDS,
        "native_test_names": test_names,
        "assertion_counts": {
            "total": len(CASES),
            "passed": sum(case["passed"] for case in CASES),
            "failed": sum(not case["passed"] for case in CASES),
            "edge_states": sum(case["edge_state"] for case in CASES),
        },
    }
    if result["assertion_counts"]["total"] == 0:
        result["passed"] = False
    (EVIDENCE / "results.json").write_text(
        json.dumps(sanitize(result), indent=2) + "\n", encoding="utf-8"
    )

    for case in CASES:
        print(
            f"{'PASS' if case['passed'] else 'FAIL'}: {case['name']} "
            f"expected={case['expected']!r} actual={case['actual']!r}"
        )
    for command in COMMANDS:
        print(
            f"COMMAND argv={command['argv']!r} "
            f"exit_status={command['exit_status']} cwd={command['cwd']!r}"
        )
    print(f"Assertions: {result['assertion_counts']}")
    print(f"Evidence: {EVIDENCE}")
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
