#!/usr/bin/env python3
"""Run the native suite and repeatable, isolated cmd_rev_parse checks."""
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
ENV["GIT_AUTHOR_NAME"] = ENV["GIT_COMMITTER_NAME"] = "R21-T028 check"
ENV["GIT_AUTHOR_EMAIL"] = ENV["GIT_COMMITTER_EMAIL"] = "r21-t028@example.invalid"
ENV["GIT_AUTHOR_DATE"] = ENV["GIT_COMMITTER_DATE"] = "2020-01-01T00:00:00+0000"
REPORT = {"task": "R21-T028", "inputs": {}, "tools": {}, "checks": []}


def record(name, args, cwd, expected, actual):
    REPORT["checks"].append({"name": name, "arguments": list(map(str, args)), "cwd": str(cwd),
                             "expected": expected, "actual": actual})


def run(name, args, cwd=ROOT, expected_status=0, expected_stdout=None, input_text=None):
    result = subprocess.run(args, cwd=cwd, env=ENV, text=True, capture_output=True, input=input_text)
    actual = {"exit_status": result.returncode, "stdout": result.stdout, "stderr": result.stderr}
    expected = {"exit_status": expected_status}
    if expected_stdout is not None:
        expected["stdout"] = expected_stdout
    record(name, args, cwd, expected, actual)
    assert result.returncode == expected_status, f"{name}: {actual}"
    if expected_stdout is not None:
        assert result.stdout == expected_stdout, f"{name}: expected {expected_stdout!r}, got {result.stdout!r}"
    return result


def versions():
    for name, args in (("Python", [sys.executable, "--version"]), ("Git", ["git", "--version"]),
                       ("GNU make", ["make", "--version"]), ("Emacs", ["emacs", "--version"])):
        result = subprocess.run(args, env=ENV, text=True, capture_output=True)
        REPORT["tools"][name] = (result.stdout or result.stderr).splitlines()[0]


