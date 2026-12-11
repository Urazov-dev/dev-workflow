"""Tests for scripts/update_manual_index.py: index rows and ranges, summaries, fences, replacing old blocks,
broken markers, line endings / BOM / no-op rewrites, the rebuild command in the header, and the CLI."""

import os

import pytest

import update_manual_index
from helpers import SCRIPTS, assert_ranges_point_at_headings, rows_of, run, write

START, END = update_manual_index.START, update_manual_index.END
BASE_DOC = "# Title\n\nintro text\n\n## Alpha\n> Alpha summary\nbody a\n\n## Beta\nbody b\n> Beta summary\n"


def build(tmp_path, text, name="MANUAL.md", **kw):
    p = write(tmp_path / name, text, **kw)
    update_manual_index.build(p)
    return p


def text_of(p):
    return p.read_text(encoding="utf-8-sig").replace("\r\n", "\n")


def test_block_goes_after_title_and_rows_point_at_headings(tmp_path):
    p = build(tmp_path, BASE_DOC)
    text = text_of(p)
    lines = text.splitlines()
    assert lines[:3] == ["# Title", "", START]
    assert "| Lines | Section | About |" in text and "Индекс" not in text
    assert [(r[2], r[3]) for r in rows_of(text)] == [("Alpha", "Alpha summary"), ("Beta", "Beta summary")]
    assert_ranges_point_at_headings(text)


@pytest.mark.parametrize(
    "doc, expected",
    [
        ("# T\n\n## Gamma\nno quote here\n", [("Gamma", "")]),
        ("# T\n\n## D\na\nb\nc\nd\n> just in time\n", [("D", "just in time")]),
        ("# T\n\n## D\na\nb\nc\nd\ne\n> too late\n", [("D", "")]),
        (
            "# Транскрипция\n\n## 1. Обзор и файлы\n> Что это и где лежит.\n",
            [("1. Обзор и файлы", "Что это и где лежит.")],
        ),
        ("## Alpha\n> a\nbody\n\n## Beta\nb\n", [("Alpha", "a"), ("Beta", "")]),  # no title line
        ("# T\n\n## Alpha   \n> a\n\n##  Spaced\n> s\n", [("Alpha", "a"), ("Spaced", "s")]),
        ("# T\n\n## Real\n> r\n```\n## not a section\n```\n~~~\n## fake\n~~~\n", [("Real", "r")]),
    ],
)
def test_rows_and_summaries(tmp_path, doc, expected):
    p = build(tmp_path, doc)
    assert [(r[2], r[3]) for r in rows_of(text_of(p))] == expected
    assert_ranges_point_at_headings(text_of(p))


def test_pipe_in_summary_is_escaped(tmp_path):
    p = build(tmp_path, "# T\n\n## Alpha\n> a | b\nbody\n")
    row = next(l for l in text_of(p).splitlines() if "Alpha" in l and l.startswith("| "))
    assert "\\|" in row and len(row.split(" | ")) == 3


def test_rows_recomputed_after_new_section(tmp_path):
    p = build(tmp_path, BASE_DOC)
    p.write_text(text_of(p) + "\n## Gamma\n> g\nbody g\n", encoding="utf-8")
    update_manual_index.build(p)
    assert [r[2] for r in rows_of(text_of(p))] == ["Alpha", "Beta", "Gamma"]
    assert_ranges_point_at_headings(text_of(p))


def test_section_before_existing_block_is_indexed(tmp_path):
    p = build(tmp_path, f"# T\n\n## Early\ntext\n\n{START}\n## Index\nold\n{END}\n\n## Later\nbody\n")
    assert [r[2] for r in rows_of(text_of(p))] == ["Early", "Later"]


# --- replacing old blocks -----------------------------------------------------


