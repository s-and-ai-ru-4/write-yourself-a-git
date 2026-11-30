#!/usr/bin/env python3
"""R21-T040 check: cmd_rm. One-condition mutant (outside-worktree guard removed) must be rejected by the test."""
import importlib.util, os, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
LIBWYAG = os.path.join(REPO, "libwyag.py")
MARKER = 'raise Exception(f"Cannot remove paths outside of worktree: {paths}")'
results = []
log = []

def check(name, passed, detail=""):
    results.append((name, bool(passed), detail))

def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def make_mutant(src, dst):
    text = open(src).read()
    n = text.count(MARKER)
    assert n == 1, f"outside-worktree guard found {n} times, expected 1"
    with open(dst, "w") as f:
        f.write(text.replace(MARKER, "pass  # MUTANT: outside-worktree guard removed"))

def attempt(mod, repo_path, paths, **kw):
    try:
        repo = mod.GitRepository(repo_path)
        mod.rm(repo, paths, **kw)
        return None
    except Exception as e:
        return str(e)

with tempfile.TemporaryDirectory() as tmp:
    wd = os.path.join(tmp, "wy")
    outside = os.path.join(tmp, "outside")
    mutant_dir = os.path.join(tmp, "mutant")
    os.makedirs(outside)
    os.makedirs(mutant_dir)

    orig = load("orig_wyag", LIBWYAG)
    mutant_file = os.path.join(mutant_dir, "libwyag_mutant.py")
    make_mutant(LIBWYAG, mutant_file)
    mut = load("mutant_wyag", mutant_file)
    log.append(f"mutant: outside-worktree guard replaced with pass, written to temp dir only")

    orig.repo_create(wd)
    inside = os.path.join(wd, "inside.txt")
    stray = os.path.join(outside, "stray.txt")
    with open(inside, "w") as f:
        f.write("inside\n")
    with open(stray, "w") as f:
        f.write("outside\n")

    # Control: a path inside the worktree is accepted by both versions.
    kw = dict(delete=False, skip_missing=True)
    c_orig = attempt(orig, wd, [inside], **kw)
    c_mut = attempt(mut, wd, [inside], **kw)
    log.append(f"control orig={c_orig!r}\ncontrol mutant={c_mut!r}")
    check("control: in-worktree path is accepted by original", c_orig is None, f"err={c_orig}")
    check("control: in-worktree path is accepted by mutant", c_mut is None, f"err={c_mut}")

    # Valid input that the original must reject: a real file outside the worktree.
    o_err = attempt(orig, wd, [stray], **kw)
    m_err = attempt(mut, wd, [stray], **kw)
    log.append(f"outside orig={o_err!r}\noutside mutant={m_err!r}")
    check("rejects: original refuses a path outside the worktree",
          o_err is not None and "outside of worktree" in o_err, f"err={o_err}")
    check("kill: mutant accepts the same path that the original rejects",
          m_err is None, f"mutant err={m_err}")
    check("state: outside file is untouched by both calls",
          os.path.exists(stray), "delete=False, file still present")

if not results:
    print("zero-case run rejected")
    sys.exit(1)

lines = [f"{'PASS' if ok else 'FAIL'}  {name}  {detail}" for name, ok, detail in results]
with open(os.path.join(HERE, "check-results.txt"), "w") as f:
    f.write("\n".join(lines) + "\n")
with open(os.path.join(HERE, "commands-log.txt"), "w") as f:
    f.write("\n".join(log) + "\n")
print("\n".join(lines))
sys.exit(1 if any(not ok for _, ok, _ in results) else 0)
