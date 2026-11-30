# R21-T033 check inputs

- Existing worktree inputs: `notes.txt` with `alpha\n` and `space name.txt` with `space\n`.
- Run `repo_create`, stage both files, then modify `notes.txt` to `alpha edited\n` without staging that edit.
- Rejection case: an existing `.git/sentinel` containing `keep me\n`; capture file paths and contents before and after.
