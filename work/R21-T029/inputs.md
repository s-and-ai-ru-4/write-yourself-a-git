# R21-T029 check inputs

- Baseline fixture: `notes.txt` with `alpha\n` and `space name.txt` with `space\n`.
- Stage both files, then edit `notes.txt` to `alpha edited\n` without staging the edit; compare Wyag index/ref state with Git.
- Regression input: existing `regression-repo/.git/sentinel` containing `keep me\n` and `regression-repo/notes.txt` containing `unrelated\n`.
- Temporary mutant changes only the repo_create guard from `and os.listdir(...)` to `and not os.listdir(...)`.
