# R21-T032 check inputs

- `notes.txt`: `alpha\n`
- `space name.txt`: `space\n`
- Stage both files, then change `notes.txt` to `alpha edited\n` without staging that edit.
- `object_hash` cases: minimum call `(fd, b"blob")`; optional repository call `(fd, b"blob", repo)`; invalid format `b"unknown"`.
- CLI cases: default blob type, explicit `-t blob`, write with `-w`, and reject unsupported `-t invalid`.
