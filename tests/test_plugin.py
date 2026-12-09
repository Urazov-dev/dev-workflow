"""Offline tests for the plugin's own parts: manifests, hooks (session_context.py, reindex_hook.py)
and the update_manual_index.py / check_doc_refs.py behaviour the hooks rely on."""
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import check_doc_refs
import reindex_hook
import session_context
import update_manual_index

ROOT = Path(__file__).resolve().parent.parent
START, END = update_manual_index.START, update_manual_index.END
DOC = "# T\n\n## A\n> about a\ntext\n\n## B\n> about b\n"


def write(p, text, newline="\n"):
    p.write_bytes(text.replace("\n", newline).encode("utf-8"))
    return p


# --- manifests -------------------------------------------------------------

def test_manifests_are_valid_json_and_name_the_plugin():
    plugin = json.loads((ROOT / ".claude-plugin/plugin.json").read_text(encoding="utf-8"))
    market = json.loads((ROOT / ".claude-plugin/marketplace.json").read_text(encoding="utf-8"))
    assert plugin["name"] == "dev-workflow"
    assert [p["name"] for p in market["plugins"]] == ["dev-workflow"]
    assert market["plugins"][0]["source"] == "./"


def test_hooks_json_points_to_existing_files():
    hooks = json.loads((ROOT / "hooks/hooks.json").read_text(encoding="utf-8"))["hooks"]
    commands = [h["command"] for ev in hooks.values() for grp in ev for h in grp["hooks"]]
    assert commands
    for c in commands:
        rel = c.split("${CLAUDE_PLUGIN_ROOT}/")[1].split('"')[0]
        assert (ROOT / rel).is_file(), rel


def test_agents_and_skill_have_frontmatter():
    for rel in ("agents/test-writer.md", "agents/code-reviewer.md", "skills/project-context/SKILL.md"):
        text = (ROOT / rel).read_text(encoding="utf-8")
        assert text.startswith("---\n") and "\nname: " in text and "\ndescription: " in text, rel


# --- session_context.py ------------------------------------------------------

def test_session_context_names_existing_scripts_folder(capsys):
    assert session_context.main(["SubagentStart"]) == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["hookEventName"] == "SubagentStart"
    folder = out["additionalContext"].split("scripts folder is ")[1].split(". ")[0]
    for name in ("update_manual_index.py", "check_doc_refs.py", "verify_quotes.py"):
        assert (Path(folder) / name).is_file()


def test_session_context_defaults_to_session_start(capsys):
    session_context.main([])
    assert json.loads(capsys.readouterr().out)["hookSpecificOutput"]["hookEventName"] == "SessionStart"


# --- reindex_hook.py ---------------------------------------------------------

def run_hook(payload):
    return reindex_hook.main(io.StringIO(json.dumps(payload)))


def test_hook_rebuilds_index_of_md_with_markers(tmp_path):
    p = write(tmp_path / "CTX.md", DOC)
    update_manual_index.build(p)
    p.write_text(p.read_text(encoding="utf-8").replace("## A\n", "## A\nnew line\n"), encoding="utf-8")
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    lines = p.read_text(encoding="utf-8").splitlines()
    row_b = next(l for l in lines if l.startswith("| ") and "| B |" in l)
    start = int(row_b.split("|")[1].split("–")[0])
    assert lines[start - 1] == "## B"


def test_hook_leaves_md_without_markers_alone(tmp_path):
    p = write(tmp_path / "NOTES.md", DOC)
    run_hook({"tool_input": {"file_path": str(p)}})
    assert p.read_text(encoding="utf-8") == DOC


def test_hook_ignores_markers_inside_code_fence(tmp_path):
    text = DOC + "```\n" + START + "\n" + END + "\n```\n"
    p = write(tmp_path / "MANUAL.md", text)
    run_hook({"tool_input": {"file_path": str(p)}})
    assert p.read_text(encoding="utf-8") == text


def test_hook_ignores_other_files_and_bad_input(tmp_path):
    py = write(tmp_path / "x.py", START + "\n")
    assert run_hook({"tool_input": {"file_path": str(py)}}) == 0
    assert py.read_text(encoding="utf-8") == START + "\n"
    assert run_hook({"tool_input": {"file_path": str(tmp_path / "missing.md")}}) == 0
    assert run_hook({}) == 0
    assert reindex_hook.main(io.StringIO("not json")) == 0


