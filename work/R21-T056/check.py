#!/usr/bin/env python3
import os, subprocess, sys, tempfile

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

def snapshot(root):
    out = {}
    for d, _, files in os.walk(root):
        for f in files:
            p = os.path.join(d, f)
            out[os.path.relpath(p, root)] = open(p, "rb").read()
    return out

def tool_version(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.splitlines()[0]

note("tools: " + " | ".join(tool_version(c) for c in
     (["git", "--version"], ["python3", "--version"], ["make", "--version"])))

with tempfile.TemporaryDirectory() as tmp:
    env = dict(os.environ, HOME=tmp, GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    repo = os.path.join(tmp, "repo")
    os.mkdir(repo)
    run(["git", "init", "-q"], repo, env)
    open(os.path.join(repo, "notes.txt"), "w").write("alpha\n")
    open(os.path.join(repo, "a b.txt"), "w").write("beta\n")
    os.mkdir(os.path.join(repo, "sub"))
    open(os.path.join(repo, "sub", "inner.txt"), "w").write("gamma\n")
    run(["git", "add", "."], repo, env)
    run(["git", "commit", "-qm", "c1"], repo, env)
    # one staged change, one unstaged change
    open(os.path.join(repo, "notes.txt"), "a").write("staged\n")
    run(["git", "add", "notes.txt"], repo, env)
    open(os.path.join(repo, "a b.txt"), "a").write("unstaged\n")

    # expected = what Git says HEAD contains
    exp = os.path.join(tmp, "exp")
    os.mkdir(exp)
    arc = subprocess.run(["git", "archive", "HEAD"], cwd=repo, env=env,
                         capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", exp], input=arc.stdout, check=True)
    expected = snapshot(exp)
    note(f"expected files: {sorted(expected)}")

    # CASE 1 (success): checkout into an empty directory
    out = os.path.join(tmp, "out")
    os.mkdir(out)
    p = run([sys.executable, WYAG, "checkout", "HEAD", out], repo, env)
    check(p.returncode == 0, "wyag checkout HEAD into empty dir exits 0")
    actual = snapshot(out)
    note(f"actual files:   {sorted(actual)}")
    check(actual == expected, "checked-out tree equals git archive HEAD")
    check(actual["notes.txt"] == b"alpha\n",
          "staged edit is NOT in the checkout (notes.txt == 'alpha\\n')")
    check(actual["a b.txt"] == b"beta\n",
          "unstaged edit is NOT in the checkout; filename with space works")

    # CASE 2 (edge): non-empty target is rejected and left untouched
    before = snapshot(out)
    p = run([sys.executable, WYAG, "checkout", "HEAD", out], repo, env)
    check(p.returncode != 0, "non-empty target dir is rejected (non-zero exit)")
    check(snapshot(out) == before, "rejected checkout leaves target unchanged")

    # CASE 3 (edge): target that is a file, not a directory
    afile = os.path.join(tmp, "afile")
    open(afile, "w").write("x")
    p = run([sys.executable, WYAG, "checkout", "HEAD", afile], repo, env)
    check(p.returncode != 0, "target that is a file is rejected")

check(assertions >= 2, "at least 2 assertions executed (zero-case run rejected)")
note(f"OK: {assertions} assertions passed")
open(EVIDENCE, "w").write("\n".join(log) + "\n")
