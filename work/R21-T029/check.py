#!/usr/bin/env python3
"""Run native tests and prove the repo_create guard rejects a one-line mutant."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
ENV = os.environ.copy()
ENV["PATH"] = f"/opt/homebrew/opt/python@3.12/libexec/bin:/opt/homebrew/bin:{Path(sys.executable).parent}:{ENV.get('PATH', '')}"
ENV["GIT_CONFIG_GLOBAL"] = os.devnull
ENV["GIT_CONFIG_NOSYSTEM"] = "1"
REPORT = {"task": "R21-T029", "inputs": {}, "tools": {}, "checks": []}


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

    with tempfile.TemporaryDirectory(prefix="r21-t029-") as tmp:
        base = Path(tmp)
        target, control = base / "wyag-repo", base / "git-repo"
        for path in (target, control):
            path.mkdir()
            (path / "notes.txt").write_text("alpha\n", encoding="utf-8")
            (path / "space name.txt").write_text("space\n", encoding="utf-8")
        REPORT["inputs"] = {"notes.txt": "alpha\\n", "space name.txt": "space\\n",
                            "staged": ["notes.txt", "space name.txt"], "unstaged": ["notes.txt"]}
        repo = libwyag.repo_create(str(target))
        run("Git control init", ["git", "-c", "init.defaultBranch=master", "init", "-q"], cwd=control)
        run("Wyag stage fixture", [str(ROOT / "wyag"), "add", "space name.txt", "notes.txt"], cwd=target)
        run("Git stage fixture", ["git", "add", "notes.txt", "space name.txt"], cwd=control)
        (target / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        (control / "notes.txt").write_text("alpha edited\n", encoding="utf-8")
        wyag_entries = {entry.name: entry.sha for entry in libwyag.index_read(repo).entries}
        git_stage = run("Git index snapshot", ["git", "ls-files", "--stage"], cwd=control).stdout
        git_entries = {line.split("\t", 1)[1]: line.split()[1] for line in git_stage.splitlines()}
        staged = run("Git staged paths", ["git", "diff", "--cached", "--name-only"], cwd=control).stdout.splitlines()
        unstaged = run("Git unstaged paths", ["git", "diff", "--name-only"], cwd=control).stdout.splitlines()
        state = {"wyag_index": wyag_entries, "git_index": git_entries,
                 "staged_paths": staged, "unstaged_paths": unstaged,
                 "wyag_HEAD": (target / ".git/HEAD").read_text(encoding="utf-8").split(":", 1)[1].strip(),
                 "git_HEAD": run("Git HEAD ref", ["git", "symbolic-ref", "HEAD"], cwd=control).stdout.strip()}
        assert wyag_entries == git_entries and staged == ["notes.txt", "space name.txt"] and unstaged == ["notes.txt"], state
        assert state["wyag_HEAD"] == state["git_HEAD"], state
        record("staged, unstaged, index and ref parity", ["index_read", "git ls-files --stage", "git diff", "git symbolic-ref HEAD"],
               base, ["matching index entries", "same HEAD ref", "notes.txt unstaged"], state)

        blocked = base / "regression-repo"
        (blocked / ".git").mkdir(parents=True)
        (blocked / ".git/sentinel").write_text("keep me\n", encoding="utf-8")
        (blocked / "notes.txt").write_text("unrelated\n", encoding="utf-8")
        before = snapshot(blocked)
        run("original rejects non-empty gitdir", [sys.executable, str(ROOT / "wyag"), "init", str(blocked)],
            expected_status=1)
        after_original = snapshot(blocked)
        assert before == after_original, {"before": before, "after": after_original}
        record("original leaves valid rejection input untouched", ["wyag init regression-repo"], blocked,
               before, after_original)

        mutant_root = base / "mutant-source"
        mutant_root.mkdir()
        shutil.copy2(ROOT / "Makefile", mutant_root / "Makefile")
        original_line = "if os.path.exists(repo.gitdir) and os.listdir(repo.gitdir):"
        mutant_line = "if os.path.exists(repo.gitdir) and not os.listdir(repo.gitdir):"
        source = (ROOT / "write-yourself-a-git.org").read_text(encoding="utf-8")
        assert source.count(original_line) == 1, "expected one repo_create guard to mutate"
        (mutant_root / "write-yourself-a-git.org").write_text(source.replace(original_line, mutant_line, 1), encoding="utf-8")
        record("one-condition mutant", [original_line, "=>", mutant_line], mutant_root,
               {"changed occurrences": 1}, {"changed occurrences": 1})
        run("tangle one-condition mutant", ["make", "program"], cwd=mutant_root)
        mutant_status = run("mutant accepts regression input", [sys.executable, str(mutant_root / "wyag"),
                           "init", str(blocked)], expected_status=0)
        after_mutant = snapshot(blocked)
        assert after_mutant != before, {"before": before, "after mutant": after_mutant}
        assert (blocked / ".git/sentinel").read_text(encoding="utf-8") == "keep me\n", after_mutant
        record("regression kills mutant", [sys.executable, str(mutant_root / "wyag"), "init", str(blocked)], blocked,
               {"mutant exit status": 0, "regression expected status": "non-zero", "only temporary input changed": True},
               {"mutant exit status": mutant_status.returncode, "before": before, "after": after_mutant})
        temp_path = str(base)
    cleaned = not Path(temp_path).exists()
    record("temporary mutant and fixtures cleaned", ["TemporaryDirectory cleanup"], HERE,
           {"temporary directory removed": True}, {"temporary directory": temp_path, "removed": cleaned})
    assert cleaned, temp_path


try:
    main()
finally:
    (HERE / "evidence.json").write_text(json.dumps(REPORT, indent=2) + "\n", encoding="utf-8")
print("R21-T029: regression rejects the repo_create condition mutant")
