#!/usr/bin/env python3
"""R21-T044 check: cmd_add. Runs libwyag add in temp repos and compares the index with Git CLI."""
import os, shlex, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
results = []
log = []

def env_for(home):
    return {"PATH": os.environ["PATH"], "HOME": home,
            "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.com",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.com"}

def run(argv, cwd, home):
    p = subprocess.run(argv, cwd=cwd, env=env_for(home), capture_output=True, text=True)
    log.append(f"$ {argv!r}  (cwd={cwd})\nexit={p.returncode}\n{p.stdout}{p.stderr}")
    return p

def wy(args, cwd, home):
    launcher = (f"import sys; sys.path.insert(0, {REPO!r}); "
                "import libwyag; libwyag.main(sys.argv[1:])")
    return run([sys.executable, "-c", launcher] + args, cwd, home)

def index_lines(cwd, home):
    p = run(["git", "ls-files", "--stage"], cwd, home)
    return p.returncode, sorted(p.stdout.splitlines())

def names(lines):
    return sorted(l.split("\t", 1)[1] for l in lines if "\t" in l)

def check(name, passed, detail=""):
    results.append((name, bool(passed), detail))

def write(path, text):
    with open(path, "w") as f:
        f.write(text)

FILES = {"notes.txt": "alpha\n", "my file.txt": "beta\n",
         "a*b.txt": "star\n", "axb.txt": "unrelated\n", "other.txt": "other\n"}
TO_ADD = ["my file.txt", "a*b.txt"]

with tempfile.TemporaryDirectory() as tmp:
    home = os.path.join(tmp, "home")
    wd = os.path.join(tmp, "wy")
    ref = os.path.join(tmp, "ref")
    outside = os.path.join(tmp, "outside")
    for d in (home, ref, outside):
        os.makedirs(d)
    write(os.path.join(home, ".gitconfig"),
          "[user]\n\tname = Test\n\temail = test@example.com\n")

    init = wy(["init", wd], tmp, home)
    check("setup: libwyag init exits 0", init.returncode == 0,
          f"rc={init.returncode} err={init.stderr.strip()[-120:]}")
    run(["git", "init", "-q", ref], tmp, home)
    for d in (wd, ref):
        for n, t in FILES.items():
            write(os.path.join(d, n), t)
    write(os.path.join(outside, "stray.txt"), "outside\n")

    # Success: a path with a space and a path with a wildcard, passed as separate argv items.
    add = wy(["add"] + TO_ADD, wd, home)
    check("success: add with space and wildcard names exits 0", add.returncode == 0,
          f"argv={TO_ADD} rc={add.returncode} err={add.stderr.strip()[-200:]}")
    rc_w, wy_idx = index_lines(wd, home)
    check("boundaries: index holds exactly the two named paths",
          rc_w == 0 and names(wy_idx) == sorted(TO_ADD),
          f"expected={sorted(TO_ADD)} actual={names(wy_idx)}")

    # Git CLI with literal pathspecs, so * is not a glob for Git either.
    gadd = run(["git", "--literal-pathspecs", "add", "--"] + TO_ADD, ref, home)
    check("state: git add exits 0", gadd.returncode == 0, f"rc={gadd.returncode}")
    rc_g, git_idx = index_lines(ref, home)
    check("state: index entries (mode, sha, stage, name) match Git CLI exactly",
          rc_w == 0 and rc_g == 0 and wy_idx == git_idx,
          f"git={git_idx} wyag={wy_idx}")

    # Unrelated files that a shell glob a*b.txt would match must not be staged.
    check("unrelated: axb.txt, other.txt, notes.txt are not staged",
          not any(n in names(wy_idx) for n in ("axb.txt", "other.txt", "notes.txt")),
          f"staged={names(wy_idx)}")

    # Edge: a missing path must fail and leave the index unchanged.
    miss = wy(["add", "does not exist.txt"], wd, home)
    check("edge: add of a missing path exits non-zero", miss.returncode != 0,
          f"rc={miss.returncode} err={miss.stderr.strip()[-120:]}")
    rc_m, after_miss = index_lines(wd, home)
    check("edge: failed add leaves the index unchanged",
          rc_m == 0 and after_miss == wy_idx, f"rc={rc_m}")

    # Edge: a file outside the worktree must be rejected.
    out = wy(["add", os.path.join(outside, "stray.txt")], wd, home)
    check("edge: add of a file outside the worktree exits non-zero", out.returncode != 0,
          f"rc={out.returncode} err={out.stderr.strip()[-120:]}")

# Shell case: sh performs argument parsing. a\*b.txt is escaped, so the glob cannot match axb.txt.
with tempfile.TemporaryDirectory() as tmp2:
    home2 = os.path.join(tmp2, "home")
    wd2 = os.path.join(tmp2, "wy")
    os.makedirs(home2)
    os.makedirs(wd2)
    write(os.path.join(home2, ".gitconfig"),
          "[user]\n\tname = Test\n\temail = test@example.com\n")
    wy(["init", wd2], tmp2, home2)
    for n, t in FILES.items():
        write(os.path.join(wd2, n), t)
    launcher_sh = (f"import sys; sys.path.insert(0, {REPO!r}); "
                   "import libwyag; libwyag.main(sys.argv[1:])")
    cmd = (f"{shlex.quote(sys.executable)} -c {shlex.quote(launcher_sh)} "
           'add "my file.txt" a\\*b.txt')
    sh = run(["sh", "-c", cmd], wd2, home2)
    check("shell: sh-parsed add with escaped glob exits 0", sh.returncode == 0,
          f"rc={sh.returncode} err={sh.stderr.strip()[-200:]}")
    _, sh_idx = index_lines(wd2, home2)
    check("shell: only the named files are staged (axb.txt absent)",
          names(sh_idx) == sorted(["my file.txt", "a*b.txt"]),
          f"staged={names(sh_idx)}")

if not results:
    print("zero-case run rejected")
    sys.exit(1)

lines = [f"{'PASS' if ok else 'FAIL'}  {name}  {detail}" for name, ok, detail in results]
write(os.path.join(HERE, "check-results.txt"), "\n".join(lines) + "\n")
write(os.path.join(HERE, "commands-log.txt"), "\n".join(log))
print("\n".join(lines))
sys.exit(1 if any(not ok for _, ok, _ in results) else 0)