def main():
    versions()
    run("tangle", ["make", "program"])
    run("native repository suite", ["make", "test"])
    sys.path.insert(0, str(ROOT))
    import libwyag

    with tempfile.TemporaryDirectory(prefix="r21-t028-") as tmp:
        base = Path(tmp)
        target, control = base / "wyag-repo", base / "git-repo"
        for path in (target, control):
            path.mkdir()
            (path / "notes.txt").write_text("alpha\n", encoding="utf-8")
            (path / "space name.txt").write_text("space\n", encoding="utf-8")
        REPORT["inputs"] = {"notes.txt": "alpha\\n", "space name.txt": "space\\n",
                            "staged": ["notes.txt", "space name.txt"], "unstaged": ["notes.txt"],
                            "commit_metadata": "fixed check identity and timestamp"}
        run("wyag init", [str(ROOT / "wyag"), "init", str(target)])
        run("Git control init", ["git", "-c", "init.defaultBranch=master", "init", "-q"], cwd=control)
        # Stage one path at a time in Git's path order.  cmd_add builds a set
        # from its arguments, so multi-path insertion order is not stable.
        run("wyag stage notes fixture", [str(ROOT / "wyag"), "add", "notes.txt"], cwd=target)
        run("wyag stage spaced fixture", [str(ROOT / "wyag"), "add", "space name.txt"], cwd=target)
        run("Git stage fixture", ["git", "add", "notes.txt", "space name.txt"], cwd=control)
        (target / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        (control / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        wyag_index = libwyag.index_read(libwyag.repo_find(str(target)))
        wyag_entries = {entry.name: (f"{entry.mode_type:02o}{entry.mode_perms:04o}", entry.sha)
                        for entry in wyag_index.entries}
        git_stage = run("Git staged index", ["git", "ls-files", "--stage"], cwd=control).stdout
        git_entries = {line.split("\t", 1)[1]: (line.split()[0], line.split()[1])
                       for line in git_stage.splitlines()}
        staged = run("Git staged paths", ["git", "diff", "--cached", "--name-only"], cwd=control).stdout.splitlines()
        unstaged = run("Git unstaged paths", ["git", "diff", "--name-only"], cwd=control).stdout.splitlines()
        index_state = {"wyag_index": wyag_entries, "git_index": git_entries,
                       "staged_paths": staged, "unstaged_paths": unstaged}
        ordered_paths = [entry.name for entry in wyag_index.entries]
        assert (wyag_entries == git_entries and ordered_paths == ["notes.txt", "space name.txt"]
                and staged == ["notes.txt", "space name.txt"] and unstaged == ["notes.txt"]), index_state
        record("staged and unstaged fixture", ["index_read", "git ls-files --stage", "git diff"], base,
               ["matching index", "two staged paths", "notes.txt unstaged"], index_state)

        target_tree = run("Git write-tree in Wyag repository", ["git", "write-tree"], cwd=target).stdout
        control_tree = run("Git control write-tree", ["git", "write-tree"], cwd=control).stdout
        assert target_tree == control_tree, (target_tree, control_tree)
        commit_data = (f"tree {target_tree.strip()}\n"
                       "author R21-T028 check <r21-t028@example.invalid> 1577836800 +0000\n"
                       "committer R21-T028 check <r21-t028@example.invalid> 1577836800 +0000\n\n"
                       "fixture\n")
        target_commit = run("write deterministic commit object in Wyag repository",
                            ["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=target,
                            input_text=commit_data).stdout
        control_commit = run("write deterministic control commit object",
                             ["git", "hash-object", "-t", "commit", "-w", "--stdin"], cwd=control,
                             input_text=commit_data).stdout
        assert target_commit == control_commit, (target_commit, control_commit)
        run("set Wyag repository HEAD ref", ["git", "update-ref", "refs/heads/master", target_commit.strip()], cwd=target)
        run("set Git control HEAD ref", ["git", "update-ref", "refs/heads/master", control_commit.strip()], cwd=control)
        expected_head = run("Git resolve HEAD", ["git", "rev-parse", "HEAD"], cwd=control).stdout
        actual_head = run("Wyag resolve HEAD", [str(ROOT / "wyag"), "rev-parse", "HEAD"], cwd=target).stdout
        assert actual_head == expected_head, (actual_head, expected_head)
        record("untyped ref resolution", ["wyag rev-parse HEAD"], target, expected_head, actual_head)

        typed_head = run("Wyag typed commit", [str(ROOT / "wyag"), "rev-parse", "--wyag-type", "commit", "HEAD"], cwd=target).stdout
        assert typed_head == expected_head, (typed_head, expected_head)
        record("commit type filter", ["wyag rev-parse --wyag-type commit HEAD"], target, expected_head, typed_head)
        expected_tree = run("Git resolve commit tree", ["git", "rev-parse", "HEAD^{tree}"], cwd=control).stdout
        actual_tree = run("Wyag typed tree", [str(ROOT / "wyag"), "rev-parse", "--wyag-type", "tree", "HEAD"], cwd=target).stdout
        assert actual_tree == expected_tree, (actual_tree, expected_tree)
        record("tree type filter", ["wyag rev-parse --wyag-type tree HEAD"], target, expected_tree, actual_tree)

        head_before = (target / ".git/HEAD").read_text(encoding="utf-8")
        run("invalid type failure propagates", [str(ROOT / "wyag"), "rev-parse", "--wyag-type", "invalid", "HEAD"],
            cwd=target, expected_status=2)
        head_after = (target / ".git/HEAD").read_text(encoding="utf-8")
        assert head_before == head_after, (head_before, head_after)
        record("invalid type leaves ref unchanged", ["wyag rev-parse --wyag-type invalid HEAD"], target,
               head_before, head_after)
        temp_path = str(base)
    cleaned = not Path(temp_path).exists()
    record("temporary state cleanup", ["TemporaryDirectory cleanup"], HERE,
           {"temporary directory removed": True}, {"temporary directory": temp_path, "removed": cleaned})
    assert cleaned, temp_path


try:
    main()
finally:
    (HERE / "evidence.json").write_text(json.dumps(REPORT, indent=2) + "\n", encoding="utf-8")
print("R21-T028: repeatable rev-parse checks passed")
