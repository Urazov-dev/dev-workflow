"""Offline edge-case tests for the index header of update_manual_index.py (plugin v0.2.2).

The header now tells agents to rebuild with `python "<scripts>/update_manual_index.py" {name}` and explains that
<scripts> is the plugin scripts folder. Covered: an old one-line header is replaced (block grows by one line,
ranges stay right), idempotence and mtime, CRLF / BOM files, quote characters and odd file names, the
check_doc_refs.py skip of the generated block, and the reindex hook. Everything runs in tmp_path.
"""
import io
import re
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import check_doc_refs
import reindex_hook
import update_manual_index

START, END = update_manual_index.START, update_manual_index.END
SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
NEW_LINE_1 = 'Rebuild the index after edits: `python "<scripts>/update_manual_index.py" {cmd_name}`'


def cmd_name(name):
    """The name as the rebuild command shows it: quoted when it has a space."""
    return name if re.fullmatch(r"[A-Za-z0-9._-]+", name) else f'"{name}"'
NEW_LINE_2 = "(`<scripts>` is the scripts folder of the dev-workflow plugin, named at session start)."
OLD_LINE = "Rebuild the index with `python update_manual_index.py {name}` after edits."

# Body of the index block as the v0.2.1 script wrote it (one-line rebuild hint).
OLD_BLOCK_TEMPLATE = [
    START,
    "## Index",
    "",
    "For AI agents and people: do not read the whole file. Find the section in the table and read only",
    "its lines (e.g. `Read {name} offset=<start> limit=<count>`",
    "or `Get-Content {name} | Select-Object -Skip <start-1> -First <count>`).",
    OLD_LINE,
    "",
    "| Lines | Section | About |",
    "|---|---|---|",
]
BODY = "# Title\n\nintro text\n\n## Alpha\n> Alpha summary\nbody a\n\n## Beta\nbody b\n> Beta summary\n"
ROW = re.compile(r"^\| (\d+)–(\d+) \| (.*?) \| (.*) \|$")


