"""
Decides whether a tool call of a subagent is refused. Layer: service; it reads the disk only to resolve paths and
to look into a script the agent is about to run.
Exports: Scene (policy, own folder, shared folder, cwd, env, plugin), check(tool, tool_input, scene) -> reason | "".
Rules: protected files and live ports are out of reach; no merge, deploy, publishing or stopping of programs; writing
and deleting only in the working trees of the project and in the agent's own folder; scripts run only from there.
It guards against mistakes, not against malice: a program can still build a path that no rule can see.
Breaks easily: a refusal must say what to do instead, or the agent tries the same thing in five other ways.
"""

import fnmatch
import itertools
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from guard_policy import Policy, in_worktree, on_main, project_of, same
from guard_shell import UNKNOWN, parse, removed, unwrap

SHELLS = {"bash", "sh", "zsh", "powershell", "pwsh"}
INTERPRETERS = SHELLS | {"python", "python3", "py", "node", "deno", "ruby", "perl"}
SCRIPT = re.compile(r"\.(py|pyw|js|mjs|cjs|ts|sh|bash|ps1|psm1|bat|cmd|rb|pl)$", re.IGNORECASE)
DELETE = {"rm", "rmdir", "unlink", "shred", "remove-item", "ri", "del", "erase", "rd"}
WRITE = {"mkdir", "touch", "truncate", "tee", "mv", "move", "move-item", "mi", "new-item", "ni", "chmod", "chown"}
WRITE |= {"set-content", "add-content", "clear-content", "out-file", "rename-item", "rni", "icacls"}
COPY = {"cp", "copy", "copy-item", "cpi", "ln", "rsync", "install"}  # only the last path is written
VALUE_OPTIONS = {"-itemtype", "-type", "-value", "-encoding", "-filter", "-include", "-exclude", "-erroraction", "-m"}
VALUE_OPTIONS |= {"-name", "-newname", "--mode", "-s"}
TEXT_OPTIONS = {"-m", "-am", "-qm", "-qam", "--message", "--title", "-t", "--body", "-b"}
OUTPUT_OPTIONS = {"curl": ("-o", "--output"), "wget": ("-O", "--output-document"), "iwr": ("-outfile",)}
OUTPUT_OPTIONS |= {"invoke-webrequest": ("-outfile",), "invoke-restmethod": ("-outfile",), "irm": ("-outfile",)}
HARMLESS_TARGETS = {"/dev/null", "nul", "/dev/stdout", "/dev/stderr", "/dev/tty"}
FORBIDDEN = {  # what, as a regular expression on one simple command
    r"gh\s+pr\s+merge|gh\s+api\b[^\n]{0,300}/merge\b": "merging is for the main session",
    r"gh\s+(release|repo|secret|workflow|variable)\s+(create|delete|edit|set|run|remove|archive|rename)": (
        "changing the repository on GitHub is for the main session"
    ),
    r"wrangler\b[^\n]{0,200}\b(deploy|publish|rollback|delete|secret|execute)\b": "deploying is for the main session",
    r"(npm|pnpm|yarn|twine|cargo|uv|poetry)\s+(publish|upload)": "publishing is for the main session",
    r"kill\s(.*\s)?\d+(\s|$)|(taskkill|pkill|killall|stop-process|spps)\b": "do not stop programs you did not start",
    r"(stop|restart|start|set|remove|new)-service\b|(sc|net)\s+(stop|start|delete|config|create)\b"
    r"|systemctl\s+(--user\s+)?(stop|restart|start|disable|enable|kill)|docker\s+(stop|kill|rm|restart)\b"
    r"|docker(\s+|-)compose\s+([^\n]{0,200}\s)?(down|stop|kill|rm|restart)\b"
    r"|service\s+\S+\s+(stop|restart|start)|launchctl\s+(stop|unload|bootout|kill|remove)\b": (
        "services are for the main session"
    ),
    r"schtasks|(un)?register-scheduledtask": "scheduled tasks are for the main session",
    r"shutdown|restart-computer|stop-computer": "the computer stays on",
    r"claude\s+(plugin|config|mcp|update)": "the setup of Claude Code is for the user",
}
NETWORK = re.compile(r"https?:|request|urlopen|socket|connect|fetch|client|curl", re.IGNORECASE)
MAX_SCRIPT = 1_000_000
MAX_COMMAND = 100_000  # the check has a time limit, and a check that is too late lets the call through


