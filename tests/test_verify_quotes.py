"""Tests for scripts/verify_quotes.py: quote parsing, matching, path safety, hints and the CLI contract."""

import json
import os

import pytest

import verify_quotes
from helpers import SCRIPTS, run, write


@pytest.fixture
def qrepo(tmp_path):
    """A small fake repo with one Python file, one nested file and a Cyrillic line."""
    root = tmp_path / "repo"
    write(
        root / "src" / "a.py",
        "def load(path):\n    return open(path)\nx = a | b\n    total = 1  \nприветствие = 'мир'\n",
    )
    write(root / "sub" / "b.py", "y = 2\n")
    return root


def check(tmp_path, qrepo, text):
    return verify_quotes.check(write(tmp_path / "REVIEW.md", text), qrepo)


def test_quote_found_is_ok(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "1. [critical] bad\n   Quote: src/a.py | def load(path):\n")
    assert res["ok"] is True and res["checked"] == 1
    assert res["failed"] == [] and res["unquoted"] == []
    assert "expected" not in res


def test_quote_text_is_stripped_before_matching(tmp_path, qrepo):
    assert check(tmp_path, qrepo, "1. [minor] x\n   Quote: src/a.py |     return open(path)     \n")["ok"] is True


def test_text_not_in_file_gives_closest_line_hint(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "1. [major] typo\n   Quote: src/a.py | def load(paht):\n")
    item = res["failed"][0]
    assert res["ok"] is False
    assert item["reason"] == "text not found in file"
    assert item["hint"] == "closest line: def load(path):"
    assert item["finding"] == 1 and item["review_line"] == 2


def test_text_with_no_similar_line_gets_generic_hint(tmp_path, qrepo):
    item = check(tmp_path, qrepo, "1. [major] x\n   Quote: src/a.py | zzzzqqqqxxxxwwww\n")["failed"][0]
    assert item["hint"].startswith("no similar line")


@pytest.mark.parametrize("path", ["src/none.py", "sub"])  # missing file; a folder, not a file
def test_missing_file_reported(tmp_path, qrepo, path):
    item = check(tmp_path, qrepo, f"1. [major] x\n   Quote: {path} | y = 2\n")["failed"][0]
    assert item["reason"] == "file not found"
    assert "repo root" in item["hint"]


@pytest.mark.parametrize("rel", ["../outside.txt", "src/../../outside.txt", "ABSOLUTE"])
def test_path_escaping_repo_is_rejected(tmp_path, qrepo, rel):
    outside = write(tmp_path / "outside.txt", "secret line")
    rel = outside.as_posix() if rel == "ABSOLUTE" else rel
    res = check(tmp_path, qrepo, f"1. [critical] x\n   Quote: {rel} | secret line\n")
    assert res["ok"] is False
    assert res["failed"][0]["reason"] == "path outside the repo"


@pytest.mark.parametrize(
    "path, text",
    [
        ("sub\\b.py", "y = 2"),  # Windows separator
        ("my dir/c.py", "v = 3"),  # space in the path
        ("заметки.py", "итог = 1"),  # Cyrillic file name and text
        ("src/a.py", "приветствие = 'мир'"),
        ("src/a.py", "x = a | b"),  # only the first '|' separates the path
    ],
)
def test_unusual_paths_and_text_match(tmp_path, qrepo, path, text):
    write(qrepo / "my dir" / "c.py", "v = 3\n")
    write(qrepo / "заметки.py", "итог = 1\n")
    res = check(tmp_path, qrepo, f"1. [minor] x\n   Quote: {path} | {text}\n")
    assert res["ok"] is True, res


def test_cyrillic_mismatch_hint_is_cyrillic(tmp_path, qrepo):
    item = check(tmp_path, qrepo, "1. [minor] x\n   Quote: src/a.py | приветствие = 'мирр'\n")["failed"][0]
    assert item["hint"] == "closest line: приветствие = 'мир'"


def test_empty_quote_reported(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "1. [minor] x\n   Quote: src/a.py |\n2. [minor] y\n   Quote: src/a.py |    \n")
    assert [f["reason"] for f in res["failed"]] == ["empty quote", "empty quote"]


