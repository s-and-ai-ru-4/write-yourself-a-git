#!/usr/bin/env bash
set -e
export GIT_CONFIG_GLOBAL=/dev/null
export GIT_CONFIG_NOSYSTEM=1
unset GIT_CONFIG_COUNT GIT_CONFIG_PARAMETERS
while IFS= read -r config_key; do unset "$config_key"; done < <(compgen -A variable GIT_CONFIG_KEY_)
while IFS= read -r config_value; do unset "$config_value"; done < <(compgen -A variable GIT_CONFIG_VALUE_)

function step() {
    pos=$(caller)
    echo $pos $@
}

wyag=$(realpath ./wyag)

testdir=$(mktemp -d "${TMPDIR:-/tmp}/wyag-tests.XXXXXX")
trap 'rm -rf -- "$testdir"' EXIT
cd "$testdir"
step "working on $(pwd)"

step Create repos
"$wyag" init left
git init right > /dev/null

step status
cd left
git status > /dev/null
cd ../right
git status > /dev/null
cd ..

step hash-object
echo "Don't read me" > README
"$wyag" hash-object README > hash1
git hash-object README > hash2
cmp --quiet hash1 hash2

step hash-object -w
cd left
"$wyag" hash-object -w ../README > /dev/null
cd ../right
git hash-object -w ../README > /dev/null
cd ..
ls left/.git/objects/b1/7df541639ec7814a9ad274e177d9f8da1eb951 > /dev/null
ls right/.git/objects/b1/7df541639ec7814a9ad274e177d9f8da1eb951 > /dev/null

step cat-file
cd left
"$wyag" cat-file blob b17d > ../file1
cd ../right
git cat-file blob b17d > ../file2
cd ..
cmp file1 file2

step cat-file with long hash
cd left
"$wyag" cat-file blob b17df541639ec7814a9ad274e177d9f8da1eb951 > ../file1
cd ../right
git cat-file blob b17df541639ec7814a9ad274e177d9f8da1eb951 > ../file2
cd ..
cmp file1 file2

step "Create commit (git only, nothing is tested)" #@FIXME Add wyag commit
cd left
echo "Aleph" > hebraic-letter.txt
git add hebraic-letter.txt
GIT_AUTHOR_DATE="2010-01-01 01:02:03 +0100" \
               GIT_AUTHOR_NAME="wyag-tests.sh" \
               GIT_AUTHOR_EMAIL="wyag@example.com" \
               GIT_COMMITTER_DATE="2010-01-01 01:02:03 +0100" \
               GIT_COMMITTER_NAME="wyag-tests.sh" \
               GIT_COMMITTER_EMAIL="wyag@example.com" \
               git commit --no-gpg-sign -m "Initial commit" > /dev/null
cd ../right
echo "Aleph" > hebraic-letter.txt
git add hebraic-letter.txt
GIT_AUTHOR_DATE="2010-01-01 01:02:03 +0100" \
               GIT_AUTHOR_NAME="wyag-tests.sh" \
               GIT_AUTHOR_EMAIL="wyag@example.com" \
               GIT_COMMITTER_DATE="2010-01-01 01:02:03 +0100" \
               GIT_COMMITTER_NAME="wyag-tests.sh" \
               GIT_COMMITTER_EMAIL="wyag@example.com" \
               git commit --no-gpg-sign -m "Initial commit" > /dev/null

cd ..

step cat-file on commit object without indirection
cd left
"$wyag" cat-file commit HEAD > ../file1
cd ../right
git cat-file commit HEAD > ../file2
cd ..
cmp file1 file2

step cat-file on tree object redirected from commit
cd left
"$wyag" cat-file tree HEAD > ../file1
cd ../right
git cat-file tree HEAD > ../file2
cd ..
cmp file1 file2

