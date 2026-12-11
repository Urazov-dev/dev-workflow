"""Tests for hooks/commit_docrefs_hook.py: detects `git commit` (also with -C and chained commands), lists the
changed Markdown files from `git status`, blocks (exit 2) only on stale references in those files, and never
blocks for its own errors. Temp git repos only; the shell command is never run."""

import io
import json
import os
import subprocess

import pytest

import commit_docrefs_hook as hook
from helpers import HOOKS, git_repo, run, write

CLEAN = "Uses `app.py` here.\n"
STALE = "Uses `gone_module.py` here.\n"
BLOCKING_STATES = ("untracked", "modified", "staged")


def make_repo(root):
    return git_repo(root, {"app.py": "x = 1\n", ".gitignore": "ignored.md\n"})


def stage(root, rel):
    subprocess.run(["git", "add", "--", rel], cwd=str(root), check=True)


def payload(command, cwd):
    return {"tool_input": {"command": command}, "cwd": str(cwd)}


def call_main(raw):
    return hook.main(io.StringIO(raw if isinstance(raw, str) else json.dumps(raw)))


@pytest.mark.parametrize(
    "command, expected",
    [
        ("git commit -m x", (True, None)),
        ("git -C sub commit -m x", (True, "sub")),
        ('git -C "my dir" commit -m x', (True, "my dir")),
        ("git -C 'd d' commit", (True, "d d")),
        ("git -c user.name=x commit -m y", (True, None)),
        ("cd x && git add -A && git commit -m x", (True, "x")),
        ("git status; git commit -m x", (True, None)),
        ("echo git commit", (False, None)),  # text, not a command
        ("git status", (False, None)),
        ("git log commit", (False, None)),
        ("git diff --cached", (False, None)),
        ('echo "git commit"', (False, None)),  # quoted text is not matched
        ("", (False, None)),
        ("git commit-tree abc", (False, None)),  # plumbing, not a commit
        ("git --no-pager commit", (True, None)),  # global option before commit
    ],
)
def test_is_commit_recognises_commit_commands(command, expected):
    assert hook.is_commit(command) == expected


def test_changed_docs_lists_only_live_markdown(tmp_path):
    root = make_repo(tmp_path / "repo")
    write(root / "A.md", CLEAN)
    write(root / "old.md", CLEAN)
    write(root / "D.md", CLEAN)
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
    subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "base"],
        cwd=str(root),
        check=True,
    )
    write(root / "A.md", STALE)  # modified, unstaged
    for name in ("Заметки.md", "my notes.md", "Upper.MD"):
        write(root / name, STALE)  # untracked names with Cyrillic, spaces and upper-case extension
    subprocess.run(["git", "mv", "old.md", "new.md"], cwd=str(root), check=True)  # staged rename
    os.remove(root / "D.md")  # deleted, unstaged
    write(root / "S.md", STALE)
    stage(root, "S.md")  # staged new
    write(root / "U.md", STALE)  # untracked
    write(root / "ignored.md", STALE)  # ignored by .gitignore
    write(root / "x.txt", "plain\n")  # not Markdown
    got = sorted(hook.changed_docs(root))
    assert got == sorted(["A.md", "new.md", "S.md", "U.md", "Заметки.md", "my notes.md", "Upper.MD"])


@pytest.mark.parametrize("name", ["NOTES.md", "Заметки.md", "my notes.md"])
@pytest.mark.parametrize(
    "state",
    [
        "untracked",
        "unrelated",
        "modified",
        "staged",
        "clean",
        "deleted",
        "ignored",
        "history",
        "not_md",
        "docrefs_ignore",
    ],
)
def test_commit_is_blocked_only_by_live_stale_ref(tmp_path, capsys, name, state):
    root = make_repo(tmp_path / "repo")
    command = "git commit -m x"
    if state == "untracked":  # new doc staged by the same command
        write(root / name, STALE)
        command = "git add -A && git commit -m x"
    elif state == "unrelated":  # the user's unfinished doc, not part of this commit: must not block
        write(root / name, STALE)
    elif state == "modified":
        write(root / name, CLEAN)
        stage(root, name)
        write(root / name, STALE)
    elif state == "staged":
        write(root / name, STALE)
        stage(root, name)
    elif state == "clean":
        write(root / name, CLEAN)
    elif state == "deleted":  # stale .md staged, then removed from disk: not checked
        write(root / name, STALE)
        stage(root, name)
        os.remove(root / name)
    elif state == "ignored":  # stale .md matched by .gitignore: not checked
        write(root / "ignored.md", STALE)
    elif state == "history":  # stale ref inside docrefs:off / docrefs:on
        write(root / name, "<!-- docrefs:off -->\n" + STALE + "<!-- docrefs:on -->\n")
    elif state == "not_md":  # stale ref in a non-Markdown file: not checked
        write(root / "notes.txt", STALE)
    else:  # external name listed in .docrefs-ignore
        write(root / name, STALE)
        write(root / ".docrefs-ignore", "gone_module.py\n")
    rc = call_main(payload(command, root))
    err = capsys.readouterr().err
    if state in BLOCKING_STATES:
        assert rc == 2
        assert "commit blocked" in err and name in err and "gone_module.py" in err
    else:
        assert rc == 0 and err == ""


