"""Tests for scripts/backup_rules.py: which remote paths are local, which gh visibility is private, and the owner
match on one shared id. The refusal texts and the push skip are covered through the command in
test_backup_context.py."""

import pytest

import backup_rules as rules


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
    assert rules.is_local_remote(url) is local


@pytest.mark.parametrize("visibility, private", [("PRIVATE\n", True), ("PUBLIC\n", False), ("INTERNAL", False)])
def test_only_a_private_visibility_is_private(visibility, private):
    assert rules.is_private_visibility(visibility) is private


def test_project_that_gets_an_origin_later_still_owns_its_backup():
    mine = ["/work/app", "https://example.invalid/app.git"]
    assert rules.owner_conflict("backups/app", "/work/app\n", mine) is None
