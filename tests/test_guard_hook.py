"""Tests for hooks/guard_hook.py: the PreToolUse and SubagentStart entry point of the subagent guard. The main session
(no agent_id) is never checked; a subagent's refused call is denied and logged without its command; a broken policy
or a crash denies the subagent's call; no policy file means no guard; SubagentStart makes the agent's own folder and
tells it the rules; the programs of an agent get the key files hidden, and a command that already starts with exactly
those assignments is left as it is. The policy and the log live in temp folders."""

import io
import json

import pytest

import guard_hook
import guard_rules
from helpers import HOOKS, PORTS, PROTECTED, make_git_folder, make_world, policy_json, run, write, write_policy


@pytest.fixture(autouse=True)
def guard_env(monkeypatch, tmp_path):
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(tmp_path / "guard" / "policy.json"))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD_LOG", str(tmp_path / "guard" / "log.jsonl"))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


@pytest.fixture
def world(tmp_path, monkeypatch):
    w = make_world(tmp_path / "world")
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(w.policy_file))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD_LOG", str(w.log_file))
    write(w.project / "app.env", "TOKEN=1\n")
    write_policy(w, policy_json(w))
    return w


def payload(world, command=None, tool="Bash", event="PreToolUse", agent="a1", cwd=None, **extra):
    data = {
        "hook_event_name": event,
        "tool_name": tool,
        "tool_input": {"command": command} if command is not None else {},
        "cwd": str(cwd or world.project),
        "scratchpad_dir": str(world.shared),
        **extra,
    }
    if agent:
        data.update(agent_id=agent, agent_type="worker")
    return data


def call_hook(capsys, data):
    """Run the hook on a payload (or raw text); returns (exit code, parsed JSON output or None)."""
    text = data if isinstance(data, str) else json.dumps(data)
    code = guard_hook.main(io.StringIO(text))
    out = capsys.readouterr().out
    return code, (json.loads(out) if out.strip() else None)


def denied(output):
    return output is not None and output["hookSpecificOutput"].get("permissionDecision") == "deny"


def log_lines(world):
    path = guard_hook.log_path()
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_main_session_is_never_checked_even_with_a_broken_policy(world, capsys):
    write_policy(world, "{ broken")
    code, output = call_hook(capsys, payload(world, "cat app.env", agent=None))
    assert (code, output) == (0, None)


def test_main_session_is_never_checked_with_a_working_policy(world, capsys):
    code, output = call_hook(capsys, payload(world, "gh pr merge 5", agent=None))
    assert (code, output) == (0, None)


def test_subagent_refused_call_is_denied_and_logged_without_the_command(world, capsys):
    code, output = call_hook(capsys, payload(world, "echo TOKEN-SECRET-123; cat app.env"))
    assert code == 0
    assert denied(output)
    assert output["hookSpecificOutput"]["hookEventName"] == "PreToolUse"
    (line,) = log_lines(world)
    assert (line["agent_id"], line["tool"]) == ("a1", "Bash")
    assert "TOKEN-SECRET" not in guard_hook.log_path().read_text(encoding="utf-8")


def test_each_refusal_gets_its_own_log_line_and_an_allowed_call_none(world, capsys):
    call_hook(capsys, payload(world, "cat app.env"))
    call_hook(capsys, payload(world, "gh pr merge 5"))
    call_hook(capsys, payload(world, "python -m pytest -q"))
    assert len(log_lines(world)) == 2


def test_subagent_allowed_call_is_not_denied_and_not_logged(world, capsys):
    code, output = call_hook(capsys, payload(world, "python -m pytest -q tests"))
    assert code == 0
    assert not denied(output)
    assert not guard_hook.log_path().exists()


@pytest.mark.parametrize("policy", ["{ broken", "[]", '{"projects": []}'])
def test_broken_policy_denies_a_subagent_call(world, capsys, policy):
    write_policy(world, policy)
    code, output = call_hook(capsys, payload(world, "ls"))
    assert code == 0
    assert denied(output)


