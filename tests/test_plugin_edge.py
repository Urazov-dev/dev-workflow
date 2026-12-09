"""Edge-case tests for the plugin hooks and doc tools: reindex_hook.py, session_context.py,
update_manual_index.py (line endings, no-op writes, CLI default) and check_doc_refs.py (generated index block).

Everything runs on tmp_path; no network, no real MANUAL.md is touched. Complements test_plugin.py / test_doc_tools.py.
"""
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

import check_doc_refs
import reindex_hook
import session_context
import update_manual_index

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "hooks" / "reindex_hook.py"
SCRIPTS = ROOT / "scripts"
START, END = update_manual_index.START, update_manual_index.END
DOC = "# T\n\n## A\n> about a\ntext\n\n## B\n> about b\n"


def write_bytes(p, data):
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


def write(p, text, newline="\n"):
    return write_bytes(p, text.replace("\n", newline).encode("utf-8"))


def run_hook(payload):
    """Call the hook in-process with a JSON payload given as a string or an object."""
    raw = payload if isinstance(payload, str) else json.dumps(payload)
    return reindex_hook.main(io.StringIO(raw))


def hook_cli(stdin_bytes, cwd):
    """Run hooks/reindex_hook.py as the plugin does (stdin JSON, no arguments)."""
    return subprocess.run([sys.executable, str(HOOK)], input=stdin_bytes, cwd=str(cwd),
                          capture_output=True, timeout=60)


# ---------------------------------------------------------------------------
# reindex_hook.py: bad or unusual stdin / payloads must never fail
# ---------------------------------------------------------------------------

def test_hook_empty_string_stdin_exits_zero(tmp_path):
    p = write(tmp_path / "M.md", DOC)
    update_manual_index.build(p)
    before = p.read_bytes()
    assert run_hook("") == 0
    assert p.read_bytes() == before


def test_hook_empty_stdin_subprocess_exits_zero(tmp_path):
    proc = hook_cli(b"", tmp_path)
    assert proc.returncode == 0, proc.stderr


def test_hook_invalid_utf8_stdin_subprocess_exits_zero(tmp_path):
    proc = hook_cli(b"\xff\xfe{\x00", tmp_path)
    assert proc.returncode == 0, proc.stderr


@pytest.mark.parametrize("payload", [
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
])
def test_hook_odd_payload_shapes_exit_zero_and_leave_file(tmp_path, payload):
    p = write(tmp_path / "M.md", DOC)
    update_manual_index.build(p)
    before = p.read_bytes()
    assert run_hook(payload) == 0
    assert p.read_bytes() == before


def test_hook_directory_named_like_md_is_ignored(tmp_path):
    d = tmp_path / "folder.md"
    d.mkdir()
    assert run_hook({"tool_input": {"file_path": str(d)}}) == 0


def test_hook_uppercase_md_extension_is_rebuilt(tmp_path):
    p = write(tmp_path / "CONTEXT.MD", DOC)
    update_manual_index.build(p)
    p.write_bytes(p.read_bytes().replace(b"## A\n", b"## A\nedited\n"))
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert "| B |" in p.read_text(encoding="utf-8")
    assert "| Lines | Section | About |" in p.read_text(encoding="utf-8")


def test_hook_relative_path_is_resolved_from_cwd(tmp_path, monkeypatch):
    p = write(tmp_path / "docs" / "M.md", DOC)
    update_manual_index.build(p)
    p.write_bytes(p.read_bytes().replace(b"## B\n", b"## B\nadded\n"))
    monkeypatch.chdir(tmp_path)
    assert run_hook({"tool_input": {"file_path": "docs/M.md"}}) == 0
    row_b = next(l for l in p.read_text(encoding="utf-8").splitlines() if "| B |" in l)
    start = int(row_b.split("|")[1].split("–")[0])
    assert p.read_text(encoding="utf-8").splitlines()[start - 1] == "## B"


