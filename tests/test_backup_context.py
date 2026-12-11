"""Tests for scripts/backup_context.py: the first backup into an empty clone (starts on main, pushed with -u), the
"unchanged" rule (bytes equal AND clean git status), a failed commit then a rerun, push failure after a local
commit, missing project file or non-clone backup folder, restore without overwrite / with --force / when missing,
the config key read, and Cyrillic folder names with CRLF content. Temp folders only: a bare remote, a clone as the
backup repo and a project repo with a local identity. Git's global and system config are switched off so the
developer's own identity never leaks into the expected results."""

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

import backup_context as bc

NAME = bc.NAME
AUTHOR = ("Project Author", "author@example.test")


@pytest.fixture(autouse=True)
def isolated_config(monkeypatch, tmp_path):
    # Point the plugin config at a missing temp file and hide the real git config (identity, autocrlf).
    monkeypatch.setenv("DEV_WORKFLOW_CONFIG", str(tmp_path / "absent-dev-workflow.json"))
    empty_gitconfig = tmp_path / "empty.gitconfig"
    empty_gitconfig.write_text("", encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty_gitconfig))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def git(*args, cwd=None):
    return subprocess.run(
        ["git", *args], cwd=str(cwd) if cwd else None, capture_output=True, text=True, encoding="utf-8", check=True
    ).stdout


def make_env(tmp_path, folder="my-app"):
    """Bare remote, empty clone as the backup repo, and a project repo with a local identity and a context file."""
    remote = tmp_path / "remote.git"
    git("init", "-q", "--bare", str(remote))
    to = tmp_path / "backups" / "clone"
    git("clone", "-q", str(remote), str(to))  # cloning an empty repo only warns
    project = tmp_path / "Projects" / folder
    project.mkdir(parents=True)
    git("init", "-q", str(project))
    git("config", "user.name", AUTHOR[0], cwd=project)
    git("config", "user.email", AUTHOR[1], cwd=project)
    (project / NAME).write_bytes(b"# context\n")
    return SimpleNamespace(remote=remote, to=to, project=project)


def test_first_backup_starts_on_main_and_pushes_with_project_identity(tmp_path):
    env = make_env(tmp_path)
    res = bc.backup(env.project, env.to)
    assert res == {
        "ok": True,
        "action": "backup",
        "path": str(env.to / "my-app" / NAME),
        "committed": True,
        "pushed": True,
    }
    assert git("symbolic-ref", "--short", "HEAD", cwd=env.to).strip() == "main"
    assert git("rev-parse", "--abbrev-ref", "@{u}", cwd=env.to).strip() == "origin/main"
    # The commit is authored like the project's commits, because the backup repo has no identity of its own.
    assert git("log", "-1", "--format=%an <%ae>", cwd=env.to).strip() == f"{AUTHOR[0]} <{AUTHOR[1]}>"
    # The remote got the file on main.
    assert git("--git-dir", str(env.remote), "show", f"main:my-app/{NAME}") == "# context\n"


def test_second_run_is_unchanged_and_a_changed_file_commits_again(tmp_path):
    env = make_env(tmp_path)
    assert bc.backup(env.project, env.to)["committed"] is True

    again = bc.backup(env.project, env.to)
    assert again == {
        "ok": True,
        "action": "backup",
        "path": str(env.to / "my-app" / NAME),
        "committed": False,
        "pushed": False,
        "note": "unchanged",
    }
    assert git("rev-list", "--count", "HEAD", cwd=env.to).strip() == "1"

    (env.project / NAME).write_bytes(b"# context v2\n")
    changed = bc.backup(env.project, env.to)
    assert changed["ok"] is True and changed["committed"] is True and changed["pushed"] is True
    assert "note" not in changed
    assert git("rev-list", "--count", "HEAD", cwd=env.to).strip() == "2"


def test_failed_commit_then_rerun_is_not_reported_unchanged(tmp_path):
    env = make_env(tmp_path)
    assert bc.backup(env.project, env.to)["ok"] is True

    # A pre-commit hook in the backup repo makes the first commit fail after the copy was written.
    hook = env.to / ".git" / "hooks" / "pre-commit"
    hook.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8", newline="\n")
    hook.chmod(0o755)  # Linux runs a hook only when it is executable
    (env.project / NAME).write_bytes(b"# context v2\n")
    failed = bc.backup(env.project, env.to)
    assert failed["ok"] is False and failed["committed"] is False and failed["pushed"] is False
    assert "error" in failed

    # The copy now matches the project but git status is dirty: the rerun must commit, not say "unchanged".
    hook.unlink()
    rerun = bc.backup(env.project, env.to)
    assert rerun["ok"] is True
    assert rerun["committed"] is True
    assert rerun["pushed"] is True
    assert "note" not in rerun