@dataclass(frozen=True)
class Scene:
    policy: Policy
    own: str  # the agent's folder for scripts and notes
    shared: str  # the scratchpad of the session: other agents and the main session write there
    cwd: str
    plugin: str
    env: dict = field(default_factory=dict)


def check(tool, tool_input, scene):
    if tool in ("Bash", "PowerShell", "Monitor"):
        return _command(str(tool_input.get("command") or ""), scene, tool == "PowerShell")
    if tool in ("Write", "Edit", "MultiEdit", "NotebookEdit"):
        path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
        return _protected(path, scene) or _may_write(path, scene.cwd, scene)
    if tool in ("Read", "Grep", "Glob"):
        values = [str(tool_input.get(name) or "") for name in ("file_path", "path", "glob")]
        values += [str(tool_input.get("pattern") or "")] if tool == "Glob" else []
        return next(filter(None, (_protected(v, scene) or _hidden_by_glob(v, scene) for v in values)), "")
    return ""


def _command(command, scene, powershell, cwd=None):
    if len(command) > MAX_COMMAND:
        return "the command is too long to check; write the text with the Write tool"
    for simple in parse(command, cwd or scene.cwd, powershell, scene.env):
        words = unwrap(simple.words)
        if _bare(words) == "cmd":  # cmd /d /c "..."; Git Bash writes //c
            inner = itertools.dropwhile(lambda word: re.fullmatch(r"/{1,2}\w(:\w+)?", word), words[1:])
            if reason := _command(" ".join(inner), scene, True, simple.cwd):
                return reason
        reason = (
            _reached([*_without_pattern(simple.words), *simple.writes], scene, simple.cwd)
            or _assigned(simple, scene)
            or _unhidden(simple, scene, powershell)
            or _forbidden(words, scene)
            or _git(words, simple.cwd, scene)
            or _writes(simple.words, words, simple.writes, simple.cwd, scene)
            or _runs(words, simple, scene, powershell)
        )
        if reason:
            return reason
    return ""


def _without_pattern(words):
    """The words of a search without what is searched for: looking for the text "8080" in the docs touches nothing."""
    plain = unwrap(words)
    if _bare(plain) in ("git", "gh"):  # so is the text of a commit or of a pull request
        return [w for before, w in zip(["", *plain], plain, strict=False) if before not in TEXT_OPTIONS]
    if _bare(plain) not in ("grep", "rg", "egrep", "findstr", "select-string", "sls"):
        return words
    first = next((i for i, word in enumerate(plain[1:], 1) if not word.startswith("-")), None)
    return [word for i, word in enumerate(plain) if i != first]


def _reached(words, scene, cwd):
    reason = next(filter(None, (_reach(word, scene) or _in_protected(word, cwd, scene) for word in words)), "")
    return reason or _port(" ".join(words), scene)  # `--port 8080` and `nc localhost 8080` are two words


def _assigned(simple, scene):
    """`X=app.env python t.py` hands a key file to a program as `export X=app.env` does. A sentence that only mentions
    one (a message kept in a variable) is not a file: a value with blanks counts only when it starts like a path."""
    for _, value, _ in simple.sets:
        if "\n" in value or (re.search(r"\s", value) and not re.match(r"[A-Za-z]:|[\\/.~]", value)):
            continue
        inside = _in_protected(value, simple.cwd, scene) if re.search(r"[\\/]", value) else ""
        if reason := _protected(value, scene) or _hidden_by_glob(value, scene) or inside:
            return reason
    return ""


def _unhidden(simple, scene, powershell):
    name = removed(simple, scene.policy.no_env_files, powershell)
    return f"`{name}` hides the key files from your programs; leave it as it is set" if name else ""


