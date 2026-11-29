#!/usr/bin/env python3
import hashlib, os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WYAG = os.path.join(ROOT, "wyag")
EVIDENCE = os.path.join(HERE, "evidence.txt")

log = []
assertions = 0

def note(line):
    print(line)
    log.append(line)

def run(args, cwd, env):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    note(f"$ {' '.join(args)}  [cwd={cwd}] -> exit {p.returncode}")
    return p

def check(cond, msg):
    global assertions
    assertions += 1
    note(("PASS: " if cond else "FAIL: ") + msg)
    if not cond:
        open(EVIDENCE, "w").write("\n".join(log) + "\n")
        sys.exit(1)

def blob_sha(path):
    data = open(path, "rb").read()
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()

def tool_version(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.splitlines()[0]

note("tools: " + " | ".join(tool_version(c) for c in
     (["git", "--version"], ["python3", "--version"], ["make", "--version"])))

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, HOME=tmp, GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    work = os.path.join(tmp, "work")
    os.mkdir(work)
    open(os.path.join(work, "notes.txt"), "w").write("alpha\n")
    open(os.path.join(work, "a b.txt"), "w").write("beta\n")
    before = sorted(os.listdir(work))
    note(f"before (no repo): {before}")

    # CASE 1 (documented failure): -w outside a repository
    p = run([sys.executable, WYAG, "hash-object", "-w", "notes.txt"], work, env)
    check(p.returncode == 1, "hash-object -w outside a repo exits 1")
    check("must be run inside a repository" in p.stderr,
          "stderr carries the new diagnostic")
    note("stderr last line: " + p.stderr.strip().splitlines()[-1])
    check(sorted(os.listdir(work)) == before,
          "failed invocation changed nothing (no .git created)")

    # CASE 2 (edge): without -w the same file hashes fine outside a repo
    p = run([sys.executable, WYAG, "hash-object", "notes.txt"], work, env)
    check(p.returncode == 0 and p.stdout.strip() == blob_sha(os.path.join(work, "notes.txt")),
          "hash-object without -w works outside a repo and matches the blob hash")
    check(sorted(os.listdir(work)) == before, "no -w: still nothing written")

    # CASE 3 (edge): missing file fails
    p = run([sys.executable, WYAG, "hash-object", "nope.txt"], work, env)
    check(p.returncode != 0, "nonexistent file is rejected")

    # CASE 4 (corrected invocation): inside a repository, with staged and unstaged edits
    run(["git", "init", "-q"], work, env)
    run(["git", "add", "."], work, env)
    run(["git", "commit", "-qm", "c1"], work, env)
    open(os.path.join(work, "notes.txt"), "a").write("staged\n")
    run(["git", "add", "notes.txt"], work, env)
    open(os.path.join(work, "a b.txt"), "a").write("unstaged\n")

    for name in ("notes.txt", "a b.txt"):
        path = os.path.join(work, name)
        want = blob_sha(path)
        p = run([sys.executable, WYAG, "hash-object", "-w", name], work, env)
        check(p.returncode == 0, f"corrected invocation exits 0 for {name!r}")
        check(p.stdout.strip() == want, f"sha for {name!r} equals the blob hash of the file on disk")
        obj = os.path.join(work, ".git", "objects", want[:2], want[2:])
        check(os.path.exists(obj), f"object for {name!r} was written to the database")
        cat = run(["git", "cat-file", "-p", want], work, env)
        check(cat.stdout == open(path).read(), f"git cat-file reads back the content of {name!r}")

check(assertions >= 2, "at least 2 assertions executed (zero-case run rejected)")
note(f"OK: {assertions} assertions passed")
open(EVIDENCE, "w").write("\n".join(log) + "\n")
