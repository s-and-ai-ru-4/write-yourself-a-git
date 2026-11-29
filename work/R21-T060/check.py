#!/usr/bin/env python3
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
WYAG = os.path.join(ROOT, "wyag")
EVIDENCE = os.path.join(HERE, "evidence.txt")
REAL_GIT = shutil.which("git")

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

def run(args, cwd, env):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, text=True)
    out = p.stdout.strip().replace("\n", " | ")
    note(f"$ {' '.join(args)}  [cwd={cwd}] -> exit {p.returncode}  stdout={out!r}")
    return p

def files_under(root):
    return sorted(os.path.relpath(os.path.join(d, f), root)
                  for d, _, fs in os.walk(root) for f in fs)

def user_config_state():
    state = {}
    for path in (os.path.expanduser("~/.gitconfig"), os.path.expanduser("~/.config/git/config")):
        st = os.stat(path) if os.path.exists(path) else None
        state[path] = (st.st_size, st.st_mtime_ns) if st else None
    return state

def tool_version(cmd):
    return subprocess.run(cmd, capture_output=True, text=True).stdout.splitlines()[0]

check(REAL_GIT is not None, f"real git found at {REAL_GIT}")
note("tools: " + " | ".join(tool_version(c) for c in
     (["git", "--version"], ["python3", "--version"], ["make", "--version"])))

status_before = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                               capture_output=True, text=True).stdout
config_before = user_config_state()
note(f"user git config before: {config_before}")

with tempfile.TemporaryDirectory() as tmp:
    tmp_path = tmp
    stubdir = os.path.join(tmp, "stub-bin")
    os.mkdir(stubdir)
    calls = os.path.join(tmp, "stub-calls")
    stub = os.path.join(stubdir, "git")
    with open(stub, "w") as fh:
        fh.write('#!/bin/sh\necho "$@" >> "%s"\nexit 127\n' % calls)
    os.chmod(stub, 0o755)

    base = dict(os.environ, HOME=tmp, GIT_CONFIG_GLOBAL="/dev/null",
                GIT_CONFIG_NOSYSTEM="1", PYTHONDONTWRITEBYTECODE="1",
                GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t",
                GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    env = dict(base, PATH=stubdir + os.pathsep + os.environ["PATH"])  # stub git first

    def rgit(args, cwd):
        return run([REAL_GIT] + args, cwd, env)

    def wyag(args, cwd):
        global executed
        executed += 1
        return run([sys.executable, WYAG] + args, cwd, env)

    # the stub is a working trap: it fails and records the call
    p = run(["git", "--version"], tmp, env)
    check(p.returncode == 127 and os.path.exists(calls), "stub git on PATH fails with 127 and records the call")
    os.remove(calls)

    repo = os.path.join(tmp, "repo")
    os.mkdir(repo)
    rgit(["init", "-q", "-b", "main"], repo)

    # EDGE: unborn HEAD -> ref file missing -> ref_resolve returns None
    gitdir = os.path.join(repo, ".git")
    before_unborn = files_under(gitdir)
    p = wyag(["rev-parse", "HEAD"], repo)
    check(not re.fullmatch(r"[0-9a-f]{40}", p.stdout.strip()),
          f"unborn HEAD does not resolve to a hash (stdout={p.stdout.strip()!r}, exit={p.returncode})")
    check(files_under(gitdir) == before_unborn, "resolving an unborn HEAD created nothing under .git")

    # fixture with commit, staged and unstaged edits, a symbolic ref and a tag
    open(os.path.join(repo, "notes.txt"), "w").write("alpha\n")
    open(os.path.join(repo, "a b.txt"), "w").write("beta\n")
    rgit(["add", "."], repo)
    rgit(["commit", "-qm", "c1"], repo)
    rgit(["symbolic-ref", "refs/heads/alias", "refs/heads/main"], repo)
    rgit(["tag", "v1"], repo)
    open(os.path.join(repo, "notes.txt"), "a").write("staged\n")
    rgit(["add", "notes.txt"], repo)
    open(os.path.join(repo, "a b.txt"), "a").write("unstaged\n")

    # SUCCESS: resolve like git, with no external git available
    for spec in ("HEAD", "main", "alias", "v1"):
        want = rgit(["rev-parse", spec], repo).stdout.strip()
        p = wyag(["rev-parse", spec], repo)
        check(p.returncode == 0 and p.stdout.strip() == want,
              f"ref {spec!r} resolves like git ({want})")

    want = sorted(rgit(["show-ref"], repo).stdout.strip().splitlines())
    p = wyag(["show-ref"], repo)
    got = sorted(p.stdout.strip().splitlines())
    note(f"show-ref want={want} got={got}")
    check(p.returncode == 0 and got == want, "show-ref lists every ref like git")

    check(not os.path.exists(calls), "stub git was never called: ref resolution needs no external git")

    # native suite on a normal PATH, isolated HOME and config
    env_native = dict(base)
    p = run(["./wyag-tests.sh"], ROOT, env_native)
    check(p.returncode == 0, "native suite ./wyag-tests.sh exits 0")
    check(re.search(r"wyag-tests\.sh ref-resolve-isolated\s*$", p.stdout, re.M) is not None,
          "native suite ran the 'ref-resolve-isolated' step")

check(not os.path.exists(tmp_path), "temporary directory was cleaned up")
check(user_config_state() == config_before, "user/global git config is unchanged")
status_after = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT,
                              capture_output=True, text=True).stdout
check(status_after == status_before, "checks left the repository tree unchanged")
check(executed >= 6, f"{executed} wyag invocations executed (zero-case run rejected)")
check(assertions >= 2, "at least 2 assertions executed")
note(f"OK: {assertions} assertions passed")
finish(0)
