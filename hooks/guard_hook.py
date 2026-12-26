"""
PreToolUse and SubagentStart hook of the dev-workflow plugin: keeps subagents away from what is not theirs.
A call with an `agent_id` is checked by guard_rules against the user's policy (guard_policy); a refusal is told to the
agent and written to a log. SubagentStart makes the agent's own folder and tells it the rules.
Layer: entry point (hook). Exports: main(stdin), log_path().
The main session has no `agent_id` and is never checked. A program started through Bash or PowerShell gets the
variables of `no_env_files` pointed at a file that does not exist, so it finds no keys by accident. The agent is told to
write these assignments itself: auto mode refuses a call whose input a hook changed after it was reviewed, so a command
that already starts with them is left as it is. One without them still gets them added.
Breaks easily: an error of the guard refuses the call of a subagent (fail closed), but never touches the main session.
"""

import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

PROGRAMS = re.compile(
    r"\b(python[\d.]*|py|node|npm|npx|pytest|uv|bash|sh|powershell|pwsh)\b|\.(py|js|sh|ps1)\b", re.IGNORECASE
)


def log_path():
    override = os.environ.get("DEV_WORKFLOW_GUARD_LOG")
    return Path(override) if override else Path.home() / ".claude" / "dev-workflow-guard.log"


def _log(payload, reason):
    """One line per refusal. The command itself is not written: it may hold a key."""
    line = {
        "time": datetime.now().astimezone().isoformat(timespec="seconds"),
        "agent": payload.get("agent_type", ""),
        "agent_id": payload.get("agent_id", ""),
        "tool": payload.get("tool_name", ""),
        "cwd": payload.get("cwd", ""),
        "reason": reason,
    }
    try:
        with log_path().open("a", encoding="utf-8") as file:
            file.write(json.dumps(line, ensure_ascii=False) + "\n")
    except OSError:
        pass  # a full disk must not open the gate


def _scene(payload):
    """None when no guarded project is concerned."""
    import guard_policy
    from guard_rules import Scene

    config = guard_policy.load(guard_policy.config_path())
    cwd = payload.get("cwd") or os.getcwd()
    policy = config and guard_policy.policy_for(config, [cwd, os.environ.get("CLAUDE_PROJECT_DIR")])
    if not policy:
        return None
    shared = payload.get("scratchpad_dir") or os.path.join(tempfile.gettempdir(), "dev-workflow")
    own = Path(shared) / "agents" / re.sub(r"[^\w-]", "_", str(payload["agent_id"]))
    own.mkdir(parents=True, exist_ok=True)
    env = {
        name: value
        for name, value in os.environ.items()
        if name.upper() in ("HOME", "USERPROFILE", "TEMP", "TMP", "TMPDIR")
    }
    env.setdefault("HOME", str(Path.home()))
    return Scene(policy, str(own), shared, cwd, str(HERE.parent), env)


def _rules(scene):
    policy = scene.policy
    hiding = "".join(
        f"\nIn {tool}, start every command that runs a program or names a script with exactly: {prefix}"
        for tool in ("Bash", "PowerShell")
        if (prefix := _prefix(tool, scene))
    )
    return (
        f"dev-workflow guard: your own folder is {Path(scene.own).as_posix()}. You may change any code of the project. "
        "Put every script and note into your own folder and "
        "run scripts only from there or from the project; the folder above it belongs to others. Write and delete only "
        "in the working tree of the project and in your own folder. Out of reach: "
        + (", ".join([*policy.protected, *(f"port {port}" for port in policy.ports)]) or "nothing by name")
        + ". Merging, deploying, publishing, force-pushing and stopping programs or services are for the main session. "
        "A refused call is logged: do not work around it; do without it or say in your report what you needed." + hiding
    )


def _prefix(tool, scene):
    """The assignments that hide the key files from what a command starts; "" without variables to set."""
    missing = (Path(scene.own) / "no-keys.env").as_posix()
    missing = missing.replace("'", "''" if tool == "PowerShell" else "'\\''")
    form = "$env:{}='{}'; " if tool == "PowerShell" else "export {}='{}'; "
    return "".join(form.format(name, missing) for name in scene.policy.no_env_files)


def _without_keys(tool_input, tool, scene):
    """The same call with the key files hidden; None when there is nothing to change."""
    command = str(tool_input.get("command") or "")
    if tool not in ("Bash", "PowerShell") or not PROGRAMS.search(command):
        return None
    prefix = _prefix(tool, scene)
    # only the exact text counts: another path or a missing variable would leave the keys in sight
    if not prefix or command.startswith(prefix.rstrip()):
        return None
    return {**tool_input, "command": prefix + command}


def _remember(payload, scene):
    """How the other repositories look before the agent works; it only informs, so a failure refuses nothing."""
    try:
        import neighbour_hook

        neighbour_hook.begin(payload, scene.policy)
    except Exception as error:
        print(f"dev-workflow neighbour watch skipped: {error}", file=sys.stderr)


def _answer(event, **fields):
    print(json.dumps({"hookSpecificOutput": {"hookEventName": event, **fields}}))


def main(stdin=None):
    try:
        raw = stdin.read() if stdin is not None else sys.stdin.buffer.read().decode("utf-8")
        payload = json.loads(raw or "{}")
        if not payload.get("agent_id"):
            return 0
    except Exception as error:  # whose call it is cannot be known
        print(f"dev-workflow guard skipped: {error}", file=sys.stderr)
        return 0
    event = payload.get("hook_event_name") or "PreToolUse"
    try:
        scene = _scene(payload)
        if scene is None:
            return 0
        _remember(payload, scene)
        if event == "SubagentStart":
            _answer(event, additionalContext=_rules(scene))
            return 0
        from guard_rules import check

        tool, tool_input = payload.get("tool_name", ""), payload.get("tool_input") or {}
        reason = check(tool, tool_input, scene)
        changed = None if reason else _without_keys(tool_input, tool, scene)
    except Exception as error:
        if event == "SubagentStart":
            return 0
        reason, changed = f"the guard failed ({type(error).__name__}: {error}); tell the main session", None
    if reason:
        _log(payload, reason)
        text = f"Refused by the dev-workflow guard: {reason}. Do not work around it."
        _answer(event, permissionDecision="deny", permissionDecisionReason=text)
    elif changed:
        _answer(event, updatedInput=changed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