def test_push_failure_after_local_commit_is_reported_as_not_ok(tmp_path):
    env = make_env(tmp_path)
    git("remote", "set-url", "origin", str(tmp_path / "gone.git"), cwd=env.to)
    res = bc.backup(env.project, env.to)
    assert res["ok"] is False
    assert res["committed"] is True
    assert res["pushed"] is False
    assert res["error"].startswith("committed locally, push failed")
    assert git("rev-list", "--count", "HEAD", cwd=env.to).strip() == "1"


def test_rerun_after_push_failure_pushes_the_pending_commit(tmp_path):
    env = make_env(tmp_path)
    real_remote = str(env.remote)
    git("remote", "set-url", "origin", str(tmp_path / "gone.git"), cwd=env.to)
    assert bc.backup(env.project, env.to)["committed"] is True
    git("remote", "set-url", "origin", real_remote, cwd=env.to)
    rerun = bc.backup(env.project, env.to)
    assert rerun.get("note") != "unchanged"
    assert rerun["pushed"] is True


def test_missing_project_file_or_non_clone_backup_folder_fails(tmp_path, capsys):
    env = make_env(tmp_path)
    (env.project / NAME).unlink()
    res = bc.backup(env.project, env.to)
    assert res["ok"] is False and "not found" in res["error"]

    (env.project / NAME).write_bytes(b"# context\n")
    plain = tmp_path / "plain-folder"
    plain.mkdir()
    res = bc.backup(env.project, plain)
    assert res["ok"] is False and "not a git clone" in res["error"]

    # The CLI exits 1 and still prints the JSON error.
    assert bc.main(["--project", str(env.project), "--to", str(plain)]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_restore_refuses_overwrite_then_force_and_restores_missing_file(tmp_path):
    env = make_env(tmp_path)
    bc.backup(env.project, env.to)

    # The project has a different file: restore refuses and leaves it alone.
    (env.project / NAME).write_bytes(b"local edits\n")
    refused = bc.restore(env.project, env.to)
    assert refused["ok"] is False and "--force" in refused["error"]
    assert (env.project / NAME).read_bytes() == b"local edits\n"

    forced = bc.restore(env.project, env.to, force=True)
    assert forced["ok"] is True
    assert (env.project / NAME).read_bytes() == b"# context\n"

    # The project lost its file: restore copies it back without force.
    (env.project / NAME).unlink()
    assert bc.restore(env.project, env.to)["ok"] is True
    assert (env.project / NAME).read_bytes() == b"# context\n"

    # Nothing backed up for this project name: error, nothing written.
    other = tmp_path / "Projects" / "never-backed-up"
    other.mkdir()
    missing = bc.restore(other, env.to)
    assert missing["ok"] is False and "no backup" in missing["error"]
    assert not (other / NAME).exists()


@pytest.mark.parametrize(
    "content, expected",
    [
        ('{"context_backup": "D:/Backups/ctx"}', "D:/Backups/ctx"),
        ('\ufeff{"context_backup": "D:/Backups/ctx"}', "D:/Backups/ctx"),  # BOM written by Windows editors
        ('{"context_backup": ""}', None),
        ('{"context_backup": 5}', None),
        ('{"other": "x"}', None),
        ("{not json", None),
        ("[]", None),
        (None, None),  # no file at all
    ],
)
def test_config_backup_dir_reads_only_a_non_empty_string_key(tmp_path, monkeypatch, content, expected):
    cfg = tmp_path / "cfg" / "dev-workflow.json"
    cfg.parent.mkdir()
    if content is not None:
        cfg.write_bytes(content.encode("utf-8"))
    monkeypatch.setenv("DEV_WORKFLOW_CONFIG", str(cfg))
    got = bc.config_backup_dir()
    assert got == (Path(expected) if expected is not None else None)


def test_main_without_backup_folder_or_key_exits_1_with_json(tmp_path, capsys):
    assert bc.main(["--project", str(tmp_path)]) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False and "no backup folder" in out["error"]


def test_cyrillic_folder_name_with_space_and_crlf_content_round_trips(tmp_path):
    env = make_env(tmp_path, folder="Контекст проекта")
    crlf = "# Контекст\r\n\r\nСтрока с эмодзи 🚀\r\n".encode("utf-8")
    (env.project / NAME).write_bytes(crlf)

    res = bc.backup(env.project, env.to)
    assert res["ok"] is True and res["pushed"] is True
    assert (env.to / "Контекст проекта" / NAME).read_bytes() == crlf
    # Read the remote blob as bytes: text mode would turn CRLF into LF and hide a line-ending change.
    blob = subprocess.run(
        ["git", "--git-dir", str(env.remote), "show", f"main:Контекст проекта/{NAME}"],
        capture_output=True,
        check=True,
    ).stdout
    assert blob == crlf

    (env.project / NAME).unlink()
    assert bc.restore(env.project, env.to)["ok"] is True
    assert (env.project / NAME).read_bytes() == crlf


def test_same_folder_name_from_another_project_is_refused_unless_forced(tmp_path):
    env = make_env(tmp_path)
    assert bc.backup(env.project, env.to)["ok"] is True
    other = tmp_path / "elsewhere" / "my-app"  # same folder name, different project
    other.mkdir(parents=True)
    git("init", "-q", str(other))
    git("config", "user.name", AUTHOR[0], cwd=other)
    git("config", "user.email", AUTHOR[1], cwd=other)
    (other / NAME).write_bytes(b"# other\n")
    refused = bc.backup(other, env.to)
    assert refused["ok"] is False and "another project" in refused["error"]
    assert bc.restore(other, env.to, force=False)["ok"] is False
    assert bc.backup(other, env.to, force=True)["ok"] is True


@pytest.mark.parametrize("private, ok", [(False, False), (None, True)])
def test_push_only_to_a_repo_known_to_be_private(tmp_path, monkeypatch, private, ok):
    env = make_env(tmp_path)
    monkeypatch.setattr(bc, "remote_is_private", lambda to: private)
    res = bc.backup(env.project, env.to)
    assert res["ok"] is ok and res["committed"] is True and res["pushed"] is False
    assert "push skipped" in res["note"]
    assert git("rev-list", "--all", cwd=env.remote).strip() == ""  # nothing reached the remote


def test_local_path_remote_counts_as_private(tmp_path):
    env = make_env(tmp_path)
    assert bc.remote_is_private(env.to) is True


def test_forced_restore_keeps_the_old_file_as_bak(tmp_path):
    env = make_env(tmp_path)
    bc.backup(env.project, env.to)
    (env.project / NAME).write_bytes(b"# unsaved edits\n")
    res = bc.restore(env.project, env.to, force=True)
    assert res["ok"] is True and res["pulled"] is True
    assert (env.project / (NAME + ".bak")).read_bytes() == b"# unsaved edits\n"
    assert (env.project / NAME).read_bytes() == b"# context\n"


@pytest.mark.parametrize(
    "url, local",
    [
        ("C:\\x\\r.git", True),
        ("C:/x/r.git", True),
        ("/srv/r.git", True),
        ("../r.git", True),
        ("\\\\srv\\r", True),
        ("file:///x/r.git", True),
        ("github.com:o/r.git", False),  # scp form without user@: must go through the gh check
        ("git@github.com:o/r.git", False),
        ("https://github.com/o/r", False),
    ],
)
def test_only_unmistakably_local_remotes_skip_the_privacy_check(url, local):
    assert bool(bc.LOCAL_REMOTE.match(url)) is local


def test_url_remote_without_gh_is_not_treated_as_private(tmp_path, monkeypatch):
    env = make_env(tmp_path)
    git("remote", "set-url", "origin", "github.com:o/ctx.git", cwd=env.to)
    real_run = bc.subprocess.run

    def no_gh(cmd, *args, **kwargs):  # gh missing; git still works
        if cmd[0] == "gh":
            raise FileNotFoundError("gh")
        return real_run(cmd, *args, **kwargs)

    monkeypatch.setattr(bc.subprocess, "run", no_gh)
    assert bc.remote_is_private(env.to) is None


def test_second_forced_restore_keeps_both_backups_of_local_edits(tmp_path):
    env = make_env(tmp_path)
    bc.backup(env.project, env.to)
    for edit in (b"# edit 1\n", b"# edit 2\n"):
        (env.project / NAME).write_bytes(edit)
        assert bc.restore(env.project, env.to, force=True)["ok"] is True
    assert (env.project / (NAME + ".bak")).read_bytes() == b"# edit 1\n"
    assert (env.project / (NAME + ".bak1")).read_bytes() == b"# edit 2\n"


def test_project_that_gets_an_origin_later_still_owns_its_backup(tmp_path):
    env = make_env(tmp_path)
    bc.backup(env.project, env.to)
    git("remote", "add", "origin", "https://example.invalid/app.git", cwd=env.project)
    assert bc.backup(env.project, env.to)["ok"] is True


def test_drive_root_project_is_refused(tmp_path, capsys):
    root = Path(tmp_path.anchor)
    assert bc.main(["--project", str(root), "--to", str(tmp_path)]) == 1
    assert "no folder name" in json.loads(capsys.readouterr().out)["error"]
