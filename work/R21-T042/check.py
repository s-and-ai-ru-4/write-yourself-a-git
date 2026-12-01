#!/usr/bin/env python3
"""R21-T042 check: cmd_status_branch. Deterministic local config, temp dirs, stubbed external commands, and edge cases."""
import os, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
WYAG = os.path.join(REPO, "wyag")
OUT = HERE
os.makedirs(OUT, exist_ok=True)

results = []
log = []

def env_for(home, path_prefix=None):
    path = os.environ["PATH"]
    if path_prefix:
        path = f"{path_prefix}:{path}"
    return {
        "PATH": path,
        "HOME": home,
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "Test",
        "GIT_AUTHOR_EMAIL": "test@example.com",
        "GIT_COMMITTER_NAME": "Test",
        "GIT_COMMITTER_EMAIL": "test@example.com",
        "GIT_AUTHOR_DATE": "2010-01-01 01:02:03 +0000",
        "GIT_COMMITTER_DATE": "2010-01-01 01:02:03 +0000",
    }

def run(argv, cwd, home, path_prefix=None):
    p = subprocess.run(argv, cwd=cwd, env=env_for(home, path_prefix),
                       capture_output=True, text=True)
    log.append(f"$ {' '.join(argv)}  (cwd={cwd})\nexit={p.returncode}\n{p.stdout}{p.stderr}")
    return p

def wy(args, cwd, home, path_prefix=None):
    return run([WYAG] + args, cwd, home, path_prefix=path_prefix)

def write(d, name, text):
    with open(os.path.join(d, name), "w") as f:
        f.write(text)

def check(name, passed, detail=""):
    results.append((name, bool(passed), detail))

with tempfile.TemporaryDirectory() as tmp:
    home = os.path.join(tmp, "home")
    ref = os.path.join(tmp, "ref")
    wy_dir = os.path.join(tmp, "wyag")
    stub_bin = os.path.join(tmp, "stub_bin")
    for d in (home, ref, wy_dir, stub_bin):
        os.makedirs(d)

    write(home, ".gitconfig", "[user]\n\tname = Test\n\temail = test@example.com\n")
    # Stub external `git` command to prove cmd_status_branch has no external git dependency.
    stub_git = os.path.join(stub_bin, "git")
    write(stub_bin, "git", "#!/bin/sh\necho 'STUBBED GIT CALLED' >&2\nexit 99\n")
    os.chmod(stub_git, 0o755)

    # Reference repo built with real Git CLI.
    run(["git", "init", "-q", "-b", "master"], ref, home)
    write(ref, "notes.txt", "alpha\n")
    write(ref, "my file.txt", "beta\n")
    run(["git", "add", "notes.txt"], ref, home)
    run(["git", "commit", "-q", "-m", "init"], ref, home)
    write(ref, "notes.txt", "alpha\nstaged\n")
    run(["git", "add", "notes.txt"], ref, home)
    write(ref, "my file.txt", "beta\nunstaged\n")

    # Matching repo built with wyag + initial commit via Git CLI for HEAD tree comparison.
    init = wy(["init"], wy_dir, home)
    check("success: wyag init exits 0 and creates .git",
          init.returncode == 0 and os.path.isdir(os.path.join(wy_dir, ".git")),
          f"rc={init.returncode}")
    write(wy_dir, "notes.txt", "alpha\n")
    write(wy_dir, "my file.txt", "beta\n")
    wy(["add", "notes.txt"], wy_dir, home)
    wy(["commit", "-m", "init"], wy_dir, home)
    write(wy_dir, "notes.txt", "alpha\nstaged\n")
    wy(["add", "notes.txt"], wy_dir, home)
    write(wy_dir, "my file.txt", "beta\nunstaged\n")

    # Run wyag status with stubbed `git` on PATH.
    st = wy(["status"], wy_dir, home, path_prefix=stub_bin)
    check("success: wyag status exits 0 with stubbed external git",
          st.returncode == 0 and "STUBBED GIT CALLED" not in st.stderr,
          f"rc={st.returncode} err={st.stderr.strip()}")
    check("branch: cmd_status_branch reports active branch",
          "On branch master." in st.stdout,
          f"stdout={st.stdout.splitlines()[:2]}")

    # Compare index and blob state with Git CLI.
    git_idx = run(["git", "ls-files", "--stage"], ref, home).stdout
    wy_idx = run(["git", "ls-files", "--stage"], wy_dir, home).stdout
    check("state: index entries match Git CLI",
          git_idx == wy_idx and git_idx.strip() != "",
          f"git={git_idx.strip()!r} wyag={wy_idx.strip()!r}")

    git_hash = run(["git", "hash-object", "notes.txt"], ref, home).stdout.strip()
    wy_hash = run(["git", "hash-object", "notes.txt"], wy_dir, home).stdout.strip()
    check("state: blob hash of notes.txt matches Git CLI",
          git_hash == wy_hash, f"git={git_hash} wyag={wy_hash}")

    staged = run(["git", "diff", "--cached", "--name-only"], wy_dir, home).stdout.split()
    check("state: only notes.txt is staged (my file.txt remains unstaged)",
          staged == ["notes.txt"], f"staged={staged}")

    # Detached HEAD branch of cmd_status_branch.
    head_sha = open(os.path.join(wy_dir, ".git", "refs", "heads", "master")).read().strip()
    write(os.path.join(wy_dir, ".git"), "HEAD", head_sha + "\n")
    st_det = wy(["status"], wy_dir, home, path_prefix=stub_bin)
    check("detached: cmd_status_branch reports detached HEAD sha",
          st_det.returncode == 0 and f"HEAD detached at {head_sha}" in st_det.stdout,
          f"stdout={st_det.stdout.splitlines()[:2]}")

    # Missing-dependency / edge branch: missing HEAD file or outside repo must fail non-zero.
    os.remove(os.path.join(wy_dir, ".git", "HEAD"))
    st_missing = wy(["status"], wy_dir, home, path_prefix=stub_bin)
    check("missing-dep: status fails non-zero when .git/HEAD is missing",
          st_missing.returncode != 0,
          f"rc={st_missing.returncode} err={st_missing.stderr.strip()[-120:]}")

    with tempfile.TemporaryDirectory() as outside:
        edge = wy(["status"], outside, home, path_prefix=stub_bin)
        check("edge: wyag status outside a repo exits non-zero",
              edge.returncode != 0,
              f"rc={edge.returncode} err={edge.stderr.strip()[-120:]}")

if not results:
    print("zero-case run rejected")
    sys.exit(1)

versions = subprocess.run(
    ["sh", "-c", "python3 --version; git --version; make --version | head -1; emacs --version | head -1"],
    capture_output=True, text=True).stdout
write(OUT, "tool-versions.txt", versions)
write(OUT, "commands-log.txt", "\n".join(log))

lines = [f"{'PASS' if ok else 'FAIL'}  {name}  {detail}" for name, ok, detail in results]
write(OUT, "check-results.txt", "\n".join(lines) + "\n")
print("\n".join(lines))
sys.exit(1 if any(not ok for _, ok, _ in results) else 0)