def _in_protected(word, cwd, scene):
    """`../data/x` names no protected folder but lies in one."""
    if UNKNOWN in word + cwd or word.startswith("-") or len(word) > 500:
        return ""
    path = _plain(os.path.normpath(os.path.join(cwd, word))) + "/"
    folders = (entry for entry in scene.policy.protected if "/" in _plain(entry))
    hit = next((entry for entry in folders if path.startswith(_plain(entry).rstrip("/") + "/")), "")
    return f"`{hit}` holds keys or private data; work without it, on invented data" if hit else ""


def _reach(text, scene):
    return _protected(text, scene) or _hidden_by_glob(text, scene) or _port(text, scene)


def _plain(text):
    """A text with every spelling of a Windows path made one: D:\\Data, /d/Data and d:/data."""
    text = re.sub(r"/{2,}", "/", text.replace("\\", "/")).lower()
    return re.sub(r"(?<![\w.:/])/([a-z])(?=/)", r"\1:", text) if os.name == "nt" else text


def _protected(text, scene):
    plain = _plain(text)
    for entry in scene.policy.protected:
        before = r"(?<![\w.-])" if "/" not in _plain(entry) else r"(?<![\w-])"
        if re.search(
            before
            + re.escape(_plain(entry).rstrip("/"))
            + r"(?!\.(?:example|sample|template|dist)(?![\w.-]*\w))(?![\w-])",
            plain,
        ):
            return f"`{entry}` holds keys or private data; work without it, on invented data"
    return ""


def _hidden_by_glob(text, scene):
    """`cat *.env` reaches a protected file without naming it."""
    name = _plain(text).rsplit("/", 1)[-1]
    if not re.search(r"[*?\[]", name) or len(re.sub(r"[*?\[\].]", "", name)) < 3:
        return ""
    hit = next((e for e in scene.policy.protected if "/" not in _plain(e) and fnmatch.fnmatch(e.lower(), name)), "")
    return f"this pattern takes in `{hit}`; name the files you need" if hit else ""


def _port(text, scene):
    for port in scene.policy.ports:
        if re.search(rf"(?:[\w\])]:|port\W{{0,4}}|(?:localhost|127\.0\.0\.1)\s+){port}(?!\d)", text, re.IGNORECASE):
            return f"port {port} is a live service of the user; start your own copy on a free port or use a fake"
    return ""


def _forbidden(words, scene):
    text = " ".join(words)
    head = _bare(words)
    line = " ".join([head, *words[1:]])
    for expression, reason in FORBIDDEN.items():
        if re.match(rf"(?:{expression})", line, re.IGNORECASE):
            return reason
    return _own_command(text, scene) if head not in ("grep", "rg", "echo", "cat", "git", "select-string") else ""


def _git(words, cwd, scene):
    """The two things git can do that hurt others: publishing to main or by force, and throwing changes away."""
    if _bare(words) != "git":
        return ""
    i, folder = 1, "."
    while i < len(words) and words[i].startswith("-"):
        folder = words[i + 1] if words[i] == "-C" and i + 1 < len(words) else folder
        i += 2 if words[i] in ("-C", "-c", "--git-dir", "--work-tree") else 1
    action, arguments = "".join(words[i : i + 1]), words[i + 1 :]
    short = "".join(word[1:] for word in arguments if re.match(r"-[A-Za-z]", word))
    if action == "push":
        real = resolve(folder, cwd)
        forced = {"f", "d"} & set(short) or {"--force", "--mirror", "--delete", "--all"} & set(arguments)
        to_main = any(re.search(r"(^|:)(refs/heads/)?(main|master)$|^\+", word) for word in arguments)
        named = [word for word in arguments if not word.startswith("-")]
        if forced or to_main or (len(named) < 2 and real and on_main(real)):
            return "push only your own branch, without force"
    everything = action in ("checkout", "restore") and {".", "*", ":/"} & set(arguments) and "--staged" not in arguments
    hard = (action == "reset" and "--hard" in arguments) or (
        action == "clean" and ({"f", "d", "x"} & set(short) or "--force" in arguments)
    )
    if everything or hard:
        real = resolve(folder, cwd)
        if not (real and _is_ours(real, scene) and in_worktree(real)):
            return "in the main folder this throws away work that may not be yours; undo your own files by name"
    return ""