def test_old_russian_block_is_replaced_not_duplicated(tmp_path):
    old = (
        "# Demo — мануал\n\n"
        f"{START}\n## Индекс\n\n| Строки | Раздел | О чём |\n|---|---|---|\n| 1–5 | 1. Старый | устарело |\n"
        f"{END}\n\n## Alpha\n> Alpha summary\n"
    )
    text = text_of(build(tmp_path, old))
    assert text.count(START) == 1 and text.count("## Index") == 1
    assert "устарело" not in text and [r[2] for r in rows_of(text)] == ["Alpha"]


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_old_one_line_header_is_upgraded(tmp_path, newline):
    """v0.2.1 wrote `python update_manual_index.py <name>`, which failed in repos without the script."""
    p = build(tmp_path, BASE_DOC, newline=newline)
    new = [h.format(name="MANUAL.md", cmd_name="MANUAL.md") for h in update_manual_index.HEADER]
    old_line = "Rebuild the index with `python update_manual_index.py MANUAL.md` after edits."
    raw = p.read_bytes().decode("utf-8")
    p.write_bytes(raw.replace(newline.join(new[6:8]), old_line, 1).encode("utf-8"))
    assert old_line in p.read_bytes().decode("utf-8")
    update_manual_index.build(p)
    raw = p.read_bytes().decode("utf-8")
    assert "python update_manual_index.py" not in raw and raw.count(START) == 1
    assert raw.count("\n") == raw.count(newline)
    assert_ranges_point_at_headings(raw.replace("\r\n", "\n"))


@pytest.mark.parametrize(
    "name, shown",
    [
        ("MANUAL.md", "MANUAL.md"),
        ("my_doc-2.md", "my_doc-2.md"),
        ("my doc.md", '"my doc.md"'),
        ("a&b.md", '"a&b.md"'),
        ("doc (v2).md", '"doc (v2).md"'),
        ("a{b}c.md", '"a{b}c.md"'),
        ("Мануал.md", '"Мануал.md"'),
    ],
)
def test_rebuild_command_names_the_file_and_quotes_odd_names(tmp_path, name, shown):
    text = text_of(build(tmp_path, BASE_DOC, name=name))
    expected = 'Rebuild the index after edits: `python "<scripts>/update_manual_index.py" ' + shown + "`"
    assert expected in text.splitlines()
    assert "{" not in text.split(START, 1)[1].split(END, 1)[0].replace("a{b}c", "")


# --- markers ------------------------------------------------------------------


@pytest.mark.parametrize(
    "text",
    [
        f"# T\n\n{START}\n## Index\n\n## Alpha\n",  # START without END
        f"# T\n{END}\n## Alpha\n{START}\n",  # END before START
        f"# T\n{START}\n{START}\n{END}\n## A\n",  # two STARTs
        f"# T\n{END}\n## A\n",  # END without START
        f"# T\n{START}\n## A\n```\n{END}\n```\n",  # END only inside a fence
    ],
)
def test_broken_markers_raise_and_leave_file(tmp_path, text):
    p = write(tmp_path / "doc.md", text)
    with pytest.raises(ValueError):
        update_manual_index.build(p)
    assert p.read_text(encoding="utf-8") == text


def test_indented_markers_are_recognised(tmp_path):
    text = text_of(build(tmp_path, f"# T\n  {START}  \n| old |\n{END}\n## A\n"))
    assert text.count(START) == 1 and "| old |" not in text


def test_marker_with_trailing_text_is_not_a_marker(tmp_path):
    p = build(tmp_path, f"# T\n{START} extra\n## A\n")
    assert text_of(p).count(START + " extra") == 1


def test_index_example_inside_fence_is_not_ours(tmp_path):
    text = (
        f"# T\n{START}\nSTALE_INDEX_LINE\n{END}\n\n## A\n> about a\n\n```markdown\n"
        f"{START}\n## Example\n{END}\n```\n\n## B\n> about b\n"
    )
    out = text_of(build(tmp_path, text))
    assert "STALE_INDEX_LINE" not in out and "## Example" in out
    assert out.count("| A | about a |") == 1 and out.count("| B | about b |") == 1


