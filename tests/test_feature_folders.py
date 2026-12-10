"""Offline edge-case tests for the 'Folders by feature' rules (0.3.0): the subsection in
skills/project-context/SKILL.md, the matching clause in agents/code-reviewer.md, the README changelog
and plugin.json version. Read-only checks on the repo files; the only subprocess is the doc-refs CLI.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import check_doc_refs

ROOT = Path(__file__).resolve().parent.parent
SKILL = ROOT / "skills/project-context/SKILL.md"
REVIEWER = ROOT / "agents/code-reviewer.md"
README = ROOT / "README.md"
PLUGIN = ROOT / ".claude-plugin/plugin.json"
SUB_TITLE = "Folders by feature"
SUB_HEADING = f"### {SUB_TITLE}"
CHANGED_DOCS = ["README.md", "skills/project-context/SKILL.md", "agents/test-writer.md", "agents/code-reviewer.md"]


def read(p):
    return p.read_text(encoding="utf-8")


def headings(text):
    """Return (line_index, level, title) for every markdown heading outside code fences."""
    out, fenced = [], False
    for i, line in enumerate(text.splitlines()):
        if line.startswith("```"):
            fenced = not fenced
            continue
        m = re.match(r"^(#{1,6}) (.+)$", line)
        if m and not fenced:
            out.append((i, len(m.group(1)), m.group(2)))
    return out


def subsection_body(text):
    """Lines between the 'Folders by feature' heading and the next heading of any level."""
    lines = text.splitlines()
    hs = headings(text)
    idx = next(i for i, lvl, t in hs if t == SUB_TITLE and lvl == 3)
    nxt = next((i for i, _, _ in hs if i > idx), len(lines))
    return lines[idx + 1:nxt]


def changelog_entries(text):
    """(version, line) for each '- X.Y.Z:' entry under the '## Changes' heading, in file order."""
    lines = text.splitlines()
    start = next(i for i, _, t in headings(text) if t == "Changes")
    end = next((i for i, lvl, _ in headings(text) if i > start and lvl <= 2), len(lines))
    return [(m.group(1), line) for line in lines[start:end]
            if (m := re.match(r"^- (\d+\.\d+\.\d+): ", line))]


def version_tuple(v):
    return tuple(int(x) for x in v.split("."))


# --- manifest and changelog -------------------------------------------------

def test_manifest_version_matches_newest_changelog_entry():
    version = json.loads(read(PLUGIN))["version"]
    entries = changelog_entries(read(README))
    assert entries, "README has no changelog entries under ## Changes"
    assert entries[0][0] == version


def test_changelog_versions_are_unique_and_newest_first():
    versions = [v for v, _ in changelog_entries(read(README))]
    assert len(versions) == len(set(versions))
    assert versions == sorted(versions, key=version_tuple, reverse=True)


def test_manifest_version_is_newer_than_every_older_entry():
    version = json.loads(read(PLUGIN))["version"]
    older = [v for v, _ in changelog_entries(read(README))[1:]]
    assert older and all(version_tuple(version) > version_tuple(v) for v in older)


def test_changelog_030_entry_is_single_line_and_names_the_rule():
    entry = next(line for v, line in changelog_entries(read(README)) if v == "0.3.0")
    assert "folders by feature" in entry
    assert "no size threshold" in entry
    assert "two or more modules" in entry


def test_manifest_version_is_plain_semver_string():
    version = json.loads(read(PLUGIN))["version"]
    assert re.fullmatch(r"\d+\.\d+\.\d+", version), version


# --- skill: placement of the subsection --------------------------------------

def test_subsection_heading_appears_exactly_once():
    lines = read(SKILL).splitlines()
    assert sum(1 for l in lines if l.strip() == SUB_HEADING) == 1


def test_subsection_sits_under_code_structure_and_before_git_flow():
    hs = headings(read(SKILL))
    titles = [(i, lvl, t) for i, lvl, t in hs]
    code = next(i for i, lvl, t in titles if lvl == 2 and t.startswith("Code structure"))
    sub = next(i for i, lvl, t in titles if lvl == 3 and t == SUB_TITLE)
    git = next(i for i, lvl, t in titles if lvl == 2 and t.startswith("Git flow"))
    assert code < sub < git
    # no other level-2 heading between Code structure and the subsection
    assert not [t for i, lvl, t in titles if code < i < sub and lvl <= 2]


def test_subsection_is_nested_directly_inside_code_structure():
    hs = headings(read(SKILL))
    sub_pos = next(n for n, (_, lvl, t) in enumerate(hs) if lvl == 3 and t == SUB_TITLE)
    parent = max(n for n in range(sub_pos) if hs[n][1] <= 2)
    assert hs[parent][1] == 2 and hs[parent][2].startswith("Code structure")


def test_subsection_is_after_file_headers_subsection():
    titles = [t for _, _, t in headings(read(SKILL))]
    assert titles.index("File headers and map") < titles.index(SUB_TITLE)


def test_subsection_body_is_intro_then_bullets_without_trailing_spaces():
    lines = subsection_body(read(SKILL))
    body = [l for l in lines if l.strip()]
    assert not body[0].startswith("- ")  # intro sentence first, then the rules
    bullets = [l for l in body if l.startswith("- ")]
    assert len(bullets) >= 4
    assert all(l == l.rstrip() for l in lines)


def test_subsection_states_two_module_threshold_like_readme():
    body = "\n".join(subsection_body(read(SKILL)))
    assert "two or more modules" in body
    assert "two or more modules" in read(README)


def test_subsection_keeps_shared_code_and_top_level_rules():
    body = "\n".join(subsection_body(read(SKILL)))
    assert "used by several features" in body
    assert "The top level keeps only" in body


def test_skill_and_reviewer_use_lf_and_utf8_without_bom():
    for p in (SKILL, REVIEWER, README):
        raw = p.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), p
        assert b"\r" not in raw, p


# --- reviewer clause ----------------------------------------------------------

def test_reviewer_refers_to_subsection_by_exact_title():
    text = read(REVIEWER)
    assert f'"{SUB_TITLE}" in the skill' in text
    assert f'"{SUB_TITLE}"' in text
    assert text.count(f'"{SUB_TITLE}"') == 1


def test_reviewer_title_reference_matches_a_skill_heading():
    refs = re.findall(r'"([^"]+)" in the skill', read(REVIEWER))
    heads = {t for _, lvl, t in headings(read(SKILL)) if lvl == 3}
    assert SUB_TITLE in refs
    assert SUB_TITLE in heads  # the quoted title is a real level-3 heading, spelled the same


def test_reviewer_feature_clause_is_minor_and_exempts_flat_layouts():
    text = read(REVIEWER)
    clause = next(l for l in text.splitlines() if SUB_TITLE in l)
    assert "[minor]" in clause
    assert "nor the only module of its feature" in clause
    assert "existing flat layout" in clause and "**Notes**" in clause


def test_reviewer_still_quotes_findings_and_keeps_old_structure_clause():
    text = read(REVIEWER)
    assert "Quote the line that crosses the layer." in text
    assert "Every finding must carry at least one line" in text


def test_reviewer_frontmatter_unchanged_shape():
    text = read(REVIEWER)
    assert text.startswith("---\n")
    front = text.split("\n---\n", 1)[0]
    assert "name:" in front and "description:" in front


# --- doc-refs gate on the repo -----------------------------------------------

def test_check_doc_refs_passes_on_repo_changed_docs():
    res = check_doc_refs.check(CHANGED_DOCS, ROOT)
    assert res["ok"] is True, res.get("missing")
    assert res["checked"] > 0


def test_check_doc_refs_cli_exits_zero_on_repo():
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    scripts = ROOT / "scripts" / "check_doc_refs.py"
    proc = subprocess.run([sys.executable, str(scripts), *CHANGED_DOCS, "--root", str(ROOT)],
                          capture_output=True, timeout=120, env=env, cwd=str(ROOT))
    assert proc.returncode == 0, proc.stdout.decode("utf-8", "replace")
    assert json.loads(proc.stdout.decode("utf-8"))["ok"] is True
