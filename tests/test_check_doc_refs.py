"""Tests for scripts/check_doc_refs.py and doc_ref_check.py: what counts as a reference, where it is looked up,
what is skipped (fences, docrefs:off, .docrefs-ignore, the generated index block) and the CLI contract."""

import json
import os

import pytest

import doc_ref_check
import manual_index
import update_manual_index
from helpers import ROOT, SCRIPTS, git_repo, run, write

START, END = manual_index.START, manual_index.END
BASE_FILES = {
    "app/worker.py": "def run_job():\n    pass\nclass ModelManager:\n    pass\nMAX_RETRY = 3\n",
    "app/jobs/worker.py": "STATE = 'jobs_state.json'\n",
    "README.md": "# readme\n",
}


@pytest.fixture
def repo(tmp_path):
    return git_repo(tmp_path / "repo", BASE_FILES)


def missing(root, text, newline="\n"):
    write(root / "DOC.md", text, newline=newline)
    return doc_ref_check.check(["DOC.md"], root)


def refs(res):
    return [m["ref"] for m in res["missing"]]


def test_tracked_paths_and_bare_names_pass(repo):
    res = missing(repo, "See `app/worker.py`, `README.md` and `worker.py`.\n")
    assert res["ok"] is True and res["checked"] == 3


def test_missing_file_reported_with_line(repo):
    res = missing(repo, "intro\n\nOld: `app/gone.py`\n")
    assert res["missing"] == [{"doc": "DOC.md", "line": 3, "ref": "app/gone.py", "kind": "file"}]
    assert "hint" in res


@pytest.mark.parametrize(
    "ref, ok",
    [
        ("jobs/worker.py", True),  # tail of app/jobs/worker.py on a folder boundary
        ("old/worker.py", False),  # wrong folder: a moved file must be reported
        ("obs/worker.py", False),  # tail not on a folder boundary
        ("x/app/jobs/worker.py", False),  # longer than the tracked path
    ],
)
def test_file_ref_must_match_tracked_path_or_folder_tail(repo, ref, ok):
    res = missing(repo, f"See `{ref}`.\n")
    assert refs(res) == ([] if ok else [ref])


def test_cyrillic_tracked_path_matches(tmp_path):
    root = git_repo(tmp_path / "repo", {"доки/заметки.py": "x = 1\n"})
    (root / "доки/заметки.py").unlink()  # still in the git index: only the tracked-path match can pass it
    assert missing(root, "See `доки/заметки.py`.\n")["ok"] is True


@pytest.mark.parametrize("rel", ["notes/draft.md", "app.env"])  # untracked; gitignored but local
def test_file_on_disk_but_not_tracked_passes(repo, rel):
    write(repo / rel, "x\n")
    assert missing(repo, f"See `{rel}`.\n")["ok"] is True


@pytest.mark.parametrize(
    "code, ref, ok",
    [
        ("STATE = 'jobs_state.json'\n", "jobs_state.json", True),  # bare runtime name
        ("STATE = 'data/state.json'\n", "data/state.json", True),  # runtime path written whole
        ("STATE = os.path.join('data', 'state.json')\n", "data/state.json", True),  # runtime path built from parts
        ("CMD = 'python tools/worker.py'\n", "old/worker.py", False),  # bare name in code must not save a wrong folder
    ],
)
def test_runtime_file_named_in_code(tmp_path, code, ref, ok):
    root = git_repo(tmp_path / "repo", {"app/worker.py": "x = 1\n", "app/run.py": code})
    assert missing(root, f"See `{ref}`.\n")["ok"] is ok


def test_file_name_in_code_matches_whole_name_only(tmp_path):
    write(tmp_path / "code.py", 'OUT = "tax.py"\nERR = "_errors.txt"\n')
    write(tmp_path / "doc.md", "`x.py` and `_errors.txt`\n")
    assert refs(doc_ref_check.check(["doc.md"], tmp_path)) == ["x.py"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("Copy `app.env.example` to start.", [("app.env.example", "file")]),
        ("Call `do_magic_thing` now.", [("do_magic_thing", "ident")]),
        ("Class `TextLLM` and setting `MAX_TIMEOUT`.", [("TextLLM", "ident"), ("MAX_TIMEOUT", "ident")]),
        ("Gone: `refresh_cache()`. Present: `run_job()`.", [("refresh_cache", "ident")]),
        ("Entry `run_job`, limit `MAX_RETRY`, class `ModelManager`.", []),
        ("Запуск: `run_job()` — файл `app/worker.py`.", []),
    ],
)
def test_reference_kinds(repo, text, expected):
    res = missing(repo, text + "\n")
    assert [(m["ref"], m["kind"]) for m in res["missing"]] == expected


def test_relative_windows_path_is_checked(repo):
    assert missing(repo, "Old: `app\\gone.py`\n")["ok"] is False


def test_identifier_must_match_whole_word(tmp_path):
    root = git_repo(tmp_path / "repo", {**BASE_FILES, "app/m.py": "def load_model_fast():\n    pass\n"})
    assert refs(missing(root, "Use `load_model`.\n")) == ["load_model"]