def test_hook_survives_broken_markers(tmp_path, capsys):
    text = "# T\n" + START + "\n" + START + "\n" + END + "\n## A\n"
    p = write(tmp_path / "BAD.md", text)
    assert run_hook({"tool_input": {"file_path": str(p)}}) == 0
    assert p.read_text(encoding="utf-8") == text
    assert "dev-workflow reindex" in capsys.readouterr().err


def test_hook_cli_reads_utf8_stdin_with_cyrillic_path(tmp_path):
    p = write(tmp_path / "Контекст.md", DOC)
    update_manual_index.build(p)
    p.write_text(p.read_text(encoding="utf-8") + "\n## C\n> about c\n", encoding="utf-8")
    payload = json.dumps({"tool_input": {"file_path": str(p)}}, ensure_ascii=False).encode("utf-8")
    proc = subprocess.run([sys.executable, str(ROOT / "hooks/reindex_hook.py")], input=payload,
                          capture_output=True, timeout=60, env={**os.environ, "PYTHONIOENCODING": "cp1252"})
    assert proc.returncode == 0, proc.stderr
    assert "| C | about c |" in p.read_text(encoding="utf-8")


# --- update_manual_index.py: line endings, no-op, default path ----------------

def test_index_keeps_crlf(tmp_path):
    p = write(tmp_path / "W.md", DOC, newline="\r\n")
    update_manual_index.build(p)
    raw = p.read_bytes()
    assert b"\r\n" in raw and b"\n" not in raw.replace(b"\r\n", b"")


def test_index_keeps_lf(tmp_path):
    p = write(tmp_path / "U.md", DOC)
    update_manual_index.build(p)
    assert b"\r" not in p.read_bytes()


def test_index_up_to_date_file_is_not_rewritten(tmp_path):
    p = write(tmp_path / "S.md", DOC)
    update_manual_index.build(p)
    old = time.time() - 1000
    os.utime(p, (old, old))
    update_manual_index.build(p)
    assert p.stat().st_mtime == old


def test_index_cli_default_is_manual_in_cwd(tmp_path):
    p = write(tmp_path / "MANUAL.md", DOC)
    proc = subprocess.run([sys.executable, str(ROOT / "scripts/update_manual_index.py")], cwd=tmp_path,
                          capture_output=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert START in p.read_text(encoding="utf-8")


# --- check_doc_refs.py: generated index block is skipped ---------------------

def test_doc_refs_skip_generated_index_block(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    text = (f"# T\n{START}\nRebuild with `python update_manual_index.py X.md`.\n`ghost_in_index`\n{END}\n"
            "## A\n`ghost_after_index`\n")
    write(tmp_path / "X.md", text)
    res = check_doc_refs.check(["X.md"], tmp_path)
    assert [m["ref"] for m in res["missing"]] == ["ghost_after_index"]


# --- fixes from the code review ----------------------------------------------

def test_index_start_marker_inside_fence_does_not_hide_sections(tmp_path):
    p = write(tmp_path / "F.md", "# T\n\n## A\n```\n" + START + "\n```\n## B\n## C\n")
    update_manual_index.build(p)
    text = p.read_text(encoding="utf-8")
    assert "| B |" in text and "| C |" in text


def test_index_heading_with_extra_spaces_is_indexed(tmp_path):
    p = write(tmp_path / "S2.md", "# T\n\n##  Spaced\n> s\n")
    update_manual_index.build(p)
    assert "| Spaced | s |" in p.read_text(encoding="utf-8")


def test_doc_refs_non_utf8_doc_gives_json(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / "L.md").write_bytes("`ghost_name_x` \xe9".encode("latin-1"))
    res = check_doc_refs.check(["L.md"], tmp_path)
    assert [m["ref"] for m in res["missing"]] == ["ghost_name_x"]


def test_hook_with_broken_scripts_folder_exits_0(tmp_path):
    (tmp_path / "hooks").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "update_manual_index.py").write_text("raise ImportError('broken')\n", encoding="utf-8")
    hook = tmp_path / "hooks" / "reindex_hook.py"
    hook.write_bytes((ROOT / "hooks" / "reindex_hook.py").read_bytes())
    proc = subprocess.run([sys.executable, str(hook)], input=b'{"tool_input": {"file_path": "x.md"}}',
                          capture_output=True, timeout=60)
    assert proc.returncode == 0
    assert b"dev-workflow reindex" in proc.stderr
