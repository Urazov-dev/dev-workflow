"""
Reads a Bash or PowerShell command line well enough for the subagent guard: simple commands, their words with known
variables filled in, redirect targets, heredoc bodies and the working folder after each `cd`.
Layer: domain (pure text work, no I/O).
Exports: Simple (words, writes, stdin, cwd, sets), parse(command, cwd, powershell, env), UNKNOWN, unwrap(words),
removed(simple, names, powershell).
Not a full shell: a value it cannot know becomes UNKNOWN, and the rules decide what to do with such a word.
Breaks easily: a backslash is an escape in Bash and an ordinary character in PowerShell; a heredoc body is data of its
command, never a command itself.
"""

import fnmatch
import re
from dataclasses import dataclass, field

UNKNOWN = "\0"  # stands in a word for a variable or a substitution whose value is not known
_HEREDOC = re.compile(r"<<(-?)\s*(['\"]?)([A-Za-z_]\w*)\2")
_ASSIGN = re.compile(r"([A-Za-z_]\w*)=(.*)", re.DOTALL)
_PS_FIRST = re.compile(r"\$(?:env:)?(\w+)(?:=(.*))?", re.IGNORECASE | re.DOTALL)  # `$x` or `$x=value`
_VARIABLE = re.compile(r"\$(?:\{(?:env:)?(\w+)\}|(?:env:)?(\w+))", re.IGNORECASE)
_KEYWORDS = {"do", "then", "else", "elif", "if", "while", "until", "!", "{", "}", "&"}
_KEYWORDS |= {"time", "exec", "command", "builtin"}
_WRAPPERS = {"timeout", "nohup", "env", "sudo", "nice", "xargs", "npx", "stdbuf", "winpty"}


@dataclass
class Simple:
    words: list[str]
    writes: list[str] = field(default_factory=list)  # targets of > and >>
    stdin: str = ""  # the body of a heredoc
    cwd: str = ""  # UNKNOWN after a `cd` to somewhere unknown
    sets: list[tuple[str, str, bool]] = field(default_factory=list)  # plain assignments: name, value, of env


def _take_heredocs(command):
    """The command without heredoc bodies, and the bodies in order. A `<<` in quotes or in $(( )) opens nothing."""
    out, bodies, waiting, quote, i = [], [], [], "", 0
    while i < len(command):
        c = command[i]
        if c == "\\" and quote != "'":
            out.append(command[i : i + 2])
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif command.startswith("((", i):
            end = command.find("))", i)
            end = len(command) if end < 0 else end + 2
            out.append(command[i:end])
            i = end
            continue
        elif command.startswith("<<<", i):
            out.append("<<<")
            i += 3
            continue
        elif c == "<" and (opened := _HEREDOC.match(command, i)):
            waiting.append((opened[1], opened[3]))
            out.append(opened[0])
            i = opened.end()
            continue
        out.append(c)
        i += 1
        if c == "\n" and not quote:
            while waiting:
                body, i = _body(command, i, *waiting.pop(0))
                bodies.append(body)
    return "".join(out), bodies


def _body(command, start, dash, end_word):
    """(the text up to the line `end_word`, the index after that line)"""
    lines, i = [], start
    while i < len(command):
        stop = command.find("\n", i)
        stop = len(command) if stop < 0 else stop
        line, i = command[i:stop].rstrip("\r"), stop + 1
        if (line.lstrip("\t") if dash else line) == end_word:
            break
        lines.append(line)
    return "\n".join(lines), i


def _closing(text, start):
    """The index after the bracket that closes the one before `start`."""
    depth, i = 1, start
    while i < len(text) and depth:
        depth += {"(": 1, ")": -1}.get(text[i], 0)
        i += 1
    return i


