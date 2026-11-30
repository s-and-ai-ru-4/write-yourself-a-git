# R21-T028 check inputs

- Repository fixture: `notes.txt` with `alpha\n` and `space name.txt` with `space\n`.
- Stage both files, then modify `notes.txt` to `alpha edited\n` without staging that edit.
- Commit staged contents in matching Wyag and Git repositories with fixed author and committer metadata.
- Resolve `HEAD`, `HEAD` with `--wyag-type commit`, and `HEAD` with `--wyag-type tree`; reject `--wyag-type invalid`.
