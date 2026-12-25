"""Tests for hooks/guard_policy.py: the guard file (absent = no guard, broken = error), the rules of a project merged
with the shared ones, the other guarded projects, and finding the main folder of a git working tree from its `.git`
file (hand-written and a real `git worktree add`). The real ~/.claude is never read: DEV_WORKFLOW_GUARD points at a
temp path in every test."""

import json
import re
import subprocess

import pytest

from guard_policy import config_path, load, policy_for, project_of, same
from helpers import make_git_folder, make_worktree, write


@pytest.fixture(autouse=True)
def guard_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(tmp_path / "absent-policy.json"))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


def guard_file(tmp_path, data):
    text = data if isinstance(data, str) else json.dumps(data)
    return write(tmp_path / "guard" / "policy.json", text)


def test_missing_file_means_no_guard(tmp_path):
    assert load(tmp_path / "absent.json") is None


def test_file_with_a_byte_order_mark_is_read(tmp_path):
    path = tmp_path / "policy.json"
    path.write_bytes(b"\xef\xbb\xbf" + json.dumps({"projects": {}, "ports": [8080]}).encode("utf-8"))
    assert load(path)["ports"] == [8080]


@pytest.mark.parametrize(
    "data",
    [
        "{",  # not JSON
        "[]",  # not an object
        {"projects": []},  # projects must be an object
        {"projects": {}, "protected": [""]},  # an empty name is no rule
        {"projects": {}, "protected": "app.env"},  # a list, not a string
        {"projects": {}, "ports": ["8080"]},  # ports are numbers
        {"projects": {}, "commands": [5]},
        {"projects": {"C:/x": {"ports": "8080"}}},  # the part of a project is checked too
    ],
)
def test_broken_file_raises_so_the_guard_cannot_switch_off_quietly(tmp_path, data):
    with pytest.raises(ValueError):
        load(guard_file(tmp_path, data))


def test_invalid_regular_expression_raises(tmp_path):
    with pytest.raises((ValueError, re.error)):
        load(guard_file(tmp_path, {"projects": {}, "commands": ["("]}))


def test_boolean_is_not_a_port(tmp_path):
    with pytest.raises(ValueError):
        load(guard_file(tmp_path, {"projects": {}, "ports": [True]}))


def test_policy_for_merges_shared_and_project_rules(tmp_path):
    app, other = make_git_folder(tmp_path / "app"), make_git_folder(tmp_path / "other")
    config = load(
        guard_file(
            tmp_path,
            {
                "projects": {
                    str(app): {"protected": ["secrets.txt"], "ports": [9000]},
                    str(other): {"commands": [r"other_service\.ps1 stop"]},
                },
                "protected": ["app.env"],
                "ports": [8080],
                "no_env_files": ["APP_ENV_FILE"],
            },
        )
    )
    policy = policy_for(config, [str(app / "src")])
    assert policy.project == str(app)
    assert policy.protected == ("app.env", "secrets.txt")
    assert policy.ports == (8080, 9000)
    assert policy.no_env_files == ("APP_ENV_FILE",)
    assert policy.commands == ()
    assert policy.others == (str(other),)


def test_policy_for_first_folder_of_a_guarded_project_wins(tmp_path):
    app = make_git_folder(tmp_path / "app")
    config = load(guard_file(tmp_path, {"projects": {str(app): {}}}))
    outside = tmp_path / "plain"
    outside.mkdir()
    assert policy_for(config, [None, str(outside), str(app)]).project == str(app)


def test_policy_for_outside_every_guarded_project_is_none(tmp_path):
    app = make_git_folder(tmp_path / "app")
    config = load(guard_file(tmp_path, {"projects": {str(app): {}}}))
    unguarded = make_git_folder(tmp_path / "unguarded")
    assert policy_for(config, [str(unguarded), None]) is None


def test_policy_for_matches_a_project_key_with_a_trailing_slash(tmp_path):
    app = make_git_folder(tmp_path / "app")
    config = load(guard_file(tmp_path, {"projects": {app.as_posix() + "/": {}}}))
    assert policy_for(config, [str(app)]) is not None


def test_project_of_finds_the_folder_with_git_from_any_depth(tmp_path):
    app = make_git_folder(tmp_path / "app")
    assert same(project_of(app)) == same(app)
    assert same(project_of(app / "deep" / "new.txt")) == same(app)  # a file that does not exist yet


def test_project_of_outside_a_repository_is_none(tmp_path):
    folder = tmp_path / "plain" / "folder"
    folder.mkdir(parents=True)
    assert project_of(folder) is None


def test_project_of_hand_written_worktree_is_its_main_folder(tmp_path):
    main = make_git_folder(tmp_path / "main")
    tree = make_worktree(tmp_path / "tree", main)
    assert same(project_of(tree / "src")) == same(main)


def test_git_file_that_is_no_worktree_names_the_folder_itself(tmp_path):
    # a submodule or another `gitdir:` file does not make its folder a worktree of somewhere else
    folder = tmp_path / "sub"
    folder.mkdir()
    (folder / ".git").write_text("gitdir: ../.git/modules/sub\n", encoding="utf-8")
    assert same(project_of(folder)) == same(folder)


def test_project_of_a_real_git_worktree_is_its_main_folder(tmp_path, monkeypatch):
    empty = write(tmp_path / "empty.gitconfig", "")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(empty))  # the machine's git settings do not matter here
    main = tmp_path / "main"
    main.mkdir()
    identity = ["-c", "user.name=test", "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q", str(main)], check=True, capture_output=True)
    subprocess.run(["git", *identity, "-C", str(main), "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    tree = tmp_path / "tree"
    subprocess.run(["git", "-C", str(main), "worktree", "add", "-q", str(tree)], check=True, capture_output=True)
    assert same(project_of(tree / "src")) == same(main)


def test_config_path_follows_the_env_override_and_defaults_to_claude_home(monkeypatch, tmp_path):
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(tmp_path / "custom guard.json"))
    assert config_path() == tmp_path / "custom guard.json"
    monkeypatch.delenv("DEV_WORKFLOW_GUARD")
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    assert config_path() == tmp_path / ".claude" / "dev-workflow-guard.json"