def write_bytes(path, text, newline="\n"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return path


def build_old(tmp_path, name="MANUAL.md", newline="\n", bom="", body=BODY):
    """Write a file with the OLD v0.2.1 block: build with the current script, then swap the header back."""
    p = write_bytes(tmp_path / name, bom + body, newline)
    update_manual_index.build(p)
    text = p.read_bytes().decode("utf-8")
    new_block = [h.format(name=name, cmd_name=cmd_name(name)) for h in update_manual_index.HEADER]
    old_block = [line.format(name=name) for line in OLD_BLOCK_TEMPLATE]
    nl = "\r\n" if newline == "\r\n" else "\n"
    old_text = text.replace(nl.join(new_block) + nl, nl.join(old_block) + nl, 1)
    assert old_text != text, "new header not found in built output"
    p.write_bytes(old_text.encode("utf-8"))
    return p


def rows_of(text):
    return [m.groups() for m in (ROW.match(l) for l in text.splitlines()) if m]


def assert_ranges_point_at_headings(text):
    """Every row starts on its heading and ends right before the next heading (or at the file end)."""
    lines = text.splitlines()
    rows = rows_of(text)
    assert rows, "no index rows"
    headings = [i + 1 for i, l in enumerate(lines) if l.startswith("## ") and l != "## Index"]
    for start, end, title, _ in rows:
        s, e = int(start), int(end)
        assert lines[s - 1] == f"## {title}"
        after = [h for h in headings if h > s]
        if after:
            assert e == after[0] - 1
        else:
            assert e == len(lines)


def run_script(args, cwd):
    proc = subprocess.run([sys.executable, str(SCRIPTS / "update_manual_index.py"), *args], cwd=str(cwd),
                          capture_output=True, timeout=60)
    return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8", "replace")


# --- old one-line header is replaced ----------------------------------------

def test_ih_old_header_is_replaced_by_new_header(tmp_path):
    p = build_old(tmp_path)
    assert OLD_LINE.format(name="MANUAL.md") in p.read_text(encoding="utf-8")
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")) in text
    assert NEW_LINE_2 in text
    assert "Rebuild the index with" not in text
    assert "python update_manual_index.py" not in text


def test_ih_old_header_gets_single_copy_of_block(tmp_path):
    p = build_old(tmp_path)
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert text.count(START) == 1 and text.count(END) == 1
    assert text.count("## Index") == 1
    assert text.count(NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md"))) == 1
    assert text.count(NEW_LINE_2) == 1


def test_ih_block_grows_by_exactly_one_line(tmp_path):
    p = build_old(tmp_path)
    old_lines = p.read_text(encoding="utf-8").splitlines()
    update_manual_index.build(p)
    new_lines = p.read_text(encoding="utf-8").splitlines()
    assert len(new_lines) == len(old_lines) + 1


def test_ih_ranges_are_correct_after_header_upgrade(tmp_path):
    p = build_old(tmp_path)
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert_ranges_point_at_headings(text)
    rows = rows_of(text)
    assert [r[2] for r in rows] == ["Alpha", "Beta"]
    assert [r[3] for r in rows] == ["Alpha summary", "Beta summary"]


def test_ih_old_header_with_no_sections_gives_empty_table(tmp_path):
    p = build_old(tmp_path, body="# Only title\n")
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")) in text
    assert rows_of(text) == []
    assert text.splitlines()[-1] == END


# --- idempotence -------------------------------------------------------------

def test_ih_rebuild_of_new_header_is_byte_identical(tmp_path):
    p = build_old(tmp_path)
    update_manual_index.build(p)
    first = p.read_bytes()
    update_manual_index.build(p)
    assert p.read_bytes() == first


def test_ih_up_to_date_file_keeps_mtime(tmp_path):
    p = write_bytes(tmp_path / "MANUAL.md", BODY)
    update_manual_index.build(p)
    past = 1_000_000_000_000_000_000  # ns, far in the past
    os.utime(p, ns=(past, past))
    update_manual_index.build(p)
    assert p.stat().st_mtime_ns == past


def test_ih_cli_rebuild_in_new_process_is_idempotent(tmp_path):
    p = build_old(tmp_path)
    code, _, _ = run_script(["MANUAL.md"], tmp_path)
    assert code == 0
    first = p.read_bytes()
    code, _, _ = run_script(["MANUAL.md"], tmp_path)
    assert code == 0
    assert p.read_bytes() == first


def test_ih_cli_default_name_is_manual_in_cwd(tmp_path):
    p = build_old(tmp_path)
    code, _, _ = run_script([], tmp_path)
    assert code == 0
    text = p.read_text(encoding="utf-8")
    assert NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")) in text


# --- line endings and BOM -----------------------------------------------------

def test_ih_crlf_file_keeps_crlf_in_both_new_header_lines(tmp_path):
    p = build_old(tmp_path, newline="\r\n")
    update_manual_index.build(p)
    raw = p.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")  # no bare LF anywhere
    assert (NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")) + "\r\n").encode("utf-8") in raw
    assert (NEW_LINE_2 + "\r\n").encode("utf-8") in raw


def test_ih_crlf_file_ranges_are_correct(tmp_path):
    p = build_old(tmp_path, newline="\r\n")
    update_manual_index.build(p)
    assert_ranges_point_at_headings(p.read_bytes().decode("utf-8").replace("\r\n", "\n"))


def test_ih_crlf_rebuild_is_idempotent(tmp_path):
    p = build_old(tmp_path, newline="\r\n")
    update_manual_index.build(p)
    first = p.read_bytes()
    update_manual_index.build(p)
    assert p.read_bytes() == first


def test_ih_bom_is_kept_with_old_header(tmp_path):
    p = build_old(tmp_path, bom="﻿")
    update_manual_index.build(p)
    raw = p.read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf")
    assert raw.count(b"\xef\xbb\xbf") == 1
    text = raw.decode("utf-8")[1:]
    assert NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")) in text


# --- quote characters and file names ------------------------------------------

def test_ih_quote_characters_survive_exactly(tmp_path):
    p = build_old(tmp_path)
    update_manual_index.build(p)
    line = next(l for l in p.read_text(encoding="utf-8").splitlines() if "update_manual_index.py" in l)
    assert line == NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md"))
    assert line.count('"') == 2 and line.count("`") == 2
    assert '"<scripts>/update_manual_index.py"' in line


def test_ih_header_has_no_unformatted_placeholders(tmp_path):
    """The header is a template: only {name} may be a placeholder, nothing else may be left unformatted."""
    p = write_bytes(tmp_path / "MANUAL.md", BODY)
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert "{name}" not in text
    assert "{" not in text.split(START, 1)[1].split(END, 1)[0]


@pytest.mark.parametrize("name", ["Мануал проекта.md", "my doc (v2).md", "a{b}c.md"])
def test_ih_odd_file_names_are_substituted(tmp_path, name):
    p = write_bytes(tmp_path / name, BODY)
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert NEW_LINE_1.format(cmd_name=cmd_name(name)) in text
    assert "{name}" not in text
    assert_ranges_point_at_headings(text)


def test_ih_name_with_spaces_is_quoted_in_rebuild_command(tmp_path):
    name = "my doc.md"
    p = write_bytes(tmp_path / name, BODY)
    update_manual_index.build(p)
    line = next(l for l in p.read_text(encoding="utf-8").splitlines() if "update_manual_index.py" in l)
    assert '"my doc.md"' in line


def test_ih_cli_with_spaces_and_cyrillic_name(tmp_path):
    name = "Мой мануал.md"
    p = write_bytes(tmp_path / name, BODY)
    code, out, _ = run_script([name], tmp_path)
    assert code == 0 and "Index updated" in out
    assert NEW_LINE_1.format(cmd_name=cmd_name(name)) in p.read_text(encoding="utf-8")


# --- check_doc_refs.py ignores the generated block ----------------------------

def git_repo_without_script(tmp_path, doc_text):
    root = tmp_path / "repo"
    write_bytes(root / "app" / "worker.py", "def run_job():\n    pass\n")
    write_bytes(root / "DOC.md", doc_text)
    subprocess.run(["git", "init", "-q"], cwd=str(root), check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
    return root


def test_ih_check_doc_refs_does_not_report_script_from_header(tmp_path):
    """A repo without update_manual_index.py: the generated header must not produce a missing reference."""
    p = write_bytes(tmp_path / "scratch.md", BODY)
    update_manual_index.build(p)
    root = git_repo_without_script(tmp_path, p.read_text(encoding="utf-8"))
    assert not (root / "update_manual_index.py").exists()
    res = check_doc_refs.check(["DOC.md"], root)
    assert res["ok"] is True
    assert all("update_manual_index" not in m["ref"] for m in res["missing"])


def test_ih_check_doc_refs_skips_old_one_line_header_too(tmp_path):
    p = build_old(tmp_path)
    root = git_repo_without_script(tmp_path, p.read_text(encoding="utf-8"))
    res = check_doc_refs.check(["DOC.md"], root)
    assert res["ok"] is True


def test_ih_check_doc_refs_reports_script_name_outside_block(tmp_path):
    """Positive control: the same name written outside the generated block is reported."""
    root = git_repo_without_script(tmp_path, "# T\n\nRun `update_manual_index.py` by hand.\n")
    res = check_doc_refs.check(["DOC.md"], root)
    assert res["ok"] is False
    assert [m["ref"] for m in res["missing"]] == ["update_manual_index.py"]


def test_ih_header_spans_never_yield_script_file_reference():
    """Even without the skip, no backtick span of the header is a file reference to update_manual_index.py."""
    for line in (NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")), NEW_LINE_2):
        for span in check_doc_refs.SPAN_RE.findall(line):
            kind, name = check_doc_refs.kind_of(span)
            assert not (kind == "file" and name.endswith("update_manual_index.py")), span


# --- reindex hook ---------------------------------------------------------------

def test_ih_hook_upgrades_old_header_after_edit(tmp_path):
    p = build_old(tmp_path)
    p.write_text(p.read_text(encoding="utf-8").replace("body a", "body a\nadded"), encoding="utf-8")
    assert reindex_hook.main(io.StringIO(json.dumps({"tool_input": {"file_path": str(p)}}))) == 0
    text = p.read_text(encoding="utf-8")
    assert NEW_LINE_1.format(cmd_name=cmd_name("MANUAL.md")) in text
    assert "Rebuild the index with" not in text
    assert_ranges_point_at_headings(text)


def test_ih_hook_keeps_crlf_with_new_header(tmp_path):
    p = build_old(tmp_path, newline="\r\n")
    assert reindex_hook.main(io.StringIO(json.dumps({"tool_input": {"file_path": str(p)}}))) == 0
    raw = p.read_bytes()
    assert raw.count(b"\n") == raw.count(b"\r\n")
    assert NEW_LINE_2.encode("utf-8") in raw


def test_ih_hook_leaves_header_free_file_alone(tmp_path):
    p = write_bytes(tmp_path / "PLAIN.md", "# T\n\nno index here\n")
    before = p.read_bytes()
    assert reindex_hook.main(io.StringIO(json.dumps({"tool_input": {"file_path": str(p)}}))) == 0
    assert p.read_bytes() == before


@pytest.mark.parametrize("name, shown", [
    ("MANUAL.md", "MANUAL.md"),
    ("my_doc-2.md", "my_doc-2.md"),
    ("a&b.md", '"a&b.md"'),
    ("doc (v2).md", '"doc (v2).md"'),
    ("Мануал.md", '"Мануал.md"'),
])
def test_ih_rebuild_command_quotes_names_with_shell_characters(tmp_path, name, shown):
    """Literal expectation (not the cmd_name() helper): only plain ASCII names stay unquoted."""
    p = write_bytes(tmp_path / name, BODY)
    update_manual_index.build(p)
    expected = 'Rebuild the index after edits: `python "<scripts>/update_manual_index.py" ' + shown + '`'
    assert expected in p.read_text(encoding="utf-8").splitlines()
