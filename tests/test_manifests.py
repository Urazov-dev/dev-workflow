"""Tests for the plugin's manifests and wiring: plugin.json / marketplace.json, hooks.json paths,
frontmatter of agents and skills, and that the manifest version matches the newest README changelog entry."""

import json
import re

from helpers import ROOT


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_manifests_are_valid_json_and_name_the_plugin():
    plugin = json.loads(read(".claude-plugin/plugin.json"))
    market = json.loads(read(".claude-plugin/marketplace.json"))
    assert plugin["name"] == "dev-workflow"
    assert [p["name"] for p in market["plugins"]] == ["dev-workflow"]
    assert market["plugins"][0]["source"] == "./"


def test_hooks_json_points_to_existing_files():
    hooks = json.loads(read("hooks/hooks.json"))["hooks"]
    commands = [h["command"] for ev in hooks.values() for grp in ev for h in grp["hooks"]]
    assert commands
    for c in commands:
        rel = c.split("${CLAUDE_PLUGIN_ROOT}/")[1].split('"')[0]
        assert (ROOT / rel).is_file(), rel


def test_agents_and_skills_have_frontmatter():
    files = [*ROOT.glob("agents/*.md"), *ROOT.glob("skills/*/SKILL.md")]
    assert len(files) >= 5
    for p in files:
        text = p.read_text(encoding="utf-8")
        assert text.startswith("---\n") and "\nname: " in text and "\ndescription: " in text, p


def test_manifest_version_matches_newest_changelog_entry():
    version = json.loads(read(".claude-plugin/plugin.json"))["version"]
    newest = re.search(r"^## Changes\n\n- (\d+\.\d+\.\d+): ", read("README.md"), re.M)
    assert newest and newest.group(1) == version