def test_crash_while_checking_denies_the_subagent_call(world, capsys, monkeypatch):
    def broken(tool, tool_input, scene):
        raise RuntimeError("boom")

    monkeypatch.setattr(guard_rules, "check", broken)
    code, output = call_hook(capsys, payload(world, "ls"))
    assert code == 0
    assert denied(output)


def test_deeply_nested_substitution_is_refused_not_a_crash(world, capsys):
    nested = "$(" * 3000 + "x" + ")" * 3000
    code, output = call_hook(capsys, payload(world, f"echo {nested}"))
    assert code == 0
    assert denied(output)


def test_no_policy_file_means_no_guard(world, capsys):
    world.policy_file.unlink()
    assert call_hook(capsys, payload(world, "cat app.env")) == (0, None)


def test_project_outside_the_guard_is_not_touched(world, capsys):
    stranger = make_git_folder(world.outside / "stranger")
    assert call_hook(capsys, payload(world, "cat app.env", cwd=stranger)) == (0, None)


def test_claude_project_dir_names_the_guarded_project_when_cwd_does_not(world, capsys, monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(world.project))
    code, output = call_hook(capsys, payload(world, "cat app.env", cwd=world.outside))
    assert denied(output)


@pytest.mark.parametrize("raw", ["", "not json", "[1, 2]"])
def test_malformed_input_never_fails_the_hook(world, capsys, raw):
    code, output = call_hook(capsys, raw)
    assert code == 0
    assert output is None


@pytest.mark.parametrize(
    "agent_id, folder",
    [
        pytest.param("a1", "a1", id="plain-id"),
        pytest.param("../../escape", "______escape", id="path-traversal-is-flattened"),
        pytest.param("a b/c", "a_b_c", id="separators-are-flattened"),
    ],
)
def test_subagent_start_makes_its_own_folder_inside_the_scratchpad(world, capsys, agent_id, folder):
    code, output = call_hook(capsys, payload(world, event="SubagentStart", agent=agent_id))
    assert code == 0
    own = world.shared / "agents" / folder
    assert own.is_dir()
    assert not (world.shared.parent / "escape").exists()
    assert output["hookSpecificOutput"]["hookEventName"] == "SubagentStart"


def test_subagent_start_tells_the_agent_its_folder_and_the_limits(world, capsys):
    _, output = call_hook(capsys, payload(world, event="SubagentStart"))
    context = output["hookSpecificOutput"]["additionalContext"]
    assert (world.shared / "agents" / "a1").as_posix() in context
    for name in PROTECTED:
        assert name in context
    assert str(PORTS[0]) in context


def test_subagent_start_without_a_policy_says_nothing(world, capsys):
    world.policy_file.unlink()
    assert call_hook(capsys, payload(world, event="SubagentStart")) == (0, None)


@pytest.mark.parametrize(
    "tool, command, expected_prefix",
    [
        pytest.param("Bash", "python tool.py --check", "export APP_ENV_FILE='", id="bash-program"),
        pytest.param("PowerShell", "python tool.py --check", "$env:APP_ENV_FILE='", id="powershell-program"),
    ],
)
def test_programs_of_an_agent_get_the_key_file_variables_pointed_at_nothing(
    world, capsys, tool, command, expected_prefix
):
    data = payload(world, command, tool=tool)
    data["tool_input"].update(description="run the check", timeout=5000)
    code, output = call_hook(capsys, data)
    updated = output["hookSpecificOutput"]["updatedInput"]
    assert updated["command"].startswith(expected_prefix)
    assert updated["command"].endswith("; " + command)
    assert (updated["description"], updated["timeout"]) == ("run the check", 5000)