def test_non_commit_command_does_not_touch_git(tmp_path, monkeypatch):
    root = make_repo(tmp_path / "repo")
    write(root / "N.md", STALE)  # would block if the hook looked at it
    calls = []
    monkeypatch.setattr(hook, "_git", lambda *a, **k: calls.append(a) or "")
    assert call_main(payload("git status", root)) == 0
    assert call_main(payload("ls -la", root)) == 0
    assert calls == []


@pytest.mark.parametrize(
    "raw",
    [
        "",  # empty stdin
        "not json",  # broken payload
        "[]",  # JSON, but not an object
        '{"tool_input": null}',
        '{"tool_input": {"command": 5}}',  # command of the wrong type
    ],
)
def test_broken_payload_exits_zero(raw):
    assert call_main(raw) == 0


def test_own_errors_exit_zero_and_never_block(tmp_path, monkeypatch, capsys):
    plain = tmp_path / "plain"
    plain.mkdir()
    monkeypatch.chdir(plain)
    assert call_main(payload("git commit -m x", plain)) == 0  # not a git repo
    assert call_main(payload("git commit -m x", tmp_path / "missing")) == 0  # cwd does not exist
    assert call_main(payload('git -C "nope dir" commit', plain)) == 0  # -C target does not exist
    assert "commit check skipped" in capsys.readouterr().err


@pytest.mark.parametrize("dirname", ["sub", "my dir", "Папка"])
@pytest.mark.parametrize(
    "template",
    [
        'git -C "{d}" commit -m x',
        'cd "{d}" && git commit -m x',
    ],
)
def test_commit_in_other_repo_checks_that_repo(tmp_path, capsys, dirname, template):
    plain = tmp_path / "plain"
    plain.mkdir()
    inner = make_repo(plain / dirname)
    write(inner / "N.md", STALE)
    stage(inner, "N.md")
    assert call_main(payload(template.format(d=dirname), plain)) == 2
    assert "N.md" in capsys.readouterr().err


@pytest.mark.parametrize(
    "stale, encoding, expected_rc",
    [
        (True, "utf-8", 2),
        (False, "utf-8", 0),
        (True, "cp1252", 2),  # legacy codepage stderr must not turn the block into an error
    ],
)
def test_hook_run_as_subprocess_reaches_exit_code(tmp_path, stale, encoding, expected_rc):
    root = make_repo(tmp_path / "repo")
    write(root / "Заметки.md", STALE if stale else CLEAN)
    stage(root, "Заметки.md")
    env = dict(os.environ, PYTHONIOENCODING=encoding)
    proc = run(
        HOOKS / "commit_docrefs_hook.py",
        cwd=root,
        stdin=json.dumps(payload("git commit -m x", root)).encode("utf-8"),
        env=env,
    )
    assert proc.returncode == expected_rc
    if stale:
        assert b"commit blocked" in proc.stderr


@pytest.mark.parametrize(
    "command, blocked",
    [
        ("git add A.md && git commit -m x", True),  # named in git add
        ("git add docs && git commit -m x", True),  # folder in git add
        ("git add B.md && git commit -m x", False),  # another file staged, A.md left out
        ("git commit -am x", False),  # -a takes tracked files only; A.md is new
        ("cd sub && cd .. && git add -A && git commit -m x", True),  # every cd is followed
    ],
)
def test_only_docs_the_commit_takes_are_checked(tmp_path, command, blocked):
    root = make_repo(tmp_path / "repo")
    (root / "sub").mkdir()
    write(root / "A.md", STALE)
    write(root / "docs" / "A.md", STALE)
    write(root / "B.md", CLEAN)
    if "docs" not in command:
        os.remove(root / "docs" / "A.md")
    assert call_main(payload(command, root)) == (2 if blocked else 0)


@pytest.mark.parametrize(
    "command, blocked",
    [
        ("cd docs && git add a.md && git commit -m x", True),  # add path relative to the cd folder
        ("git -C docs add a.md && git commit -m x", True),  # add path relative to -C
        ("git add docs/*.md && git commit -m x", True),  # glob
        ("FOO=1 git add -A && FOO=1 git commit -m x", True),  # environment prefix
        ('git commit -m "-am note"', False),  # "-am" inside the message is not the -a option
        ("git commit README.md -m x", True),  # pathspec commit takes the working copy of a tracked file
    ],
)
def test_paths_follow_the_folder_and_pathspecs(tmp_path, command, blocked):
    root = make_repo(tmp_path / "repo")
    write(root / "README.md", CLEAN)
    stage(root, "README.md")
    subprocess.run(
        ["git", "-C", str(root), "commit", "-qm", "readme"],
        check=True,
        env={
            **os.environ,
            "GIT_AUTHOR_NAME": "t",
            "GIT_AUTHOR_EMAIL": "t@t",
            "GIT_COMMITTER_NAME": "t",
            "GIT_COMMITTER_EMAIL": "t@t",
        },
    )
    write(root / "docs" / "a.md", STALE)
    if "README" in command:
        write(root / "README.md", STALE)
        os.remove(root / "docs" / "a.md")
    elif "-am note" in command:
        write(root / "README.md", STALE)  # unstaged, tracked; must not be taken
    assert call_main(payload(command, root)) == (2 if blocked else 0)