def _tokens(text, powershell):
    """("word", raw, inner commands) | ("op", sign). In a raw word \\1 stands for a `$` that is not a variable."""
    escape, i, word, inner = "`" if powershell else "\\", 0, None, []
    while i < len(text):
        c = text[i]
        if c == escape and i + 1 < len(text):
            following = text[i + 1]
            word = (word or "") + ("" if following == "\n" else following.replace("$", "\1"))
            i += 2
        elif c == "'":
            end = text.find("'", i + 1)
            end = len(text) if end < 0 else end
            word = (word or "") + text[i + 1 : end].replace("$", "\1")
            i = end + 1
        elif c == '"':
            i, word = i + 1, word or ""
            while i < len(text) and text[i] != '"':
                if text[i] == escape and i + 1 < len(text) and text[i + 1] in '"$`\\':
                    word, i = word + text[i + 1].replace("$", "\1"), i + 2
                elif text.startswith("$(", i):
                    end = _closing(text, i + 2)
                    inner.append(text[i + 2 : end - 1])
                    word, i = word + UNKNOWN, end
                else:
                    word, i = word + text[i], i + 1
            i += 1
        elif text.startswith("$(", i):
            end = _closing(text, i + 2)
            inner.append(text[i + 2 : end - 1])
            word, i = (word or "") + UNKNOWN, end
        elif c == "`":  # Bash only: the old form of $( )
            end = text.find("`", i + 1)
            end = len(text) if end < 0 else end
            inner.append(text[i + 1 : end])
            word, i = (word or "") + UNKNOWN, end + 1
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = len(text) if end < 0 else end
        elif c in " \t\r":
            if word is not None:
                yield "word", word, inner
                word, inner = None, []
            i += 1
        elif c in ";|&\n()<>":
            if c in "<>" and word is not None and (word.isdigit() or word == "*"):
                word = None  # the number of a stream, as in 2>
            if word is not None:
                yield "word", word, inner
                word, inner = None, []
            sign = c
            while c in "<>&|" and i + 1 < len(text) and text[i + 1] in "<>&|":
                i += 1
                sign += text[i]
            yield "op", sign, []
            i += 1
        else:
            word, i = (word or "") + c, i + 1
    if word is not None:
        yield "word", word, inner


def _fill(raw, known):
    def value(match):
        return known.get((match[1] or match[2]).lower(), UNKNOWN)

    text = _VARIABLE.sub(value, raw)
    if text == "~" or text.startswith(("~/", "~\\")):
        text = known.get("home", UNKNOWN) + text[1:]
    return re.sub(r"\$(?=[\d@*#?!({])", UNKNOWN, text).replace("\1", "$")


def parse(command, cwd, powershell=False, env=None):
    """The simple commands of a command line in order, those inside $( ) included."""
    known = {name.lower(): value for name, value in (env or {}).items()}
    known["null"] = "/dev/null"
    return _parse(command, cwd, powershell, known)


def _parse(command, cwd, powershell, known):
    text, bodies = (command, []) if powershell else _take_heredocs(command)
    found, folders, words, writes, heredoc, target = [], [], [], [], "", None
    sets = []

    def finish():
        nonlocal words, writes, heredoc, cwd, sets
        while words and words[0].lower() in _KEYWORDS:
            words.pop(0)
        if powershell and words and (first := _PS_FIRST.fullmatch(words[0])):
            of_env = words[0].lower().startswith("$env:")
            if first[2] is not None:
                known[first[1].lower()] = _fill(first[2], known) if len(words) == 1 else UNKNOWN
                if len(words) == 1:
                    sets.append((first[1], known[first[1].lower()], of_env))
                words = [_fill(first[2], known), *words[1:]] if len(words) > 1 else []
            elif words[1:2] == ["="]:
                known[first[1].lower()] = words[2] if len(words) == 3 else UNKNOWN
                if len(words) == 3:
                    sets.append((first[1], words[2], of_env))
                words = words[2:] if len(words) > 3 else []
            else:
                words[0] = _fill(words[0], known)
        while words and not powershell and (assigned := _ASSIGN.fullmatch(words[0])):
            known[assigned[1].lower()] = assigned[2]
            sets.append((assigned[1], assigned[2], True))
            words.pop(0)
        if words[:1] == ["for"] and len(words) > 1:
            known[words[1].lower()] = UNKNOWN  # its list stays, so that the rules see the paths in it
        if words[:1] and words[0] in ("export", "set", "local"):
            for assigned in filter(None, map(_ASSIGN.fullmatch, words[1:])):
                known[assigned[1].lower()] = assigned[2]
        if words or writes or sets:
            found.append(Simple(words, writes, heredoc, cwd, sets))
        if words and words[0].lower() in ("cd", "pushd", "set-location", "sl", "chdir"):
            places = [w for w in words[1:] if not w.startswith("-") or w == "-"]
            cwd = _join(cwd, places[0]) if places and places[0] != "-" else UNKNOWN
        words, writes, heredoc, sets = [], [], "", []

    for kind, raw, inner in _tokens(text, powershell):
        for part in inner:
            found.extend(_parse(part, cwd, powershell, dict(known)))
        if kind == "word":
            # the first word of a PowerShell command may be the name in an assignment: finish() decides
            first = powershell and not words and target is None and _PS_FIRST.fullmatch(raw)
            value = raw if first else _fill(raw, known)
            if target == "write":
                writes.append(value)
            elif target is None:
                words.append(value)
            target = None
        elif raw.startswith("<<"):
            target = "skip"
            heredoc = bodies.pop(0) if raw == "<<" and bodies else heredoc
        elif raw.startswith("<"):
            target = "skip"
        elif ">" in raw:
            target = "skip" if raw.endswith(">&") else "write"
        else:
            target = None
            finish()
            for bracket in raw:  # a `cd` in ( ) ends with it
                if bracket == "(":
                    folders.append(cwd)
                elif bracket == ")" and folders:
                    cwd = folders.pop()
    finish()
    return found