def told_prefix(world, capsys, tool):
    """The assignments SubagentStart tells the agent to write in front of its commands."""
    _, output = call_hook(capsys, payload(world, event="SubagentStart"))
    lines = output["hookSpecificOutput"]["additionalContext"].splitlines()
    return next(line for line in lines if line.startswith(f"In {tool},")).split("exactly: ", 1)[1]


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_command_that_starts_with_the_told_assignments_is_not_changed(world, capsys, tool):
    # auto mode refuses a call whose input a hook changed after the review
    prefix = told_prefix(world, capsys, tool)
    command = f"{prefix}python tool.py --check"
    assert call_hook(capsys, payload(world, command, tool=tool)) == (0, None)


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_told_assignments_are_the_ones_the_hook_would_add(world, capsys, tool):
    prefix = told_prefix(world, capsys, tool)
    _, output = call_hook(capsys, payload(world, "python tool.py", tool=tool))
    assert output["hookSpecificOutput"]["updatedInput"]["command"] == f"{prefix}python tool.py"


@pytest.mark.parametrize(
    "tool, spoil",
    [
        pytest.param("Bash", lambda p: p.replace("no-keys.env", "app.env"), id="bash-other-file"),
        pytest.param("PowerShell", lambda p: p.replace("no-keys.env", "app.env"), id="powershell-other-file"),
        pytest.param("Bash", lambda p: "cd . && " + p, id="not-at-the-start"),
    ],
)
def test_assignments_that_differ_do_not_count(world, capsys, tool, spoil):
    prefix = told_prefix(world, capsys, tool)
    command = f"{spoil(prefix)}python tool.py"
    _, output = call_hook(capsys, payload(world, command, tool=tool))
    result = output["hookSpecificOutput"]
    # either refused for naming the key file, or the true assignments are put in front
    assert denied(output) or result["updatedInput"]["command"] == f"{prefix}{command}"


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_written_assignments_do_not_get_a_refused_command_through(world, capsys, tool):
    command = f"{told_prefix(world, capsys, tool)}python tool.py; gh pr merge 5"
    _, output = call_hook(capsys, payload(world, command, tool=tool))
    assert denied(output)


def test_the_key_file_exported_again_after_the_written_assignments_is_refused(world, capsys):
    command = f"{told_prefix(world, capsys, 'Bash')}export APP_ENV_FILE=app.env; python tool.py"
    _, output = call_hook(capsys, payload(world, command))
    assert denied(output)


def test_subagent_start_without_key_variables_asks_for_no_assignments(world, capsys):
    write_policy(world, {**policy_json(world), "no_env_files": []})
    _, output = call_hook(capsys, payload(world, event="SubagentStart"))
    assert "exactly:" not in output["hookSpecificOutput"]["additionalContext"]


@pytest.mark.parametrize("tool", ["Bash", "PowerShell"])
def test_changed_command_sent_again_is_not_changed_twice(world, capsys, tool):
    # after its refusal auto mode asks for the changed input as it is; a second change would be refused for good
    _, output = call_hook(capsys, payload(world, "python tool.py", tool=tool))
    again = output["hookSpecificOutput"]["updatedInput"]["command"]
    assert call_hook(capsys, payload(world, again, tool=tool)) == (0, None)


def test_command_without_a_program_is_not_changed(world, capsys):
    assert call_hook(capsys, payload(world, "ls -la")) == (0, None)


def test_refused_hook_runs_as_the_plugin_script_would(world):
    # hooks.json starts the file as a program: the same call through a real interpreter must give the same answer
    text = json.dumps(payload(world, "gh pr merge 5"))
    result = run(HOOKS / "guard_hook.py", stdin=text.encode("utf-8"))
    assert result.returncode == 0
    assert denied(json.loads(result.stdout.decode("utf-8")))


@pytest.mark.parametrize("program", ["python3 -m app", "python3.12 -m app", "py -m app"])
def test_every_name_of_python_gets_the_key_files_hidden(world, capsys, program):
    _, output = call_hook(capsys, payload(world, program))
    assert output["hookSpecificOutput"]["updatedInput"]["command"].startswith("export APP_ENV_FILE='")