def test_hook_relative_path_cli_from_other_cwd_is_noop_not_error(tmp_path):
    """A relative path that does not exist in the hook's cwd is skipped quietly."""
    p = write(tmp_path / "M.md", DOC)
    update_manual_index.build(p)
    before = p.read_bytes()
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    proc = hook_cli(json.dumps({"tool_input": {"file_path": "M.md"}}).encode("utf-8"), cwd=elsewhere)
    assert proc.returncode == 0, proc.stderr
    assert p.read_bytes() == before


def test_hook_empty_md_file_is_untouched(tmp_path):
    p = write_bytes(tmp_path / "E.md", b"")
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_bytes() == b""


def test_hook_non_utf8_md_with_markers_is_left_unchanged(tmp_path, capsys):
    raw = b"# T\n\xff\xfe latin1 \xe9\n" + START.encode() + b"\n" + END.encode() + b"\n"
    p = write_bytes(tmp_path / "L.md", raw)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_bytes() == raw
    assert "dev-workflow reindex" in capsys.readouterr().err


def test_hook_end_marker_inside_fence_is_reported_and_file_kept(tmp_path, capsys):
    """START outside a fence, END only inside one: the block is broken, so the file must stay as it is."""
    text = "# T\n" + START + "\n## A\n```\n" + END + "\n```\n"
    p = write(tmp_path / "BROKEN.md", text)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_text(encoding="utf-8") == text
    assert "expected one" in capsys.readouterr().err


def test_hook_file_with_only_markers_gets_empty_index(tmp_path):
    p = write(tmp_path / "ONLY.md", START + "\n" + END + "\n")
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    text = p.read_text(encoding="utf-8")
    assert text.count(START) == 1 and text.count(END) == 1
    assert "| Lines | Section | About |" in text
    assert "| B |" not in text


def test_hook_second_run_does_not_touch_mtime(tmp_path):
    p = write(tmp_path / "M.md", DOC)
    update_manual_index.build(p)
    old = time.time() - 1000
    os.utime(p, (old, old))
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.stat().st_mtime == old


def test_hook_long_title_and_summary_do_not_break_rebuild(tmp_path):
    long = "x" * 20000
    text = f"# T\n\n## {long}\n> {long}\ntext\n\n## B\n"
    p = write(tmp_path / "LONG.md", text)
    update_manual_index.build(p)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_text(encoding="utf-8").count(START) == 1


def test_hook_bom_file_with_index_after_title_is_rebuilt(tmp_path):
    p = write_bytes(tmp_path / "BOM.md", b"\xef\xbb\xbf" + DOC.encode("utf-8"))
    update_manual_index.build(p)
    p.write_bytes(p.read_bytes().replace(b"## A\n", b"## A\nedited\n"))
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert "| B |" in p.read_text(encoding="utf-8")


def test_hook_bom_file_with_index_on_first_line_is_rebuilt(tmp_path):
    text = START + "\n" + END + "\n## A\n> a\ntext\n"
    p = write_bytes(tmp_path / "BOM1.md", b"\xef\xbb\xbf" + text.encode("utf-8"))
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert "| A | a |" in p.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# session_context.py: output shape
# ---------------------------------------------------------------------------

def test_session_context_stdout_is_one_json_line(capsys):
    session_context.main(["SessionStart"])
    out = capsys.readouterr().out
    assert out.endswith("\n") and out.count("\n") == 1
    json.loads(out)


def test_session_context_quotes_folder_with_spaces_and_cyrillic(tmp_path, monkeypatch, capsys):
    folder = tmp_path / "мои scripts"
    folder.mkdir()
    monkeypatch.setattr(session_context, "SCRIPTS", folder)
    session_context.main(["SessionStart"])
    out = capsys.readouterr().out
    ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
    assert f'python "{folder.as_posix()}/update_manual_index.py"' in ctx
    assert "\\" not in ctx.split("scripts folder is ")[1].split(". ")[0]
    assert out.isascii()  # json.dumps escapes Cyrillic, so the output is safe for any console codepage


