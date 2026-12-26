"""
What subagents may not touch on this machine: reads ~/.claude/dev-workflow-guard.json (DEV_WORKFLOW_GUARD overrides
the path) and finds the part for a project. Paths and ports of a machine stay in that file, never in a repository.
Layer: config, plus the adapter that finds the main folder of a git working tree by reading `.git` (no git process).
Exports: Policy, load(path), config_path(), policy_for(config, folders), project_of(path), in_worktree(path),
on_main(path).
File: {"projects": {"C:/Projects/app": {}}, "protected": ["app.env", "D:/Data"], "ports": [8080],
"commands": ["app_service\\.ps1 (stop|restart)"], "no_env_files": ["APP_ENV_FILE"],
"watch": ["C:/Projects"]}; a project may add to each list.
Breaks easily: no file means no guard, but a broken file must raise, or a typing error would switch the guard off.
"""

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path

LISTS = ("protected", "ports", "commands", "no_env_files", "watch")


@dataclass(frozen=True)
class Policy:
    project: str  # the main folder of the repository
    protected: tuple[str, ...] = ()  # a path, or a bare file name that is protected everywhere
    ports: tuple[int, ...] = ()
    commands: tuple[str, ...] = ()  # regular expressions
    no_env_files: tuple[str, ...] = ()  # variables that name a file with keys
    watch: tuple[str, ...] = ()  # repositories, or folders of them, looked at before and after a subagent
    others: tuple[str, ...] = ()  # the other guarded projects: only their separate worktrees may be changed


def config_path():
    override = os.environ.get("DEV_WORKFLOW_GUARD")
    return Path(override) if override else Path.home() / ".claude" / "dev-workflow-guard.json"


def load(path):
    """The checked config; None without a file. Raises ValueError for a file that cannot be used."""
    if not Path(path).is_file():
        return None
    config = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(config, dict) or not isinstance(config.get("projects"), dict):
        raise ValueError('"projects" must be an object')
    for part in (config, *config["projects"].values()):
        for name in LISTS:
            kind = int if name == "ports" else str
            values = part.get(name, []) if isinstance(part, dict) else None
            if not isinstance(values, list) or not all(type(v) is kind and v for v in values):
                raise ValueError(f'"{name}" must be a list of {kind.__name__} values')
        for expression in part.get("commands", []):
            try:
                re.compile(expression)
            except re.error as error:
                raise ValueError(f'"commands" has a broken expression: {error}') from error
    return config


def same(path):
    return os.path.normcase(os.path.realpath(path))


def project_of(path):
    """The main folder of the repository a path lies in, also from a worktree; None outside of one."""
    folder = Path(os.path.realpath(path))
    for place in (folder, *folder.parents):
        mark = place / ".git"
        if mark.is_dir():
            return str(place)
        if mark.is_file():
            found = re.match(r"gitdir:\s*(.+?)[\\/]\.git[\\/]worktrees[\\/]", mark.read_text(encoding="utf-8"))
            return os.path.realpath(found[1]) if found else str(place)
    return None


def in_worktree(path):
    """Whether a path lies in a separate worktree, also one inside the main folder (`.claude/worktrees/x`)."""
    folder = Path(os.path.realpath(path))
    mark = next((place / ".git" for place in (folder, *folder.parents) if (place / ".git").exists()), None)
    return bool(mark) and mark.is_file() and "worktrees" in mark.read_text(encoding="utf-8")


def on_main(path):
    """Whether the working tree of a path has `main` or `master` checked out."""
    folder = Path(os.path.realpath(path))
    mark = next((place / ".git" for place in (folder, *folder.parents) if (place / ".git").exists()), None)
    if mark and mark.is_file():
        mark = folder / mark.read_text(encoding="utf-8").partition("gitdir:")[2].strip()
    try:
        return (mark / "HEAD").read_text(encoding="utf-8").strip() in ("ref: refs/heads/main", "ref: refs/heads/master")
    except (OSError, TypeError):
        return False


def policy_for(config, folders):
    """The rules of the first folder that belongs to a guarded project; None when none does."""
    guarded = {same(path): (path, part) for path, part in config["projects"].items()}
    for folder in filter(None, folders):
        if (project := project_of(folder)) and (hit := guarded.get(same(project))):
            path, part = hit
            lists = (tuple(config.get(name, [])) + tuple(part.get(name, [])) for name in LISTS)
            return Policy(path, *lists, others=tuple(p for p in config["projects"] if p != path))
    return None
