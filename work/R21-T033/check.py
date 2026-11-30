#!/usr/bin/env python3
"""Rebuild, run native tests, and compare repo_create state transitions."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ENV = os.environ.copy()
ENV["PATH"] = f"/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:{Path(sys.executable).parent}:{ENV.get('PATH', '')}"
ENV["GIT_CONFIG_GLOBAL"] = os.devnull
ENV["GIT_CONFIG_NOSYSTEM"] = "1"
REPORT = {"task": "R21-T033", "inputs": {}, "tools": {}, "checks": []}


def record(name, args, cwd, expected, actual):
    REPORT["checks"].append({"name": name, "arguments": list(map(str, args)), "cwd": str(cwd),
                             "expected": expected, "actual": actual})


def run(name, args, cwd=ROOT, expected_status=0, expected_stdout=None):
    result = subprocess.run(args, cwd=cwd, env=ENV, text=True, capture_output=True)
    actual = {"exit_status": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    expected = {"exit_status": expected_status}
    if expected_stdout is not None:
        expected["stdout"] = expected_stdout
    record(name, args, cwd, expected, actual)
    assert result.returncode == expected_status, f"{name}: {actual}"
    if expected_stdout is not None:
        assert result.stdout == expected_stdout, f"{name}: expected {expected_stdout!r}, got {result.stdout!r}"
    return result


def snapshot(path):
    return {str(item.relative_to(path)): hashlib.sha256(item.read_bytes()).hexdigest()
            for item in sorted(path.rglob("*")) if item.is_file()}


def versions():
    for name, args in (("Python", [sys.executable, "--version"]), ("Git", ["git", "--version"]),
                       ("GNU make", ["make", "--version"]), ("Emacs", ["emacs", "--version"])):
        result = subprocess.run(args, env=ENV, text=True, capture_output=True)
        REPORT["tools"][name] = (result.stdout or result.stderr).splitlines()[0]


def main():
    sys.path.insert(0, str(ROOT))
    import libwyag

    versions()
    run("tangle", ["make", "program"])
    run("native repository suite", ["make", "test"])
    with tempfile.TemporaryDirectory(prefix="r21-t033-") as tmp:
        base = Path(tmp)
        target, control = base / "wyag-repo", base / "git-repo"
        for path in (target, control):
            path.mkdir()
            (path / "notes.txt").write_text("alpha\n", encoding="utf-8")
            (path / "space name.txt").write_text("space\n", encoding="utf-8")
        REPORT["inputs"] = {"notes.txt": "alpha\\n", "space name.txt": "space\\n",
                            "staged": ["notes.txt", "space name.txt"], "unstaged": ["notes.txt"]}
        before_files = snapshot(target)
        repo = libwyag.repo_create(str(target))
        expected_git_files = ["HEAD", "config", "description"]
        required_dirs = ["branches", "objects", "refs/heads", "refs/tags"]
        created_files = snapshot(target)
        actual = {"before_worktree_files": before_files, "after_worktree_files": created_files,
                  "HEAD_file": (target / ".git/HEAD").read_text(encoding="utf-8"),
                  "required_git_files": [p for p in expected_git_files if (target / ".git" / p).is_file()],
                  "required_git_dirs": [p for p in required_dirs if (target / ".git" / p).is_dir()]}
        assert all((target / ".git" / name).is_file() for name in expected_git_files), actual
        assert all((target / ".git" / name).is_dir() for name in required_dirs), actual
        assert actual["HEAD_file"].strip() == "ref: refs/heads/master", actual
        assert {k: v for k, v in created_files.items() if not k.startswith(".git/")} == before_files, actual
        record("repo_create success transition", ["repo_create(existing worktree)"], target,
               ["create Git metadata", "preserve existing worktree files"], actual)

        run("Git control init", ["git", "-c", "init.defaultBranch=master", "init", "-q"], cwd=control)
        target_head = (target / ".git/HEAD").read_text(encoding="utf-8").split(":", 1)[1].strip()
        control_head = run("Git symbolic HEAD", ["git", "symbolic-ref", "HEAD"], cwd=control).stdout.strip()
        assert target_head == control_head, (target_head, control_head)
        run("wyag add fixture files", [str(ROOT / "wyag"), "add", "notes.txt", "space name.txt"], cwd=target)
        run("Git stage fixture files", ["git", "add", "notes.txt", "space name.txt"], cwd=control)
        (target / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        (control / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        wyag_entries = {entry.name: entry.sha for entry in libwyag.index_read(repo).entries}
        git_stage = run("Git staged index snapshot", ["git", "ls-files", "--stage"], cwd=control).stdout
        git_entries = {line.split("\t", 1)[1]: line.split()[1] for line in git_stage.splitlines()}
        staged = run("Git staged paths", ["git", "diff", "--cached", "--name-only"], cwd=control).stdout.splitlines()
        unstaged = run("Git unstaged paths", ["git", "diff", "--name-only"], cwd=control).stdout.splitlines()
        state = {"wyag_index": wyag_entries, "git_index": git_entries, "staged_paths": staged,
                 "unstaged_paths": unstaged, "wyag_HEAD": target_head, "git_HEAD": control_head}
        assert wyag_entries == git_entries, state
        assert staged == ["notes.txt", "space name.txt"] and unstaged == ["notes.txt"], state
        record("index, ref, staged and unstaged comparison", ["index_read", "git ls-files --stage", "git diff"], base,
               ["same index entries", "same HEAD ref", "notes.txt unstaged"], state)

        blocked = base / "blocked"
        (blocked / ".git").mkdir(parents=True)
        (blocked / ".git/sentinel").write_text("keep me\n", encoding="utf-8")
        (blocked / "unrelated.txt").write_text("unchanged\n", encoding="utf-8")
        before = snapshot(blocked)
        try:
            libwyag.repo_create(str(blocked))
        except Exception as error:
            actual = {"exception": type(error).__name__, "message": str(error), "after": snapshot(blocked)}
        else:
            raise AssertionError("repo_create accepted a non-empty .git directory")
        assert actual["after"] == before, {"before": before, **actual}
        assert "not empty" in actual["message"], actual
        record("reject non-empty gitdir without unrelated changes", ["repo_create(blocked)"], blocked,
               {"raises": "not empty", "files unchanged": before}, {"before": before, **actual})


try:
    main()
finally:
    (HERE / "evidence.json").write_text(json.dumps(REPORT, indent=2) + "\n", encoding="utf-8")
print("R21-T033: all state-transition checks passed")