def test_index_example_in_tilde_fence_is_kept_and_real_index_added(tmp_path):
    example = f"~~~\n{START}\nexample\n{END}\n~~~\n"
    out = text_of(build(tmp_path, "# T\n\n## A\n> about a\n" + example))
    assert out.endswith(example)
    assert out.count(START) == 2 and out.index(START) < out.index("## A")


def test_start_marker_inside_fence_does_not_hide_sections(tmp_path):
    out = text_of(build(tmp_path, f"# T\n\n## A\n```\n{START}\n```\n## B\n## C\n"))
    assert "| B |" in out and "| C |" in out


# --- bytes on disk ------------------------------------------------------------


@pytest.mark.parametrize("newline, bom", [("\n", False), ("\r\n", False), ("\n", True)])
def test_endings_and_bom_kept_and_second_build_is_a_noop(tmp_path, newline, bom):
    p = build(tmp_path, BASE_DOC, newline=newline, bom=bom)
    raw = p.read_bytes()
    assert raw.count(b"\n") == raw.count(newline.encode())
    assert raw.startswith(b"\xef\xbb\xbf") == bom and raw.count(b"\xef\xbb\xbf") == int(bom)
    past = 1_000_000_000_000_000_000
    os.utime(p, ns=(past, past))
    update_manual_index.build(p)
    assert p.read_bytes() == raw and p.stat().st_mtime_ns == past


def test_mixed_endings_become_crlf(tmp_path):
    p = tmp_path / "MIX.md"
    p.write_bytes(b"# T\r\n\n## A\n> a\r\ntext\n\n## B\n")
    update_manual_index.build(p)
    raw = p.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")


def test_missing_final_newline_gets_one(tmp_path):
    p = tmp_path / "NN.md"
    p.write_bytes(b"# T\n## A\n> a\nlast line")
    update_manual_index.build(p)
    assert p.read_bytes().endswith(b"last line\n")
    assert_ranges_point_at_headings(text_of(p))


@pytest.mark.parametrize("doc", ["", f"{START}\n{END}\n"])  # empty file; markers and no sections
def test_file_without_sections_gets_index_with_no_rows(tmp_path, doc):
    p = build(tmp_path, doc)
    text = text_of(p)
    assert text.startswith(START) and text.count(END) == 1 and rows_of(text) == []
    before = p.read_bytes()
    update_manual_index.build(p)
    assert p.read_bytes() == before


@pytest.mark.parametrize("sep", [" ", "\x0b", "\x0c"])
def test_unicode_line_separators_in_text_are_preserved(tmp_path, sep):
    p = build(tmp_path, f"# T\n\n## A\n> a\nfirst{sep}second\n")
    assert f"first{sep}second" in p.read_text(encoding="utf-8")


# --- CLI ----------------------------------------------------------------------


@pytest.mark.parametrize("arg", ["MANUAL.md", "docs/Notes.md", "Контекст проекта.md"])
def test_cli_rebuilds_given_file(tmp_path, arg):
    p = write(tmp_path / arg, BASE_DOC)
    proc = run(SCRIPTS / "update_manual_index.py", [arg], cwd=tmp_path)
    assert proc.returncode == 0, proc.stderr
    assert "Index updated: 2 sections" in proc.stdout.decode("utf-8")
    assert [r[2] for r in rows_of(text_of(p))] == ["Alpha", "Beta"]


def test_cli_default_is_manual_in_cwd(tmp_path):
    proc = run(SCRIPTS / "update_manual_index.py", cwd=tmp_path)
    assert proc.returncode != 0 and b"MANUAL.md" in proc.stderr
    p = write(tmp_path / "MANUAL.md", BASE_DOC)
    assert run(SCRIPTS / "update_manual_index.py", cwd=tmp_path).returncode == 0
    assert START in text_of(p)