def test_session_context_subprocess_subagent_start(tmp_path):
    proc = subprocess.run([sys.executable, str(ROOT / "hooks" / "session_context.py"), "SubagentStart"],
                          cwd=str(tmp_path), input=b"", capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    data = json.loads(proc.stdout.decode("utf-8"))["hookSpecificOutput"]
    assert data["hookEventName"] == "SubagentStart"


# ---------------------------------------------------------------------------
# update_manual_index.py: line endings, empty and odd files, CLI
# ---------------------------------------------------------------------------

def test_mi_crlf_up_to_date_file_is_not_rewritten(tmp_path):
    p = write(tmp_path / "W.md", DOC, newline="\r\n")
    update_manual_index.build(p)
    old = time.time() - 1000
    os.utime(p, (old, old))
    before = p.read_bytes()
    update_manual_index.build(p)
    assert p.read_bytes() == before
    assert p.stat().st_mtime == old


def test_mi_mixed_endings_become_single_crlf_style(tmp_path):
    """Characterization: one CRLF anywhere makes the whole file CRLF (no bare LF is left)."""
    p = write_bytes(tmp_path / "MIX.md", b"# T\r\n\n## A\n> a\r\ntext\n\n## B\n")
    update_manual_index.build(p)
    raw = p.read_bytes()
    assert raw.count(b"\r\n") == raw.count(b"\n")


def test_mi_missing_final_newline_gets_one(tmp_path):
    p = write_bytes(tmp_path / "NN.md", b"# T\n## A\n> a\nlast line")
    update_manual_index.build(p)
    raw = p.read_bytes()
    assert raw.endswith(b"last line\n")
    lines = raw.decode("utf-8").splitlines()
    row = next(l for l in lines if "| A |" in l)
    assert lines[int(row.split("|")[1].split("–")[0]) - 1] == "## A"


def test_mi_empty_file_gets_index_with_no_rows(tmp_path):
    p = write_bytes(tmp_path / "EMPTY.md", b"")
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert text.startswith(START) and text.count(END) == 1
    assert "| Lines | Section | About |" in text
    before = p.read_bytes()
    update_manual_index.build(p)
    assert p.read_bytes() == before


def test_mi_indented_markers_are_recognised(tmp_path):
    text = "# T\n  " + START + "  \n| old |\n" + END + "\n## A\n"
    p = write(tmp_path / "IND.md", text)
    update_manual_index.build(p)
    body = p.read_text(encoding="utf-8")
    assert body.count(START) == 1 and body.count(END) == 1
    assert "| old |" not in body


def test_mi_very_long_summary_and_title_keep_rows_valid(tmp_path):
    long = "ж" * 5000 + " | pipe"
    p = write(tmp_path / "LONG.md", f"# T\n\n## {long[:200]}\n> {long}\n\n## B\n")
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert "\\|" in text  # the pipe inside the summary is escaped
    assert text.count("\n| ") >= 2


def test_mi_cli_missing_default_manual_fails_clearly(tmp_path):
    proc = subprocess.run([sys.executable, str(SCRIPTS / "update_manual_index.py")], cwd=str(tmp_path),
                          capture_output=True, timeout=60)
    assert proc.returncode != 0
    assert b"MANUAL.md" in proc.stderr


def test_mi_cli_relative_path_argument_from_cwd(tmp_path):
    p = write(tmp_path / "docs" / "Notes.md", DOC)
    proc = subprocess.run([sys.executable, str(SCRIPTS / "update_manual_index.py"), "docs/Notes.md"],
                          cwd=str(tmp_path), capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert START in p.read_text(encoding="utf-8")


def test_mi_cli_cyrillic_file_name(tmp_path):
    p = write(tmp_path / "Контекст проекта.md", DOC)
    proc = subprocess.run([sys.executable, str(SCRIPTS / "update_manual_index.py"), str(p)],
                          cwd=str(tmp_path), capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert "| B |" in p.read_text(encoding="utf-8")


def test_mi_marker_with_trailing_text_is_not_a_marker(tmp_path):
    """Only a line that is exactly the marker (after strip) counts; a longer line does not start a block."""
    p = write(tmp_path / "TXT.md", "# T\n" + START + " extra\n## A\n")
    update_manual_index.build(p)  # no ValueError: nothing counted as a marker
    assert p.read_text(encoding="utf-8").count(START + " extra") == 1


@pytest.mark.parametrize("sep", [" ", "\x0b", "\x0c"])
def test_mi_unicode_line_separators_in_text_are_preserved(tmp_path, sep):
    text = f"# T\n\n## A\n> a\nfirst{sep}second\n"
    p = write(tmp_path / "SEP.md", text)
    update_manual_index.build(p)
    assert f"first{sep}second" in p.read_text(encoding="utf-8")


def test_mi_bom_file_keeps_bom_at_start(tmp_path):
    p = write_bytes(tmp_path / "BOM.md", b"\xef\xbb\xbf" + DOC.encode("utf-8"))
    update_manual_index.build(p)
    assert p.read_bytes().startswith(b"\xef\xbb\xbf")


def test_mi_bom_file_index_is_not_duplicated(tmp_path):
    p = write_bytes(tmp_path / "BOM2.md", b"\xef\xbb\xbf" + DOC.encode("utf-8"))
    update_manual_index.build(p)
    update_manual_index.build(p)
    assert p.read_text(encoding="utf-8").count(START) == 1


def test_mi_index_example_in_tilde_fence_is_not_ours(tmp_path):
    text = DOC + "~~~\n" + START + "\nexample\n" + END + "\n~~~\n"
    p = write(tmp_path / "TILDE.md", text)
    update_manual_index.build(p)
    out = p.read_text(encoding="utf-8")
    # the fenced example stays as it was; a real index is added at the top instead of replacing it
    assert out.endswith("~~~\n" + START + "\nexample\n" + END + "\n~~~\n")
    assert out.count(START) == 2 and out.index(START) < out.index("## A")


def test_mi_heading_inside_tilde_fence_is_not_a_section(tmp_path):
    p = write(tmp_path / "TH.md", "# T\n\n## A\n~~~\n## fake\n~~~\n")
    update_manual_index.build(p)
    assert "| fake |" not in p.read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# check_doc_refs.py: generated index block (outside fences only)
# ---------------------------------------------------------------------------

def git_repo(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def test_dr_start_marker_inside_fence_does_not_open_block(tmp_path):
    repo = git_repo(tmp_path / "r")
    text = f"# T\n```\n{START}\n```\n## A\n`ghost_after_fence`\n"
    write(repo / "X.md", text)
    res = check_doc_refs.check(["X.md"], repo)
    assert [m["ref"] for m in res["missing"]] == ["ghost_after_fence"]


def test_dr_index_block_with_crlf_is_skipped(tmp_path):
    repo = git_repo(tmp_path / "r")
    text = f"# T\n{START}\n`ghost_in_crlf_index`\n{END}\n## A\n`ghost_after_crlf`\n"
    write(repo / "X.md", text, newline="\r\n")
    res = check_doc_refs.check(["X.md"], repo)
    assert [m["ref"] for m in res["missing"]] == ["ghost_after_crlf"]


def test_dr_indented_index_markers_are_skipped(tmp_path):
    repo = git_repo(tmp_path / "r")
    text = f"# T\n  {START}  \n`ghost_indented`\n  {END}\n`ghost_after_indented`\n"
    write(repo / "X.md", text)
    res = check_doc_refs.check(["X.md"], repo)
    assert [m["ref"] for m in res["missing"]] == ["ghost_after_indented"]


def test_dr_cyrillic_text_in_index_block_is_skipped(tmp_path):
    repo = git_repo(tmp_path / "r")
    text = f"# T\n{START}\n| 1–5 | Раздел | `ghost_кириллица` |\n{END}\n"
    write(repo / "X.md", text)
    res = check_doc_refs.check(["X.md"], repo)
    assert res["missing"] == [] and res["checked"] == 0


def test_dr_refs_only_inside_index_block_are_not_counted(tmp_path):
    """The skipped block must not count toward 'checked' either."""
    repo = git_repo(tmp_path / "r")
    text = f"# T\n{START}\n`alpha_one` `beta_two`\n{END}\n"
    write(repo / "X.md", text)
    res = check_doc_refs.check(["X.md"], repo)
    assert res["checked"] == 0 and res["ok"] is True
