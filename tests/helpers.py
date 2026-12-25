"""Shared test helpers: write files with a chosen line ending, run a plugin script or hook as a subprocess,
make a throwaway git repo, parse index rows, build the folders of the subagent guard tests. Test code only;
imported by the test modules."""

import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
HOOKS = ROOT / "hooks"
ROW = re.compile(r"^\| (\d+)–(\d+) \| (.*?) \| (.*) \|$")


def write(path, text, newline="\n", bom=False):
    """Write UTF-8 text (optionally CRLF and/or with a BOM), creating parent folders."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + text.replace("\n", newline).encode("utf-8"))
    return path


def run(path, args=(), cwd=None, stdin=None, env=None):
    """Run a Python file as a subprocess; returns CompletedProcess with bytes stdout / stderr."""
    return subprocess.run(
        [sys.executable, str(path), *args],
        cwd=str(cwd) if cwd else None,
        input=stdin,
        capture_output=True,
        timeout=60,
        env=env,
    )


def git_repo(root, files=None):
    """Create a git repo at root with the given files staged (tracked)."""
    root = Path(root)
    for rel, text in (files or {}).items():
        write(root / rel, text)
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
    return root


def rows_of(text):
    """(start, end, title, about) for every index row."""
    return [m.groups() for m in (ROW.match(l) for l in text.splitlines()) if m]


def assert_ranges_point_at_headings(text):
    """Every row starts on its heading and ends right before the next heading (or at the file end)."""
    lines = text.splitlines()
    rows = rows_of(text)
    assert rows, "no index rows"
    heads, fenced = [], False
    for i, l in enumerate(lines):
        if l.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        elif not fenced and l.startswith("## ") and l != "## Index":
            heads.append(i + 1)
    assert len(rows) == len(heads), "every heading outside a fence has one row"
    for start, end, title, _ in rows:
        s, e = int(start), int(end)
        assert re.fullmatch(r"##\s+(.*?)\s*", lines[s - 1]).group(1) == title
        after = [h for h in heads if h > s]
        assert e == (after[0] - 1 if after else len(lines))


# ---- subagent guard (hooks/guard_*.py): folders and policy shared by its test modules ----

PROTECTED = ("app.env", "D:/Data")
PORTS = (8080,)
COMMANDS = (r"app_service\.ps1\W+(start|stop|restart|log)",)
NO_ENV = ("APP_ENV_FILE",)


@dataclass(frozen=True)
class World:
    """Folders of a guard test, all under one temp root: two guarded projects, a folder outside them, the session
    scratchpad (shared) with an agent's own folder inside it, the plugin folder, and the guard policy and log files."""

    project: Path
    other: Path
    outside: Path
    shared: Path
    own: Path
    plugin: Path
    policy_file: Path
    log_file: Path


def make_git_folder(path):
    """A folder that counts as a git working tree: a `.git` folder, no git process."""
    (Path(path) / ".git").mkdir(parents=True, exist_ok=True)
    return Path(path)


def make_worktree(folder, main):
    """A folder that counts as a worktree of the repository at `main`: its `.git` file names the main folder."""
    folder, main = Path(folder), Path(main)
    make_git_folder(main)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / ".git").write_text(f"gitdir: {main.as_posix()}/.git/worktrees/x\n", encoding="utf-8")
    return folder


def make_world(root):
    root = Path(root)
    shared = root / "scratchpad"
    world = World(
        project=make_git_folder(root / "app"),
        other=make_git_folder(root / "other"),
        outside=root / "outside",
        shared=shared,
        own=shared / "agents" / "a1",
        plugin=root / "plugin",
        policy_file=root / "guard" / "policy.json",
        log_file=root / "guard" / "log.jsonl",
    )
    world.outside.mkdir(parents=True, exist_ok=True)
    world.own.mkdir(parents=True, exist_ok=True)
    (world.plugin / "scripts").mkdir(parents=True, exist_ok=True)
    return world


def policy_json(world, **extra):
    """The guard file for the world: both projects guarded, the shared lists from the module constants."""
    data = {
        "projects": {str(world.project): {}, str(world.other): {}},
        "protected": list(PROTECTED),
        "ports": list(PORTS),
        "commands": list(COMMANDS),
        "no_env_files": list(NO_ENV),
    }
    data.update(extra)
    return data


def write_policy(world, data):
    """Write the guard file as JSON (a string is written as it is, for broken files)."""
    text = data if isinstance(data, str) else json.dumps(data)
    return write(world.policy_file, text)


def policy_for_project(world):
    """A Policy object for the project of the world, as the rules module takes it."""
    from guard_policy import Policy

    return Policy(
        str(world.project),
        protected=PROTECTED,
        ports=PORTS,
        commands=COMMANDS,
        no_env_files=NO_ENV,
        others=(str(world.other),),
    )


def scene_for(world, cwd=None, policy=None):
    from guard_rules import Scene

    return Scene(
        policy or policy_for_project(world),
        str(world.own),
        str(world.shared),
        str(cwd or world.project),
        str(world.plugin),
        {},
    )