def _own_command(text, scene):
    hit = next((e for e in scene.policy.commands if re.search(e, text, re.IGNORECASE)), "")
    return "this command acts on a live service of the user" if hit else ""


def _name(words):
    return re.split(r"[\\/]", words[0])[-1].lower() if words else ""


def _bare(words):
    return re.sub(r"\.(exe|cmd)$", "", _name(words))


def _writes(all_words, words, redirects, cwd, scene):
    head, arguments = _name(words), words[1:]
    targets = [target for target in redirects if target.lower() not in HARMLESS_TARGETS]
    if head == "kill" and _name(all_words) == "xargs":
        return "do not stop programs you did not start"
    if head in DELETE | WRITE | COPY:
        paths, destination = _paths(arguments, cmd_style=head in ("del", "erase", "rd", "icacls"))
        if head in DELETE and (not paths or _name(all_words) == "xargs"):
            return "name every path you delete in the command itself"
        targets += [destination] if destination else paths[-1:] if head in COPY else paths
    elif head == "sed" and any(re.match(r"-[a-zA-Z]*i|--in-place", word) for word in arguments):
        targets += _paths(arguments)[0][1:]
    elif options := OUTPUT_OPTIONS.get(_bare(words)):
        targets += [
            arguments[i + 1] for i, word in enumerate(arguments[:-1]) if word in options or word.lower() in options
        ]
        targets = [target for target in targets if target != "-" and target.lower() not in HARMLESS_TARGETS]
    elif head == "find" and {"-delete", "-exec", "-execdir"} & set(arguments):
        starts = arguments[: next(i for i, word in enumerate(arguments) if word.startswith("-"))]
        targets += starts or ["."]
    deletes = head in DELETE or (head == "find" and not {"-name", "-iname", "-path", "-regex"} & set(arguments))
    if deletes and any(_is_whole_project(target, cwd, scene) for target in targets):
        return "this deletes the whole project; name the files you made"
    return next(filter(None, (_may_write(target, cwd, scene, deletes) for target in targets)), "")


def _is_whole_project(path, cwd, scene):
    real = resolve(re.sub(r"(^|[\\/])(\*|\.\*|\*\.\*|\*[\\/])$", r"\1.", path), cwd)
    return bool(real) and same(real) == same(scene.policy.project)


def _paths(arguments, cmd_style=False):
    paths, destination, skip = [], "", ""
    for word in arguments:
        if skip:
            destination = word if skip == "-destination" else destination
            skip = ""
        elif word.lower() in VALUE_OPTIONS or word.lower() == "-destination":
            skip = word.lower()
        elif not word.startswith("-") and not (cmd_style and re.fullmatch(r"/\w", word)):
            paths.append(word)
    return paths, destination


def resolve(path, cwd):
    """The real path; "" when a part of it is not known."""
    if os.name == "nt":
        path = re.sub(r"^[\\/]([A-Za-z])(?=[\\/]|$)", r"\1:", path.replace("\\", "/"))
        cwd = re.sub(r"^[\\/]([A-Za-z])(?=[\\/]|$)", r"\1:", cwd.replace("\\", "/"))
        path += "/" if re.fullmatch(r"[A-Za-z]:", path) else ""
    if UNKNOWN in path or (UNKNOWN in cwd and not os.path.isabs(path)):
        return ""
    return os.path.realpath(os.path.join(cwd, path))


def _inside(path, folder):
    path, folder = os.path.normcase(path), same(folder)
    return path == folder or path.startswith(folder.rstrip("\\/") + os.sep)


