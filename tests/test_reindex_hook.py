"""Tests for hooks/reindex_hook.py: rebuilds only Markdown files that already have an index, and never fails
or blocks the tool call, whatever arrives on stdin or whatever state the file or the plugin is in."""

import io
import json
import os

import pytest

import manual_index
import reindex_hook
import update_manual_index
from helpers import HOOKS, ROOT, run, write

START, END = manual_index.START, manual_index.END
DOC = "# T\n\n## A\n> about a\ntext\n\n## B\n> about b\n"


def run_hook(payload):
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return reindex_hook.main(io.StringIO(raw))


def indexed(path, bom=False):
    p = write(path, DOC, bom=bom)
    update_manual_index.build(p)
    return p


@pytest.mark.parametrize("name, bom", [("CTX.md", False), ("CONTEXT.MD", False), ("BOM.md", True)])
def test_edited_md_with_index_is_rebuilt(tmp_path, name, bom):
    p = indexed(tmp_path / name, bom=bom)
    p.write_bytes(p.read_bytes().replace(b"## A\n", b"## A\nnew line\n"))
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    lines = p.read_text(encoding="utf-8-sig").splitlines()
    row_b = next(l for l in lines if "| B |" in l)
    assert lines[int(row_b.split("|")[1].split("–")[0]) - 1] == "## B"


def test_bom_file_with_index_on_first_line_is_rebuilt(tmp_path):
    p = write(tmp_path / "BOM1.md", f"{START}\n{END}\n## A\n> a\ntext\n", bom=True)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert "| A | a |" in p.read_text(encoding="utf-8")


def test_relative_path_is_resolved_from_cwd(tmp_path, monkeypatch):
    p = indexed(tmp_path / "docs" / "M.md")
    p.write_bytes(p.read_bytes() + b"\n## C\n> about c\n")
    monkeypatch.chdir(tmp_path)
    assert run_hook({"tool_input": {"file_path": "docs/M.md"}}) == 0
    assert "| C | about c |" in p.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    "name, text",
    [
        ("NOTES.md", DOC),  # no index markers
        ("FENCE.md", DOC + f"```\n{START}\n{END}\n```\n"),  # markers only inside a fence
        ("x.py", START + "\n"),  # not Markdown
        ("E.md", ""),  # empty file
        ("notes.txt", f"# T\n{START}\n{END}\n## A\n> a\n"),  # real index, but not a .md file
    ],
)
def test_files_without_a_real_index_are_left_alone(tmp_path, name, text):
    p = write(tmp_path / name, text)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_text(encoding="utf-8") == text


@pytest.mark.parametrize(
    "payload",
    [
        "",
        "not json",
        {},
        {"tool_input": None},
        {"tool_input": {}},
        {"tool_input": {"file_path": None}},
        {"tool_input": {"file_path": ""}},
        {"tool_input": {"file_path": 5}},
        {"tool_input": {"file_path": ["M.md"]}},
        {"tool_input": "M.md"},
        [],
        "M.md",
        None,
        42,
        {"tool_input": {"file_path": "missing.md"}},
        {"tool_input": {"file_path": "folder.md"}},
    ],
)
def test_odd_payloads_exit_zero_and_change_nothing(tmp_path, monkeypatch, payload):
    p = indexed(tmp_path / "M.md")
    (tmp_path / "folder.md").mkdir()
    monkeypatch.chdir(tmp_path)
    before = p.read_bytes()
    assert run_hook(payload) == 0
    assert p.read_bytes() == before


@pytest.mark.parametrize(
    "raw",
    [
        f"# T\n{START}\n{START}\n{END}\n## A\n".encode(),  # two STARTs
        f"# T\n{START}\n## A\n```\n{END}\n```\n".encode(),  # END only in a fence
        b"# T\n\xff\xfe latin1 \xe9\n" + START.encode() + b"\n" + END.encode() + b"\n",  # not UTF-8
    ],
)
def test_broken_file_is_reported_and_kept(tmp_path, capsys, raw):
    p = tmp_path / "BAD.md"
    p.write_bytes(raw)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_bytes() == raw
    assert "dev-workflow reindex" in capsys.readouterr().err


@pytest.mark.parametrize("stdin", [b"", b"\xff\xfe{\x00"])
def test_cli_with_empty_or_binary_stdin_exits_zero(tmp_path, stdin):
    proc = run(HOOKS / "reindex_hook.py", cwd=tmp_path, stdin=stdin)
    assert proc.returncode == 0, proc.stderr


def test_cli_relative_path_from_other_cwd_is_a_quiet_noop(tmp_path):
    p = indexed(tmp_path / "M.md")
    p.write_bytes(p.read_bytes() + b"\n## C\n")
    before = p.read_bytes()
    (tmp_path / "elsewhere").mkdir()
    proc = run(HOOKS / "reindex_hook.py", cwd=tmp_path / "elsewhere", stdin=b'{"tool_input": {"file_path": "M.md"}}')
    assert proc.returncode == 0, proc.stderr
    assert p.read_bytes() == before


def test_cli_reads_utf8_stdin_with_cyrillic_path_under_legacy_codepage(tmp_path):
    p = indexed(tmp_path / "Контекст.md")
    p.write_bytes(p.read_bytes() + "\n## C\n> about c\n".encode())
    payload = json.dumps({"tool_input": {"file_path": str(p)}}, ensure_ascii=False).encode("utf-8")
    proc = run(HOOKS / "reindex_hook.py", stdin=payload, env={**os.environ, "PYTHONIOENCODING": "cp1252"})
    assert proc.returncode == 0, proc.stderr
    assert "| C | about c |" in p.read_text(encoding="utf-8")


def test_cli_with_broken_scripts_folder_exits_zero(tmp_path):
    write(tmp_path / "scripts" / "update_manual_index.py", "raise ImportError('broken')\n")
    hook = tmp_path / "hooks" / "reindex_hook.py"
    hook.parent.mkdir()
    hook.write_bytes((ROOT / "hooks" / "reindex_hook.py").read_bytes())
    proc = run(hook, stdin=b'{"tool_input": {"file_path": "x.md"}}')
    assert proc.returncode == 0
    assert b"dev-workflow reindex" in proc.stderr