def _join(cwd, place):
    if re.match(r"([A-Za-z]:)?[\\/]", place):
        return place
    return UNKNOWN if UNKNOWN in (cwd + place) else f"{cwd}/{place}"


def unwrap(words):
    """The words without `timeout 60`, `npx -y`, `env A=1` and the like in front."""
    words = list(words)
    while words and words[0].lower() in _WRAPPERS:
        words.pop(0)
        while words and (
            words[0].startswith("-") or re.fullmatch(r"\d+[smh]?", words[0]) or _ASSIGN.fullmatch(words[0])
        ):
            if words.pop(0) in ("-u", "--unset") and words:
                words.pop(0)  # the name that `env -u` removes is not the command
    return words


def removed(simple, names, powershell):
    """The first of the variables `names` that this command takes away from what runs later; "" when none."""
    words = unwrap(simple.words)
    head, arguments = "".join(words[:1]).lower(), words[1:]
    empty = ("", "/dev/null") if powershell else ("",)  # `$null` is read as /dev/null
    gone, again = [name for name, value, of_env in simple.sets if of_env and value in empty], set()
    if powershell and head in ("remove-item", "ri", "rm", "del", "erase", "rd", "rmdir", "clear-item", "cli"):
        paths = ",".join(arguments).split(",")
        gone += [found[1] for path in paths if (found := re.fullmatch(r"env:[\\/]?(.+)", path, re.IGNORECASE))]
    elif not powershell and head == "unset" and "-f" not in arguments:
        gone += [word for word in arguments if not word.startswith("-")]
    elif not powershell and head == "export":
        gone += arguments if "-n" in arguments else [word[:-1] for word in arguments if word.endswith("=")]
    front = simple.words[: len(simple.words) - len(words)] if words and not powershell else []
    if "env" in front:  # `env -u NAME`, `env -i`: what is not set again in the same command is gone
        rest = iter(front[front.index("env") + 1 :])
        for word in rest:
            if word in ("-i", "--ignore-environment", "-"):
                gone.append("*")
            elif word in ("-u", "--unset"):
                gone.append(next(rest, ""))
            elif option := re.fullmatch(r"(?:-u|--unset=)(\w+)", word):
                gone.append(option[1])
            elif (assigned := _ASSIGN.fullmatch(word)) and assigned[2]:
                again.add(assigned[1])
    same = str.lower if powershell else str
    patterns = [same(pattern) for pattern in gone]
    return next(
        (name for name in names if name not in again and any(fnmatch.fnmatchcase(same(name), p) for p in patterns)), ""
    )
