#!/usr/bin/env python3
import os, re, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WYAG = os.path.join(ROOT, "wyag")
EVIDENCE = os.path.join(HERE, "evidence.txt")

log = []
assertions = 0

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
        note(f"$ {' '.join(args[-4:])}  -> exit {p.returncode}  stdout={out!r}")
    return p

def wyag(args, cwd, env):
    return run([sys.executable, WYAG] + args, cwd, env)

def git(args, cwd, env):
    return run(["git"] + args, cwd, env)

def tool_version(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.splitlines()[0]

note("tools: " + " | ".join(tool_version(c) for c in
     (["git", "--version"], ["python3", "--version"], ["make", "--version"])))

status_before = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                               capture_output=True, text=True).stdout

with tempfile.TemporaryDirectory() as tmp:
    tmp_path = tmp
    env = dict(os.environ, HOME=tmp, GIT_CONFIG_GLOBAL="/dev/null",
               GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    repo = os.path.join(tmp, "repo")
    os.mkdir(repo)
    git(["init", "-q"], repo, env)
    open(os.path.join(repo, "notes.txt"), "w").write("alpha\n")
    open(os.path.join(repo, "a b.txt"), "w").write("beta\n")
    git(["add", "."], repo, env)
    git(["commit", "-qm", "c1"], repo, env)
    open(os.path.join(repo, "notes.txt"), "a").write("staged\n")
    git(["add", "notes.txt"], repo, env)
    open(os.path.join(repo, "a b.txt"), "a").write("unstaged\n")
    head = git(["rev-parse", "HEAD"], repo, env).stdout.strip()
    note(f"HEAD = {head}")

    # list with no tags
    p = wyag(["tag"], repo, env)
    check(p.returncode == 0 and p.stdout.strip() == "", "tag with no tags lists nothing, exit 0")

    # lightweight tag
    p = wyag(["tag", "v1"], repo, env)
    check(p.returncode == 0, "tag v1 exits 0")
    check(git(["rev-parse", "v1"], repo, env).stdout.strip() == head,
          "lightweight tag v1 points at HEAD (git agrees)")

    # annotated tag
    p = wyag(["tag", "-a", "v2"], repo, env)
    check(p.returncode == 0, "tag -a v2 exits 0")
    check(git(["cat-file", "-t", "v2"], repo, env).stdout.strip() == "tag",
          "tag -a v2 created a tag object (git cat-file -t == tag)")
    check(git(["rev-parse", "v2^{commit}"], repo, env).stdout.strip() == head,
          "annotated tag v2 resolves to HEAD commit (git agrees)")

    # explicit object
    p = wyag(["tag", "v3", head], repo, env)
    check(p.returncode == 0 and git(["rev-parse", "v3"], repo, env).stdout.strip() == head,
          "tag v3 <sha> points at the given object")

    # listing
    p = wyag(["tag"], repo, env)
    names = sorted(p.stdout.split())
    note(f"listed tags: {names}")
    check(p.returncode == 0 and names == ["v1", "v2", "v3"], "tag lists v1, v2 and v3")

    # documented failure 1: unknown object, no tag created
    p = wyag(["tag", "v4", "deadbeef"], repo, env)
    check(p.returncode != 0, "tag v4 on an unknown object fails")
    check("v4" not in git(["tag", "-l"], repo, env).stdout.split(),
          "failed tag left no v4 ref behind")

    # documented failure 2: outside a repository
    norepo = os.path.join(tmp, "norepo")
    os.mkdir(norepo)
    before = sorted(os.listdir(norepo))
    p = wyag(["tag", "v9"], norepo, env)
    check(p.returncode != 0, "tag outside a repository fails")
    check(sorted(os.listdir(norepo)) == before, "failed tag outside a repo created nothing")

    # native suite: the real runner, must pass and must contain the tag step
    p = run(["./wyag-tests.sh"], ROOT, env, show=False)
    note(f"$ ./wyag-tests.sh [cwd={ROOT}] -> exit {p.returncode}")
    note("native last line: " + (p.stdout.strip().splitlines() or [""])[-1])
    check(p.returncode == 0, "native suite ./wyag-tests.sh exits 0")
    check(re.search(r"wyag-tests\.sh tag\s*$", p.stdout, re.M) is not None,
          "native suite ran the 'tag' step")

check(not os.path.exists(tmp_path), "temporary directory was cleaned up")
status_after = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                              capture_output=True, text=True).stdout
check(status_after == status_before, "checks left the repository tree unchanged")
check(assertions >= 2, "at least 2 assertions executed (zero-case run rejected)")
note(f"OK: {assertions} assertions passed")
finish(0)
