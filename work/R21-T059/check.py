#!/usr/bin/env python3
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WYAG = os.path.join(ROOT, "wyag")
EVIDENCE = os.path.join(HERE, "evidence.txt")

MUTANT_FROM = "if obj.fmt == b'tag':"
MUTANT_TO = "if False:"

log = []
assertions = 0
executed = 0

def note(line):
    print(line)
    log.append(line)

def finish(code):
    open(EVIDENCE, "w").write("\n".join(log) + "\n")
    sys.exit(code)

def check(cond, msg):
    global assertions
    assertions += 1
    note(("PASS: " if cond else "FAIL: ") + msg)
    if not cond:
        finish(1)

def run(args, cwd, env, show=True):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    if show:
        out = p.stdout.strip().replace("\n", " | ")
        note(f"$ {' '.join(args[-5:])}  -> exit {p.returncode}  stdout={out!r}")
    return p

def git(args, cwd, env):
    return run(["git"] + args, cwd, env)

def tool_version(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.splitlines()[0]

def make_mutant(dest):
    os.makedirs(dest)
    for name in ("wyag", "wyag-tests.sh", "libwyag.py"):
        shutil.copy2(os.path.join(ROOT, name), os.path.join(dest, name))
    path = os.path.join(dest, "libwyag.py")
    src = open(path).read()
    start = src.rindex("def object_find(")
    nxt = src.find("\ndef ", start + 1)
    end = len(src) if nxt == -1 else nxt
    block = src[start:end]
    check(block.count(MUTANT_FROM) == 1,
          f"exactly one {MUTANT_FROM!r} inside object_find (the mutation site)")
    mutated = src[:start] + block.replace(MUTANT_FROM, MUTANT_TO) + src[end:]
    check(mutated != src, f"mutant built: {MUTANT_FROM!r} -> {MUTANT_TO!r} (temporary copy only)")
    open(path, "w").write(mutated)
    return os.path.join(dest, "wyag")

note("tools: " + " | ".join(tool_version(c) for c in
     (["git", "--version"], ["python3", "--version"], ["make", "--version"])))

status_before = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                               capture_output=True, text=True).stdout

with tempfile.TemporaryDirectory() as tmp:
    tmp_path = tmp
    env = dict(os.environ, HOME=tmp, GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    repo = os.path.join(tmp, "repo")
    os.mkdir(repo)
    git(["init", "-q"], repo, env)
    open(os.path.join(repo, "notes.txt"), "w").write("alpha\n")
    open(os.path.join(repo, "a b.txt"), "w").write("beta\n")
    git(["add", "."], repo, env)
    git(["commit", "-qm", "c1"], repo, env)
    git(["tag", "v1"], repo, env)
    git(["tag", "-a", "-m", "annotated", "v2"], repo, env)
    # one staged and one unstaged change: object_find must keep resolving committed objects
    open(os.path.join(repo, "notes.txt"), "a").write("staged\n")
    git(["add", "notes.txt"], repo, env)
    open(os.path.join(repo, "a b.txt"), "a").write("unstaged\n")

    def rev(spec):
        return git(["rev-parse", spec], repo, env).stdout.strip()

    head = rev("HEAD")
    tag_obj = rev("v2")
    commit_of_v2 = rev("v2^{commit}")
    tree_of_v2 = rev("v2^{tree}")
    note(f"expected: HEAD={head} v2(tag object)={tag_obj} v2^commit={commit_of_v2} v2^tree={tree_of_v2}")
    check(commit_of_v2 == head and tag_obj != head,
          "fixture sanity: v2 is an annotated tag object pointing at HEAD")

    CASES = [
        ("lightweight v1 as commit", ["--wyag-type", "commit", "v1"], head),
        ("annotated v2 as tag", ["--wyag-type", "tag", "v2"], tag_obj),
        ("annotated v2 as commit", ["--wyag-type", "commit", "v2"], commit_of_v2),
        ("annotated v2 as tree", ["--wyag-type", "tree", "v2"], tree_of_v2),
    ]

    def run_cases(wyag_path, label):
        global executed
        results = {}
        for name, args, want in CASES:
            p = run([sys.executable, wyag_path, "rev-parse"] + args, repo, env, show=False)
            got = p.stdout.strip()
            ok = p.returncode == 0 and got == want
            executed += 1
            note(f"[{label}] {name}: args={args} want={want} got={got!r} exit={p.returncode} -> {'ok' if ok else 'MISMATCH'}")
            results[name] = ok
        return results

    # REAL CODE: every case matches git
    original = run_cases(WYAG, "original")
    for name, ok in original.items():
        check(ok, f"real object_find: {name} matches git")

    # documented failure: unknown reference is rejected
    p = run([sys.executable, WYAG, "rev-parse", "--wyag-type", "commit", "no-such-ref"], repo, env)
    check(p.returncode != 0, "real object_find: unknown reference is rejected (non-zero exit)")

    # MUTANT: tag-following condition disabled (temporary copy in tmp)
    mutant_wyag = make_mutant(os.path.join(tmp, "mutant"))
    mutant = run_cases(mutant_wyag, "mutant")
    check(not mutant["annotated v2 as commit"], "mutant KILLED by annotated tag -> commit")
    check(not mutant["annotated v2 as tree"], "mutant KILLED by annotated tag -> tree")
    check(mutant["lightweight v1 as commit"] and mutant["annotated v2 as tag"],
          "mutant still passes the cases that never reach the tag branch (regression is focused)")

    # native suite: real runner on the real code
    p = run(["./wyag-tests.sh"], ROOT, env, show=False)
    note(f"$ ./wyag-tests.sh [cwd={ROOT}] -> exit {p.returncode}")
    check(p.returncode == 0, "native suite exits 0 on the real code")
    check(re.search(r"wyag-tests\.sh object-find-peels-tags\s*$", p.stdout, re.M) is not None,
          "native suite ran the 'object-find-peels-tags' step")

    # native suite on the mutant: must die at the new step
    mdir = os.path.dirname(mutant_wyag)
    p = run(["./wyag-tests.sh"], mdir, env, show=False)
    steps = re.findall(r"^\d+ \./wyag-tests\.sh (.+)$", p.stdout, re.M)
    last = steps[-1] if steps else ""
    note(f"$ ./wyag-tests.sh [cwd={mdir}] (mutant) -> exit {p.returncode}; last step started: {last!r}")
    check(p.returncode != 0, "native suite FAILS on the mutant")
    check(last.startswith("object-find-peels-tags"),
          "the mutant survived every earlier step and is stopped by the new step")

check(executed >= 8, f"regression cases executed on both versions ({executed} runs; zero-case run rejected)")
check(not os.path.exists(tmp_path), "temporary directory was cleaned up")
status_after = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                              capture_output=True, text=True).stdout
check(status_after == status_before, "checks left the repository tree unchanged (mutant never touched it)")
check(assertions >= 2, "at least 2 assertions executed")
note(f"OK: {assertions} assertions passed")
finish(0)