@pytest.mark.parametrize(
    "span",
    [
        "json",
        "Foo",
        "a_b",
        "hello world",
        "C:\\Users\\x\\app.py",
        "C:/x/y.py",
        "https://example.com/a.py",
        "/etc/hosts",
        "~/notes.txt",
        "../x.py",
        "--root",
        "-rf",
        "a b_c.py",
        "key=value_x",
        "$HOME/x_y.py",
    ],
)
def test_plain_words_absolute_and_external_spans_are_skipped(repo, span):
    assert missing(repo, f"Ref: `{span}`\n") == {"ok": True, "checked": 0, "missing": []}


@pytest.mark.parametrize(
    "fenced",
    [
        "```\n`ghost_in_fence`\n`ghost.py`\n```\n",
        "- item\n  ```python\n  `ghost_in_fence`\n  ```\n",
        "~~~\n`ghost_in_fence`\n~~~\n",
    ],
)
def test_fenced_blocks_are_skipped(repo, fenced):
    assert refs(missing(repo, fenced + "after `ghost_after_fence`\n")) == ["ghost_after_fence"]


def test_docrefs_off_region_is_skipped(repo):
    res = missing(repo, "<!-- docrefs:off -->\n`old_gone.py`\n<!-- docrefs:on -->\n`new_gone.py`\n")
    assert [(m["ref"], m["line"]) for m in res["missing"]] == [("new_gone.py", 4)]
    assert refs(missing(repo, "`first_gone_one`\n<!-- docrefs:off -->\n`later_gone_two`\n")) == ["first_gone_one"]


def test_ignore_file_entries_and_comments(repo):
    write(repo / ".docrefs-ignore", "# header comment\n\nexternal_lib_fn   # extractor\nlegacy.py  # old name\n")
    assert refs(missing(repo, "`external_lib_fn` `legacy.py` `other_gone_fn`\n")) == ["other_gone_fn"]
    write(repo / ".docrefs-ignore", "# only comments\n\n")
    assert refs(missing(repo, "`external_lib_fn`\n")) == ["external_lib_fn"]


def test_same_missing_name_on_two_lines_reported_twice(repo):
    assert [m["line"] for m in missing(repo, "`gone_name_x`\n\n`gone_name_x`\n")["missing"]] == [1, 3]


def test_missing_doc_argument_must_not_pass(repo):
    assert doc_ref_check.check(["NOPE.md"], repo)["ok"] is False


def test_non_git_folder_falls_back_to_disk(tmp_path):
    root = tmp_path / "plain"
    for rel, text in BASE_FILES.items():
        write(root / rel, text)
    res = missing(root, "`app/worker.py`, `worker.py`, `jobs_state.json`, `run_job`, `app/gone.py`.\n")
    assert refs(res) == ["app/gone.py"]


def test_non_utf8_doc_still_gives_result(tmp_path):
    root = git_repo(tmp_path / "repo")
    (root / "L.md").write_bytes("`ghost_name_x` \xe9".encode("latin-1"))
    assert refs(doc_ref_check.check(["L.md"], root)) == ["ghost_name_x"]


# --- the generated index block is skipped -------------------------------------


@pytest.mark.parametrize(
    "block, newline",
    [
        (f"{START}\nRebuild with `python update_manual_index.py X.md`.\n`ghost_in_index`\n{END}\n", "\n"),
        (f"{START}\n`ghost_in_index`\n{END}\n", "\r\n"),
        (f"  {START}  \n`ghost_in_index`\n  {END}\n", "\n"),
        (f"{START}\n| 1–5 | Раздел | `ghost_кириллица` |\n{END}\n", "\n"),
    ],
)
def test_generated_index_block_is_skipped_and_not_counted(repo, block, newline):
    res = missing(repo, "# T\n" + block + "## A\n`ghost_after_index`\n", newline=newline)
    assert refs(res) == ["ghost_after_index"] and res["checked"] == 1


def test_real_generated_header_gives_no_reference(tmp_path):
    p = write(tmp_path / "scratch.md", "# T\n\n## A\n> a\n")
    update_manual_index.build(p)
    root = git_repo(tmp_path / "repo", {"app/worker.py": "x = 1\n"})
    assert missing(root, p.read_text(encoding="utf-8"))["ok"] is True
    assert refs(missing(root, "Run `update_manual_index.py` by hand.\n")) == ["update_manual_index.py"]


def test_start_marker_inside_fence_does_not_open_block(repo):
    assert refs(missing(repo, f"# T\n```\n{START}\n```\n## A\n`ghost_after_fence`\n")) == ["ghost_after_fence"]


# --- CLI and the plugin's own docs --------------------------------------------