step "Add some directories and commits (git only, nothing is tested)" #@FIXME Add wyag commit
cd left
mkdir a
echo "Alpha" > a/greek_letters
mkdir b
echo "Hamza" > a/arabic_letters
git add a/*
GIT_AUTHOR_DATE="2010-01-01 01:02:03 +0100" \
               GIT_AUTHOR_NAME="wyag-tests.sh" \
               GIT_AUTHOR_EMAIL="wyag@example.com" \
               GIT_COMMITTER_DATE="2010-01-01 01:02:03 +0100" \
               GIT_COMMITTER_NAME="wyag-tests.sh" \
               GIT_COMMITTER_EMAIL="wyag@example.com" \
               git commit --no-gpg-sign -m "Commit 2" > /dev/null
cd ../right
mkdir a
echo "Alpha" > a/greek_letters
mkdir b
echo "Hamza" > a/arabic_letters
git add a/*
GIT_AUTHOR_DATE="2010-01-01 01:02:03 +0100" \
               GIT_AUTHOR_NAME="wyag-tests.sh" \
               GIT_AUTHOR_EMAIL="wyag@example.com" \
               GIT_COMMITTER_DATE="2010-01-01 01:02:03 +0100" \
               GIT_COMMITTER_NAME="wyag-tests.sh" \
               GIT_COMMITTER_EMAIL="wyag@example.com" \
               git commit --no-gpg-sign -m "Commit 2" > /dev/null
cd ..

step ls-tree
cd left
"$wyag" ls-tree HEAD > ../file1
cd ../right
git ls-tree HEAD > ../file2
cd ..
cmp file1 file2

step checkout
# Git and Wyag syntax are different here
cd left
"$wyag" checkout HEAD ../temp1
mkdir ../temp2
cd  ../temp2
git --git-dir=../right/.git checkout .
cd ..
diff -r temp1 temp2
rm -rf temp1 temp2

step rev-parse
cd left
"$wyag" rev-parse HEAD  > ../file1
"$wyag" rev-parse 75ee4 >> ../file1
"$wyag" rev-parse 8a617  >> ../file1
#@FIXME Tags missing, branches missing, remotes missing
cd ../right
git rev-parse HEAD   > ../file2
git rev-parse 75ee4 >> ../file2
git rev-parse 8a617  >> ../file2
cd ..
cmp file1 file2

step "ls-files "
cd left
"$wyag" ls-files > ../file1
cd ../right
git ls-files > ../file2
cd ..
cmp file1 file2

step "gitconfig user identity"
identity_test="$testdir/gitconfig-user-get"
identity_home="$identity_test/home"
identity_xdg="$identity_test/xdg"
identity_stubs="$identity_test/stubs"
identity_stub_log="$identity_test/stubbed-commands.log"
mkdir -p "$identity_home" "$identity_xdg/git" "$identity_stubs"
cat > "$identity_stubs/git" <<'EOF'
#!/bin/sh
printf 'git %s\n' "$*" >> "$STUB_LOG"
exit 97
EOF
cat > "$identity_stubs/git-config" <<'EOF'
#!/bin/sh
printf 'git-config %s\n' "$*" >> "$STUB_LOG"
exit 97
EOF
chmod +x "$identity_stubs/git" "$identity_stubs/git-config"
printf '[user]\nname = wyag identity test\nemail = wyag-identity@example.com\n' \
    > "$identity_xdg/git/config"
(
    cd "$identity_test"
    HOME="$identity_home" \
    XDG_CONFIG_HOME="$identity_xdg" \
    STUB_LOG="$identity_stub_log" \
    PATH="$identity_stubs:$PATH" \
    python3 - "$wyag" <<'PY'
import importlib.util
import os
import pathlib
import sys

wyag_path = pathlib.Path(sys.argv[1])
spec = importlib.util.spec_from_file_location("libwyag", wyag_path.parent / "libwyag.py")
libwyag = importlib.util.module_from_spec(spec)
spec.loader.exec_module(libwyag)

expected = "wyag identity test <wyag-identity@example.com>"
actual = libwyag.gitconfig_user_get(libwyag.gitconfig_read())
if actual != expected:
    raise AssertionError(f"configured identity: expected {expected!r}, got {actual!r}")
print(f"PASS: configured identity expected={expected!r} actual={actual!r}")

config_path = pathlib.Path(os.environ["XDG_CONFIG_HOME"]) / "git" / "config"
config_path.write_text("[user]\nname = incomplete identity\n", encoding="utf-8")
actual = libwyag.gitconfig_user_get(libwyag.gitconfig_read())
if actual is not None:
    raise AssertionError(f"missing email: expected None, got {actual!r}")
print(f"PASS: missing email expected=None actual={actual!r}")

config_path.write_text("", encoding="utf-8")
actual = libwyag.gitconfig_user_get(libwyag.gitconfig_read())
if actual is not None:
    raise AssertionError(f"missing user section: expected None, got {actual!r}")
print(f"PASS: missing user section expected=None actual={actual!r}")
PY
)
if [[ -e "$identity_stub_log" ]]; then
    echo "Expected no external git or git-config command calls" >&2
    cat "$identity_stub_log" >&2
    exit 1
fi
echo "PASS: stubbed git and git-config commands were not invoked"

gitignore_prepare() {
    mkdir -p a/b/c/
    echo "!*.txt" > a/b/c/.gitignore
    echo "*.txt" > a/b/.gitignore
    echo "*.org" > a/.gitignore
    git add -A
}

step "gitignore"
cd left
gitignore_prepare
"$wyag" check-ignore a/b/c/hello.txt > ../file1
"$wyag" check-ignore a/b/hello.txt >> ../file1
"$wyag" check-ignore a/hello.org >> ../file1
"$wyag" check-ignore hello.org >> ../file1
cd ../right
set +e # git will return with non-zero
gitignore_prepare
git check-ignore a/b/c/hello.txt > ../file2
git check-ignore a/b/hello.txt >> ../file2
git check-ignore a/hello.org >> ../file2
git check-ignore hello.org >> ../file2
set -e
cd ..
cmp file1 file2




step THIS WAS A TRIUMPH
step "I'M MAKING A NOTE HERE"
step "HUGE SUCCESS"