def _is_ours(path, scene):
    """In the agent's own folder or in a working tree of the project."""
    if _inside(path, scene.own):
        return True
    project = project_of(path)
    if not project:
        return False
    if same(project) == same(scene.policy.project):
        return True
    # a worktree was made for a task; the main folder of another project was not
    return in_worktree(path) and same(project) in map(same, scene.policy.others)


def _may_write(path, cwd, scene, deletes=False):
    real = resolve(path, cwd)
    if not real:  # an unknown path is a danger only for what it deletes
        return "it is not clear from the command what is deleted; write the path out" if deletes else ""
    last = Path(real).name
    if ".git" in Path(real).parts or (last.startswith(".") and fnmatch.fnmatch(".git", last.replace("[^", "[!"))):
        return "change the repository with git, not its files"
    if not _is_ours(real, scene):
        return f"writing outside of the project; your own folder is {Path(scene.own).as_posix()}"
    return ""


def _runs(words, simple, scene, powershell):
    head, script, code = re.sub(r"\.exe$", "", _name(words)), "", simple.stdin
    head = re.sub(r"^(python|node|ruby)[\d.]+$", r"\1", head)
    if head in INTERPRETERS:
        script, inline = _script_of(words[1:], head)
        if inline and head in SHELLS:
            return _command(inline, scene, head in ("powershell", "pwsh"), simple.cwd)
        if simple.stdin and head in SHELLS:
            return _command(simple.stdin, scene, False, simple.cwd)
        code += "\n" + inline
    elif words and words[0] in (".", "source") and len(words) > 1:
        script = words[1]
    elif words and SCRIPT.search(words[0]):
        script = words[0]
    else:
        code = ""  # a heredoc for another program is data; a script made of it is read when it is run
    if script:
        real = resolve(script, simple.cwd)
        if real and not (_is_ours(real, scene) or _inside(real, scene.plugin)):
            return (
                "this script is not yours: run only scripts of the project or those you wrote into "
                + Path(scene.own).as_posix()
            )
        if real and _inside(real, scene.own):
            if os.path.isfile(real) and os.path.getsize(real) > MAX_SCRIPT:
                return "this script is too long to check"
            code += "\n" + _content(real)
    return _code(code, scene)


def _script_of(arguments, head):
    """(path of the script, code given on the command line)"""
    i = 0
    while i < len(arguments):
        word = arguments[i]
        option = word.lower()
        following = (
            " ".join(arguments[i + 1 :]) if head in ("powershell", "pwsh") else "".join(arguments[i + 1 : i + 2])
        )
        if option in ("-c", "-command", "-e", "--eval", "-p") or (head in SHELLS and re.fullmatch(r"-[a-z]*c", option)):
            return "", following
        if option in ("-file", "-f") and head in ("powershell", "pwsh"):
            return "".join(arguments[i + 1 : i + 2]), ""
        if option == "-m" or word == "-":
            return "", ""
        if option in ("-x", "-w", "-executionpolicy", "-ep", "-o", "-r", "--require", "--import"):
            i += 2
        elif word.startswith("-"):
            i += 1
        else:
            return (
                ("", " ".join(arguments[i:]))
                if head in ("powershell", "pwsh") and not SCRIPT.search(word)
                else (word, "")
            )
    return "", ""


def _content(path):
    try:
        return Path(path).read_bytes()[:MAX_SCRIPT].decode("utf-8", "replace")
    except OSError:
        return ""


def _code(code, scene):
    """Inside a program only names can be looked for."""
    if not code.strip():
        return ""
    loose = re.sub(r"[\"',\[\]()]+\s*", " ", code)  # ["gh", "pr", "merge"] reads as a command line
    for expression, reason in FORBIDDEN.items():
        if expression.startswith(("gh", "wrangler")) and re.search(rf"\b(?:{expression})", loose, re.IGNORECASE):
            return reason
    port = ""
    if NETWORK.search(code):  # else a number in a text is no connection
        numbers = set(re.findall(r"\d+", code))
        port = next((_port(f"port {p}", scene) for p in scene.policy.ports if str(p) in numbers), "")
    return _protected(code, scene) or port or _own_command(loose, scene)