def test_cli_exit_codes_and_json(repo, tmp_path):
    write(repo / "GOOD.md", "`app/worker.py`\n")
    write(repo / "BAD.md", "`ghost_thing_x`\n")
    good = run(SCRIPTS / "check_doc_refs.py", ["GOOD.md", "--root", str(repo)], cwd=tmp_path)
    bad = run(SCRIPTS / "check_doc_refs.py", ["BAD.md", "--root", str(repo)], cwd=tmp_path)
    assert good.returncode == 0 and json.loads(good.stdout.decode("utf-8"))["ok"] is True
    data = json.loads(bad.stdout.decode("utf-8"))
    assert bad.returncode == 1 and data["missing"][0]["ref"] == "ghost_thing_x" and "hint" in data


def test_plugin_docs_have_no_stale_references():
    docs = [
        "README.md",
        *(p.relative_to(ROOT).as_posix() for p in ROOT.glob("skills/*/SKILL.md")),
        "agents/test-writer.md",
        "agents/code-reviewer.md",
    ]
    proc = run(SCRIPTS / "check_doc_refs.py", [*docs, "--root", str(ROOT)], cwd=ROOT)
    assert proc.returncode == 0, proc.stdout.decode("utf-8")


# --- ./x and ../x: resolved from the doc's folder, exact file only ------------


@pytest.mark.parametrize(
    "doc, span, expected",
    [
        ("docs/DOC.md", "../app/worker.py", []),  # up one folder, then a tracked file
        ("docs/DOC.md", "./guide.md", []),  # same folder (docs/guide.md is tracked)
        ("docs/DOC.md", "..\\app\\worker.py", []),  # Windows separators
        ("docs/DOC.md", ".\\guide.md", []),
        ("docs/DOC.md", "../app/jobs/../worker.py", []),  # normalized before the lookup
        ("docs/DOC.md", "../app/gone.py", ["../app/gone.py"]),  # missing: reported with the original span
        ("docs/DOC.md", "./worker.py", ["./worker.py"]),  # bare name from app/ must not match here (exact only)
        ("docs/DOC.md", "../../x.py", []),  # leaves the repo: skipped, not counted
        ("DOC.md", ".\\app\\worker.py", []),  # root doc, Windows separators
        ("DOC.md", "./app/gone.py", ["./app/gone.py"]),
        ("DOC.md", "./worker.py", ["./worker.py"]),  # worker.py only in app/
        ("DOC.md", "../README.md", []),  # root doc: ../ leaves the repo, skipped
    ],
)
def test_relative_ref_resolved_from_doc_folder(tmp_path, doc, span, expected):
    root = git_repo(tmp_path / "repo", {**BASE_FILES, "docs/guide.md": "# guide\n"})
    write(root / doc, f"Ref: `{span}`\n")
    res = doc_ref_check.check([doc], root)
    assert refs(res) == expected
    assert res["ok"] is (not expected)
    if span == "../../x.py":
        assert res["checked"] == 0


# --- disk check matches letter case of every part ------------------------------


@pytest.mark.parametrize(
    "doc, span, ok",
    [
        ("DOC.md", "notes/draft.md", True),  # right case, untracked on disk
        ("DOC.md", "Notes/Draft.md", False),  # wrong case of an untracked file
        ("DOC.md", "NOTES/draft.md", False),
        ("DOC.md", "./notes/draft.md", True),
        ("DOC.md", "./Notes/Draft.md", False),
        ("docs/DOC.md", "../notes/draft.md", True),
        ("docs/DOC.md", "../Notes/Draft.md", False),
        ("docs/DOC.md", "./guide.md", True),  # right case, tracked
        ("docs/DOC.md", "./GUIDE.md", False),  # wrong case of a tracked file
    ],
)
def test_disk_check_matches_letter_case(tmp_path, doc, span, ok):
    root = git_repo(tmp_path / "repo", {**BASE_FILES, "docs/guide.md": "# guide\n"})
    write(root / "notes" / "draft.md", "untracked draft\n")  # on disk only, never git-added
    write(root / doc, f"Ref: `{span}`\n")
    res = doc_ref_check.check([doc], root)
    assert refs(res) == ([] if ok else [span])
    assert res["ok"] is ok


@pytest.mark.parametrize(
    "ref, ok",
    [
        ("./my_data", True),  # existing folder with "_": a path, not an identifier
        ("./my_data/", True),
        ("./gone_data", False),
        ("./ignored_gone.py", True),  # listed in .docrefs-ignore as written
    ],
)
def test_relative_folders_and_ignore(repo, ref, ok):
    (repo / "my_data").mkdir()
    write(repo / ".docrefs-ignore", "./ignored_gone.py\n")
    assert missing(repo, f"See `{ref}`.\n")["ok"] is ok


def test_disk_names_compared_in_nfc(repo):
    import unicodedata

    nfd = unicodedata.normalize("NFD", "café.md")
    (repo / nfd).write_text("x\n", encoding="utf-8")  # macOS may store names decomposed
    assert missing(repo, f"See `{unicodedata.normalize('NFC', 'café.md')}`.\n")["ok"] is True


def test_broken_symlink_is_reported(repo):
    try:
        os.symlink(repo / "nowhere.md", repo / "link.md")
    except (OSError, NotImplementedError):
        pytest.skip("symlinks need privileges on this system")
    assert refs(missing(repo, "See `./link.md`.\n")) == ["./link.md"]
