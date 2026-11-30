# R21-T030 check inputs

- Fixture: `notes.txt` with `alpha\n` and `space name.txt` with `space\n`.
- Stage both files, then change `notes.txt` to `alpha edited\n` without staging the edit; compare Wyag and Git index/ref state.
- Default-path case: run `wyag init` in an empty temporary directory.
- Missing-target case: run `wyag init new-repo` where `new-repo` does not exist.
- Failure case: pass an existing regular file as the repository path and verify its contents remain unchanged.
