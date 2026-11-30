#!/usr/bin/env python3
"""Rebuild, run native tests, and verify object_hash argument boundaries."""
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
PYTHON_BIN = Path(sys.executable).parent
ENV = os.environ.copy()
ENV["PATH"] = f"/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:{PYTHON_BIN}:{ENV.get('PATH', '')}"
ENV["GIT_CONFIG_GLOBAL"] = os.devnull
ENV["GIT_CONFIG_NOSYSTEM"] = "1"
REPORT = {"task": "R21-T032", "inputs": {}, "tools": {}, "checks": []}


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

    with tempfile.TemporaryDirectory(prefix="r21-t032-") as tmp:
        base = Path(tmp)
        target, control = base / "wyag-repo", base / "git-repo"
        for path in (target, control):
            path.mkdir()
            (path / "notes.txt").write_text("alpha\n", encoding="utf-8")
            (path / "space name.txt").write_text("space\n", encoding="utf-8")
        REPORT["inputs"] = {"notes.txt": "alpha\\n", "space name.txt": "space\\n",
                            "staged": ["notes.txt", "space name.txt"], "unstaged": ["notes.txt"]}
        run("wyag init", [str(ROOT / "wyag"), "init", str(target)])
        run("git init", ["git", "-c", "init.defaultBranch=master", "init", "-q"], cwd=control)
        run("wyag add staged inputs", [str(ROOT / "wyag"), "add", "notes.txt", "space name.txt"], cwd=target)
        run("git add staged inputs", ["git", "add", "notes.txt", "space name.txt"], cwd=control)
        (target / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        (control / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        wyag_repo = libwyag.repo_find(str(target))
        wyag_entries = {entry.name: entry.sha for entry in libwyag.index_read(wyag_repo).entries}
        git_stage = run("Git staged index snapshot", ["git", "ls-files", "--stage"], cwd=control).stdout
        git_entries = {line.split("\t", 1)[1]: line.split()[1] for line in git_stage.splitlines()}
        actual_state = {"wyag_index": wyag_entries, "git_index": git_entries,
                        "git_staged_paths": run("Git staged paths", ["git", "diff", "--cached", "--name-only"], cwd=control).stdout.splitlines(),
                        "git_unstaged_paths": run("Git unstaged paths", ["git", "diff", "--name-only"], cwd=control).stdout.splitlines(),
                        "wyag_HEAD_file": (target / ".git/HEAD").read_text(encoding="utf-8"),
                        "git_HEAD": run("Git HEAD ref", ["git", "symbolic-ref", "HEAD"], cwd=control).stdout}
        actual_state["wyag_HEAD"] = actual_state["wyag_HEAD_file"].split(":", 1)[1].strip()
        assert wyag_entries == git_entries, actual_state
        assert actual_state["git_staged_paths"] == ["notes.txt", "space name.txt"], actual_state
        assert actual_state["git_unstaged_paths"] == ["notes.txt"], actual_state
        assert actual_state["wyag_HEAD"] == actual_state["git_HEAD"].strip(), actual_state
        record("staged and unstaged repository state", ["index_read", "git ls-files --stage", "git diff"], base,
               ["same index entries", "two staged paths", "notes.txt unstaged", "same HEAD ref"], actual_state)

        notes = target / "notes.txt"
        expected_hash = subprocess.run(["git", "hash-object", str(notes)], cwd=control, env=ENV,
                                       text=True, capture_output=True, check=True).stdout
        run("minimum CLI arguments", [str(ROOT / "wyag"), "hash-object", str(notes)], expected_stdout=expected_hash)
        run("optional CLI type", [str(ROOT / "wyag"), "hash-object", "-t", "blob", str(notes)], expected_stdout=expected_hash)

        before_objects = sorted(str(path.relative_to(target / ".git")) for path in (target / ".git/objects").rglob("*") if path.is_file())
        run("invalid CLI type", [str(ROOT / "wyag"), "hash-object", "-t", "invalid", str(notes)], expected_status=2)
        after_objects = sorted(str(path.relative_to(target / ".git")) for path in (target / ".git/objects").rglob("*") if path.is_file())
        assert before_objects == after_objects, (before_objects, after_objects)
        record("invalid type leaves object store unchanged", ["find .git/objects before and after"], target,
               before_objects, after_objects)

        content = b"optional repo argument\n"
        digest_expected = hashlib.sha1(b"blob " + str(len(content)).encode() + b"\0" + content).hexdigest()
        digest = libwyag.object_hash(io.BytesIO(content), b"blob", wyag_repo)
        object_path = target / ".git/objects" / digest[:2] / digest[2:]
        actual = {"arguments": ["fd", "b'blob'", "repo"], "digest": digest, "stored": object_path.is_file()}
        assert digest == digest_expected and object_path.is_file(), actual
        record("optional repo argument", ["object_hash(fd, b'blob', repo)"], target,
               {"digest": digest_expected, "stored": True}, actual)

        try:
            libwyag.object_hash(io.BytesIO(content), b"unknown")
        except Exception as error:
            actual = {"exception": type(error).__name__, "message": str(error)}
        else:
            raise AssertionError("object_hash accepted an unsupported type")
        record("unsupported API type", ["object_hash(fd, b'unknown')"], target,
               {"exception": "Exception", "message contains": "Unknown type"}, actual)
        assert "Unknown type" in actual["message"], actual


try:
    main()
finally:
    (HERE / "evidence.json").write_text(json.dumps(REPORT, indent=2) + "\n", encoding="utf-8")
print("R21-T032: all argument-boundary checks passed")