def test_finding_without_quote_is_unquoted(tmp_path, qrepo):
    res = check(
        tmp_path,
        qrepo,
        "1. [critical] a\n   Quote: src/a.py | def load(path):\n2. [major] b\n   no quote for this one\n",
    )
    assert res["ok"] is False
    assert res["unquoted"] == [2] and res["failed"] == []
    assert "expected" in res


def test_quote_line_without_pipe_is_not_a_quote(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "1. [major] x\n   Quote: src/a.py def load\n")
    assert res["checked"] == 0 and res["unquoted"] == [1]


def test_quotes_before_any_finding_are_checked_without_number(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "Quote: sub/b.py | y = 2\n1. [minor] x\n   Quote: src/a.py | def load(path):\n")
    assert res["ok"] is True and res["checked"] == 2
    res = check(tmp_path, qrepo, "Quote: sub/b.py | not here\n")
    assert res["failed"][0]["finding"] is None


def test_heading_ends_the_findings_list(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "1. [critical] a\n## Notes\nQuote: sub/b.py | y = 2\n")
    assert res["checked"] == 1 and res["failed"] == []
    assert res["unquoted"] == [1] and res["ok"] is False


@pytest.mark.parametrize("prefix", ["- ", "* ", "  - ", ""])
def test_bullet_prefix_variants_are_parsed(tmp_path, qrepo, prefix):
    res = check(tmp_path, qrepo, f"1. [minor] x\n{prefix}Quote: sub/b.py | y = 2\n")
    assert res["checked"] == 1 and res["ok"] is True


def test_same_quote_twice_counts_twice(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "1. [minor] x\n   Quote: sub/b.py | y = 2\n2. [minor] y\n   Quote: sub/b.py | y = 2\n")
    assert res["checked"] == 2 and res["ok"] is True


def test_crlf_review_file(tmp_path, qrepo):
    rev = write(tmp_path / "REVIEW.md", "1. [minor] x\n   Quote: sub/b.py | y = 2\n", newline="\r\n")
    assert verify_quotes.check(rev, qrepo)["ok"] is True


def test_two_digit_finding_number(tmp_path, qrepo):
    res = check(tmp_path, qrepo, "10. [critical] x\n   Quote: sub/b.py | y = 2\n11. [minor] no quote\n")
    assert res["unquoted"] == [11]


@pytest.mark.parametrize(
    "line, code, ok",
    [
        ("Quote: sub/b.py | y = 2", 0, True),
        ("Quote: sub/b.py | nope", 1, False),
    ],
)
def test_cli_exit_code_and_json(tmp_path, qrepo, line, code, ok):
    rev = write(tmp_path / "REVIEW.md", f"1. [minor] x\n   {line}\n")
    proc = run(SCRIPTS / "verify_quotes.py", [str(rev), "--root", str(qrepo)], cwd=tmp_path)
    assert proc.returncode == code
    assert json.loads(proc.stdout.decode("utf-8"))["ok"] is ok


def test_cli_missing_review_file_exit_1(tmp_path, qrepo):
    proc = run(SCRIPTS / "verify_quotes.py", [str(tmp_path / "NOPE.md"), "--root", str(qrepo)], cwd=tmp_path)
    assert proc.returncode == 1
    assert "review file not found" in json.loads(proc.stdout.decode("utf-8"))["error"]


def test_cli_default_review_and_root_are_cwd(qrepo):
    write(qrepo / "REVIEW.md", "1. [minor] x\n   Quote: sub/b.py | y = 2\n")
    proc = run(SCRIPTS / "verify_quotes.py", cwd=qrepo)
    assert proc.returncode == 0
    assert json.loads(proc.stdout.decode("utf-8"))["ok"] is True


def test_cli_json_is_utf8_under_legacy_console_codepage(tmp_path, qrepo):
    rev = write(tmp_path / "REVIEW.md", "1. [minor] x\n   Quote: src/a.py | приветствие = 'мирр'\n")
    proc = run(
        SCRIPTS / "verify_quotes.py",
        [str(rev), "--root", str(qrepo)],
        cwd=tmp_path,
        env={**os.environ, "PYTHONIOENCODING": "cp1252"},
    )
    out = proc.stdout.decode("utf-8")
    assert proc.returncode == 1
    assert "closest line: приветствие = 'мир'" in out
