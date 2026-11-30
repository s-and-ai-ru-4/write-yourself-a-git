#!/usr/bin/env python3
"""Run native tests and verify cmd_init's optional path contract."""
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
REPORT = {"task": "R21-T030", "inputs": {}, "tools": {}, "checks": []}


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
    versions()
    run("tangle", ["make", "program"])
    run("native repository suite", ["make", "test"])
    sys.path.insert(0, str(ROOT))
    import libwyag

    with tempfile.TemporaryDirectory(prefix="r21-t030-") as tmp:
        base = Path(tmp)
        target, control = base / "wyag-repo", base / "git-repo"
        for path in (target, control):
            path.mkdir()
            (path / "notes.txt").write_text("alpha\n", encoding="utf-8")
            (path / "space name.txt").write_text("space\n", encoding="utf-8")
        REPORT["inputs"] = {"notes.txt": "alpha\\n", "space name.txt": "space\\n",
                            "staged": ["notes.txt", "space name.txt"], "unstaged": ["notes.txt"]}

        before_target = snapshot(target)
        run("init pre-populated worktree", [str(ROOT / "wyag"), "init", str(target)], expected_stdout="")
        after_target = snapshot(target)
        required = [".git/HEAD", ".git/config", ".git/description", ".git/objects",
                    ".git/refs/heads", ".git/refs/tags"]
        actual_init = {"before": before_target, "after": after_target,
                       "required_paths": [p for p in required if (target / p).exists()],
                       "stdout": "", "exit_status": 0}
        assert all((target / p).exists() for p in required), actual_init
        assert {k: v for k, v in after_target.items() if not k.startswith(".git/")} == before_target, actual_init
        record("explicit existing path state", ["wyag init <path>"], target,
               ["metadata created", "pre-existing files preserved", "no success output"], actual_init)

        default_dir = base / "default-path"
        default_dir.mkdir()
        default_result = run("omitted path defaults to current directory", [str(ROOT / "wyag"), "init"],
                             cwd=default_dir, expected_stdout="")
        default_state = {"exit_status": default_result.returncode, "stdout": default_result.stdout,
                         "HEAD": (default_dir / ".git/HEAD").read_text(encoding="utf-8"),
                         "gitdir_exists": (default_dir / ".git").is_dir()}
        assert default_result.stderr == "" and default_state["gitdir_exists"], default_state
        record("default path", ["wyag init"], default_dir,
               ["exit_status: 0", "stdout empty", "gitdir created"], default_state)

        parent = base / "missing-parent"
        parent.mkdir()
        missing = parent / "new-repo"
        missing_result = run("missing target path is created", [str(ROOT / "wyag"), "init", "new-repo"],
                             cwd=parent, expected_stdout="")
        missing_state = {"exit_status": missing_result.returncode, "stdout": missing_result.stdout,
                         "target_created": missing.is_dir(), "HEAD": (missing / ".git/HEAD").read_text(encoding="utf-8")}
        assert missing_result.stderr == "" and missing_state["target_created"], missing_state
        record("missing explicit target", ["wyag init new-repo"], parent,
               ["exit_status: 0", "stdout empty", "target and metadata created"], missing_state)

        blocked = base / "regular-file"
        blocked.write_text("preserve me\n", encoding="utf-8")
        before = snapshot(base)
        run("regular-file path rejected", [str(ROOT / "wyag"), "init", str(blocked)], expected_status=1)
        after = snapshot(base)
        assert before == after, {"before": before, "after": after}
        record("unsupported regular-file path leaves state unchanged", ["wyag init <regular-file>"], blocked,
               ["non-zero exit status", "all fixture files unchanged"], {"before": before, "after": after})

        run("Git control init", ["git", "-c", "init.defaultBranch=master", "init", "-q"], cwd=control)
        git_head = run("Git HEAD ref", ["git", "symbolic-ref", "HEAD"], cwd=control).stdout.strip()
        wyag_head = (target / ".git/HEAD").read_text(encoding="utf-8").split(":", 1)[1].strip()
        assert git_head == wyag_head, (git_head, wyag_head)
        run("Wyag stage fixture", [str(ROOT / "wyag"), "add", "space name.txt", "notes.txt"], cwd=target)
        run("Git stage fixture", ["git", "add", "notes.txt", "space name.txt"], cwd=control)
        (target / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        (control / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        wyag_entries = {entry.name: entry.sha for entry in libwyag.index_read(libwyag.repo_find(str(target))).entries}
        git_stage = run("Git staged index", ["git", "ls-files", "--stage"], cwd=control).stdout
        git_entries = {line.split("\t", 1)[1]: line.split()[1] for line in git_stage.splitlines()}
        staged = run("Git staged paths", ["git", "diff", "--cached", "--name-only"], cwd=control).stdout.splitlines()
        unstaged = run("Git unstaged paths", ["git", "diff", "--name-only"], cwd=control).stdout.splitlines()
        index_state = {"wyag_index": wyag_entries, "git_index": git_entries,
                       "staged_paths": staged, "unstaged_paths": unstaged,
                       "wyag_HEAD": wyag_head, "git_HEAD": git_head}
        assert wyag_entries == git_entries and staged == ["notes.txt", "space name.txt"] and unstaged == ["notes.txt"], index_state
        record("staged, unstaged, index and ref parity", ["index_read", "git ls-files --stage", "git diff", "git symbolic-ref HEAD"],
               base, ["matching index entries", "same HEAD ref", "notes.txt unstaged"], index_state)
        temp_path = str(base)
    cleaned = not Path(temp_path).exists()
    record("temporary fixture cleanup", ["TemporaryDirectory cleanup"], HERE,
           {"temporary directory removed": True}, {"temporary directory": temp_path, "removed": cleaned})
    assert cleaned, temp_path


try:
    main()
finally:
    (HERE / "evidence.json").write_text(json.dumps(REPORT, indent=2) + "\n", encoding="utf-8")
print("R21-T030: cmd_init path contract checks passed")
