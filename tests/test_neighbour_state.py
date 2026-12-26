"""Tests for hooks/neighbour_state.py: which repositories are looked at and what counts as a change. Real git in temp
folders."""

import json
import subprocess

import pytest

from helpers import git_repo, write
from neighbour_state import changes, repositories, take


def commit(repo, message="work"):
    identity = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", *identity, "commit", "-qam", message], cwd=str(repo), check=True)


@pytest.fixture
def site(tmp_path):
    repo = git_repo(tmp_path / "all" / "site", {"a.txt": "one\n", ".gitignore": "*.env\nlogs/\n"})
    commit(repo)
    return repo


def test_folders_give_the_repositories_directly_inside_without_the_own_project(tmp_path, site):
    # Risk: the project the agent works in is reported at every run, or a plain folder is asked for its status.
    own = git_repo(tmp_path / "all" / "own")
    (tmp_path / "all" / "notes").mkdir()
    assert repositories([tmp_path / "all", site, tmp_path / "missing"], but=[own]) == [site.as_posix()]


@pytest.mark.parametrize(
    "change, told",
    [
        (lambda r: write(r / "a.txt", "two\n"), "a.txt"),
        (lambda r: write(r / "new" / "б.txt", "x"), "new/б.txt"),
        (lambda r: (r / "a.txt").unlink(), "a.txt"),
        (lambda r: write(r / "app.env", "KEY=2-longer"), "app.env"),
        (lambda r: (write(r / "a.txt", "two\n"), commit(r)), "another commit"),
    ],
    ids=["edited", "new", "deleted", "ignored-key-file", "committed"],
)
def test_a_change_is_named(site, change, told):
    # Risk: a script of an agent changes another project and nobody hears of it.
    write(site / "app.env", "KEY=1")
    places = [site.as_posix()]
    before = json.loads(json.dumps(take(places, ["app.env"])))  # as it comes back from the file
    change(site)
    (line,) = changes(before, take(places, ["app.env"]))
    assert line.startswith(site.as_posix()) and told in line


def test_nothing_new_is_no_change_also_with_old_edits_and_logs(site):
    # Risk: a false alarm after every agent, so that nobody reads the real one.
    write(site / "a.txt", "an edit of the owner")
    before = take([site.as_posix()], ["app.env"])
    write(site / "logs" / "run.log", "line")
    assert changes(before, take([site.as_posix()], ["app.env"])) == []


def test_an_edit_that_was_there_already_and_goes_on_is_told(site):
    # Risk: git shows the same status before and after, and the second edit is missed.
    write(site / "a.txt", "an edit of the owner")
    before = take([site.as_posix()])
    write(site / "a.txt", "an edit of the owner and more")
    assert len(changes(before, take([site.as_posix()]))) == 1


def test_a_repository_that_cannot_be_read_or_has_no_commit_breaks_nothing(tmp_path):
    empty = git_repo(tmp_path / "empty", {"a.txt": "x"})
    broken = tmp_path / "broken"
    (broken / ".git").mkdir(parents=True)
    state = take([empty.as_posix(), broken.as_posix()])
    assert list(state) == [empty.as_posix()]


def test_many_files_are_cut(site):
    before = take([site.as_posix()])
    for number in range(20):
        write(site / f"n{number:02}.txt", "x")
    (line,) = changes(before, take([site.as_posix()]))
    assert "and 12 more" in line
