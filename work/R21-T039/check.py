#!/usr/bin/env python3
"""R21-T039 check: run-checks.sh. Tests the runner against stub make and check files in a temp tree."""
import os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
RUNNER = os.path.join(HERE, "run-checks.sh")
results = []
log = []

def check(name, passed, detail=""):
    results.append((name, bool(passed), detail))

def build_tree(root, make_test_cmd, stub_rc):
    # Mirror the repo layout the runner expects: ROOT is two levels above work/R21-T039.
    os.makedirs(os.path.join(root, "work", "R21-T039"))
    shutil.copy(RUNNER, os.path.join(root, "work", "R21-T039", "run-checks.sh"))
    with open(os.path.join(root, "Makefile"), "w") as f:
        f.write(f"program:\n\ttrue\n\ntest:\n\t{make_test_cmd}\n")
    with open(os.path.join(root, "work", "R21-T039", "check.py"), "w") as f:
        f.write("import sys\nprint('stub check ran')\nsys.exit(%d)\n" % stub_rc)

def run_runner(root):
    p = subprocess.run(["bash", os.path.join(root, "work", "R21-T039", "run-checks.sh")],
                       cwd=root, capture_output=True, text=True)
    log.append(f"$ bash run-checks.sh  (root={root})\nexit={p.returncode}\n{p.stdout}{p.stderr}")
    return p

def temp_dir_from(output):
    m = re.search(r"run-checks: temp dir (\S+)", output)
    return m.group(1) if m else None

with tempfile.TemporaryDirectory() as outer:
    # Case 1: everything passes. Expect exit 0, the success line, and the temp dir removed.
    root1 = os.path.join(outer, "pass")
    os.makedirs(root1)
    build_tree(root1, "true", 0)
    p1 = run_runner(root1)
    t1 = temp_dir_from(p1.stdout)
    check("success: runner exits 0 when all steps pass", p1.returncode == 0,
          f"rc={p1.returncode} err={p1.stderr.strip()[-120:]}")
    check("success: runner reports all steps passed", "run-checks: all steps passed" in p1.stdout,
          "success line present" if "all steps passed" in p1.stdout else "missing")
    check("cleanup: temp dir is removed after success",
          t1 is not None and not os.path.exists(t1), f"temp={t1}")

    # Case 2: check fails with status 3. Expect exit 3, no success line, temp dir removed.
    root2 = os.path.join(outer, "fail")
    os.makedirs(root2)
    build_tree(root2, "true", 3)
    p2 = run_runner(root2)
    t2 = temp_dir_from(p2.stdout)
    check("failure: runner propagates the check's exit status (3)", p2.returncode == 3,
          f"rc={p2.returncode}")
    check("failure: runner does not report success", "all steps passed" not in p2.stdout,
          "no success line")
    check("cleanup: temp dir is removed after failure",
          t2 is not None and not os.path.exists(t2), f"temp={t2}")

    # Case 3: a build step fails. Expect non-zero exit and the Python check never runs.
    root3 = os.path.join(outer, "make-fail")
    os.makedirs(root3)
    build_tree(root3, "false", 0)
    p3 = run_runner(root3)
    check("edge: failing make test stops the runner with non-zero exit", p3.returncode != 0,
          f"rc={p3.returncode}")
    check("edge: check is not run after a failing build step", "stub check ran" not in p3.stdout,
          "stub output absent" if "stub check ran" not in p3.stdout else "check ran")

if not results:
    print("zero-case run rejected")
    sys.exit(1)

lines = [f"{'PASS' if ok else 'FAIL'}  {name}  {detail}" for name, ok, detail in results]
with open(os.path.join(HERE, "check-results.txt"), "w") as f:
    f.write("\n".join(lines) + "\n")
with open(os.path.join(HERE, "commands-log.txt"), "w") as f:
    f.write("\n".join(log))
print("\n".join(lines))
sys.exit(1 if any(not ok for _, ok, _ in results) else 0)
