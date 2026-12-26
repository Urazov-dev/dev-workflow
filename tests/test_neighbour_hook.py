"""Tests for hooks/neighbour_hook.py: the look before and after a subagent, and how the main session hears of it. The
guard hook makes the first look; temp folders only."""

import io
import json
import os

import pytest

import guard_hook
import neighbour_hook
from helpers import git_repo, make_world, policy_json, write, write_policy


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = make_world(tmp_path / "world")
    monkeypatch.setattr(neighbour_hook.tempfile, "gettempdir", lambda: str(tmp_path / "temp"))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(w.policy_file))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD_LOG", str(w.log_file))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)
    git_repo(w.other, {"a.txt": "one\n"})
    write_policy(w, policy_json(w))
    return w


def send(hook, world, event, capsys, agent="a1", session="s1", **extra):
    payload = {
        "hook_event_name": event,
        "session_id": session,
        "cwd": str(world.project),
        "scratchpad_dir": str(world.shared),
        **({"agent_id": agent, "agent_type": "general-purpose"} if agent else {}),
        **extra,
    }
    assert hook.main(io.StringIO(json.dumps(payload))) == 0
    out = capsys.readouterr().out
    return json.loads(out)["hookSpecificOutput"] if out else None


def test_a_change_of_a_neighbour_is_told_once_to_the_main_session_and_never_to_the_agent(world, capsys):
    # Risk: an answer to SubagentStop wakes the agent up again and again, or the main session hears nothing.
    send(guard_hook, world, "SubagentStart", capsys)
    write(world.other / "a.txt", "changed by a script\n")
    assert send(neighbour_hook, world, "SubagentStop", capsys) is None
    assert send(neighbour_hook, world, "UserPromptSubmit", capsys, agent="a2") is None
    assert send(neighbour_hook, world, "UserPromptSubmit", capsys, agent="", session="s2") is None
    told = send(neighbour_hook, world, "UserPromptSubmit", capsys, agent="")
    assert told["hookEventName"] == "UserPromptSubmit"
    assert "a.txt" in told["additionalContext"] and "general-purpose" in told["additionalContext"]
    assert send(neighbour_hook, world, "PostToolUse", capsys, agent="") is None


def test_changes_of_the_own_project_and_no_changes_are_silent(world, capsys):
    # Risk: every ordinary run of an agent ends with a warning.
    send(guard_hook, world, "SubagentStart", capsys)
    write(world.project / "work.txt", "the work of the agent")
    send(neighbour_hook, world, "SubagentStop", capsys)
    assert send(neighbour_hook, world, "PostToolUse", capsys, agent="") is None


def test_an_agent_that_is_woken_up_is_looked_at_from_its_first_call(world, capsys):
    # Risk: a second run has no start event and goes unseen, or what was changed between the runs is put on the agent.
    send(guard_hook, world, "SubagentStart", capsys)
    send(neighbour_hook, world, "SubagentStop", capsys)
    write(world.other / "a.txt", "by the main session\n")
    send(guard_hook, world, "PreToolUse", capsys, tool_name="Bash", tool_input={"command": "ls"})
    write(world.other / "b.txt", "by the agent")
    send(neighbour_hook, world, "SubagentStop", capsys)
    text = send(neighbour_hook, world, "UserPromptSubmit", capsys, agent="")["additionalContext"]
    assert "b.txt" in text and "a.txt" not in text


def test_a_failing_look_refuses_no_call(world, capsys, monkeypatch):
    # Risk: a slow disk or a broken repository stops the work of every agent.
    monkeypatch.setattr(neighbour_hook, "begin", lambda payload, policy: 1 / 0)
    answer = send(guard_hook, world, "PreToolUse", capsys, tool_name="Bash", tool_input={"command": "ls"})
    assert answer is None


def test_agents_that_work_together_tell_the_same_change_once(world, capsys):
    for agent in ("a1", "a2"):
        send(guard_hook, world, "SubagentStart", capsys, agent=agent)
    write(world.other / "a.txt", "changed\n")
    for agent in ("a1", "a2"):
        send(neighbour_hook, world, "SubagentStop", capsys, agent=agent)
    text = send(neighbour_hook, world, "UserPromptSubmit", capsys, agent="")["additionalContext"]
    assert text.count("a.txt") == 1


def test_old_folders_are_swept_and_a_call_without_a_session_leaves_nothing(world, capsys, tmp_path):
    root = tmp_path / "temp" / "dev-workflow-watch"
    old = root / "old"
    old.mkdir(parents=True)
    os.utime(old, (1, 1))
    send(guard_hook, world, "SubagentStart", capsys, session="")
    assert [folder.name for folder in root.iterdir()] == ["old"]
    send(guard_hook, world, "SubagentStart", capsys)
    assert [folder.name for folder in root.iterdir()] == ["s1"]
