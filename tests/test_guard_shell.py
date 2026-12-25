"""Tests for hooks/guard_shell.py: how a Bash or PowerShell command line is read for the subagent guard. Simple
commands are split on `;`, `&&`, `|`, `&` and newlines; variables are filled from earlier assignments; `cd` moves the
working folder; redirect targets and heredoc bodies are kept apart from the words; wrappers are removed by unwrap().
Pure text work: no files, no processes. Odd input must never raise, because the hook refuses on errors."""

import pytest

from guard_shell import UNKNOWN, parse, unwrap


@pytest.fixture(autouse=True)
def guard_env(monkeypatch, tmp_path):
    # the shell reader reads no file; the environment still points at temp paths, as in every guard test
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(tmp_path / "absent-policy.json"))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD_LOG", str(tmp_path / "log.jsonl"))


def words_of(command, powershell=False, env=None, cwd="/w/app"):
    return [simple.words for simple in parse(command, cwd, powershell, env)]


@pytest.mark.parametrize(
    "command, expected",
    [
        ("ls; python x.py", [["ls"], ["python", "x.py"]]),
        ("a && b || c | d & e\nf", [["a"], ["b"], ["c"], ["d"], ["e"], ["f"]]),
        ("rm x\r\nls", [["rm", "x"], ["ls"]]),  # CRLF line ending
        ("echo 'a;b' \"c && d\"", [["echo", "a;b", "c && d"]]),  # separators inside quotes are text
        ("echo x # rm -rf y", [["echo", "x"]]),  # a comment is not a command
        ("echo a#b", [["echo", "a#b"]]),  # a `#` inside a word is text
    ],
)
def test_bash_splits_simple_commands(command, expected):
    assert words_of(command) == expected


@pytest.mark.parametrize(
    "command, expected",
    [
        ("Get-ChildItem; Remove-Item x", [["Get-ChildItem"], ["Remove-Item", "x"]]),
        ("echo 'a;b' | sort", [["echo", "a;b"], ["sort"]]),
        ("Write-Output x # Remove-Item y", [["Write-Output", "x"]]),
    ],
)
def test_powershell_splits_simple_commands(command, expected):
    assert words_of(command, powershell=True) == expected


@pytest.mark.parametrize(
    "command, powershell, expected",
    [
        ("S=/w/app/tool; python $S/probe.py", False, ["python", "/w/app/tool/probe.py"]),
        ("S=/w/app; python ${S}/x.py", False, ["python", "/w/app/x.py"]),
        ("export S=/w/app; python $S/x.py", False, ["python", "/w/app/x.py"]),
        ("rm -rf $NOPE/x", False, ["rm", "-rf", f"{UNKNOWN}/x"]),  # unknown variable stays unknown
        ("echo '$S'", False, ["echo", "$S"]),  # single quotes do not expand
        ("echo ~/x", False, ["echo", f"{UNKNOWN}/x"]),  # no HOME in the environment: the tilde is unknown
    ],
)
def test_variables_are_filled_or_marked_unknown(command, powershell, expected):
    assert words_of(command, powershell=powershell, env={})[-1] == expected


def test_known_environment_fills_home_and_names_case_insensitively():
    assert words_of("ls ~/notes; cat $HOME/x", env={"HOME": "/h/u"}) == [["ls", "/h/u/notes"], ["cat", "/h/u/x"]]


@pytest.mark.parametrize(
    "command, folders",
    [
        ("cd sub && python x.py", ["/w/app/sub"]),
        ("cd /abs/x; ls", ["/abs/x"]),  # an absolute place replaces the folder
        ("cd $NOPE; rm a", [UNKNOWN]),  # a `cd` to an unknown place makes the folder unknown
        ("cd ..; ls", ["/w/app/.."]),
    ],
)
def test_cd_moves_the_working_folder(command, folders):
    seen = [simple.cwd for simple in parse(command, "/w/app", False, {}) if simple.words[0] != "cd"]
    assert seen == folders


def test_powershell_set_location_moves_the_folder():
    simples = parse("Set-Location sub; Get-ChildItem", "/w/app", True, {})
    assert simples[-1].cwd == "/w/app/sub"


@pytest.mark.parametrize(
    "command, words, writes",
    [
        ("echo x > out.txt", ["echo", "x"], ["out.txt"]),
        ("echo x >> out.txt", ["echo", "x"], ["out.txt"]),
        ("echo x > 'my file.txt'", ["echo", "x"], ["my file.txt"]),
        ("echo x 2>/dev/null", ["echo", "x"], ["/dev/null"]),  # the stream number is no word; the rules skip /dev/null
        ("echo a 2>&1", ["echo", "a"], []),  # a duplicated stream is not a file
        ("cat < in.txt", ["cat"], []),  # an input is not a write
    ],
)
def test_redirect_targets_are_writes_only_for_output(command, words, writes):
    (simple,) = parse(command, "/w/app", False, {})
    assert (simple.words, simple.writes) == (words, writes)


@pytest.mark.parametrize(
    "command, body, heads",
    [
        ("python - <<'E'\nimport os\nE\nls", "import os", ["python", "ls"]),
        ("python - <<'E'\r\nprint(1)\r\nE\r\nls", "print(1)", ["python", "ls"]),  # CRLF body and marker
        ("cat <<-E\n\tx\n\tE\nls", "x", ["cat", "ls"]),  # `<<-` allows a tab before the end marker
        ("cat <<E\nbody", "body", ["cat"]),  # no end marker: the body runs to the end, no crash
    ],
)
def test_heredoc_body_is_data_and_the_command_after_it_still_runs(command, body, heads):
    simples = parse(command, "/w/app", False, {})
    assert body in simples[0].stdin
    assert [simple.words[0] for simple in simples] == heads


def test_heredoc_to_a_file_keeps_the_target_and_the_body_apart():
    (simple,) = parse("cat > n.md <<'E'\nrm -rf x\nE", "/w/app", False, {})
    assert simple.words == ["cat"]
    assert simple.writes == ["n.md"]
    assert simple.stdin == "rm -rf x"


def test_backslash_is_an_escape_in_bash_and_plain_text_in_powershell():
    assert words_of("cat a\\ b") == [["cat", "a b"]]
    assert words_of("Get-Content D:\\Data\\a.md", powershell=True) == [["Get-Content", "D:\\Data\\a.md"]]


@pytest.mark.parametrize(
    "command, powershell, inner",
    [
        ("echo $(rm -rf x)", False, ["rm", "-rf", "x"]),
        ("echo `rm x`", False, ["rm", "x"]),
        ('echo "$(cat app.env)"', False, ["cat", "app.env"]),
        ('echo "$(Remove-Item x)"', True, ["Remove-Item", "x"]),
    ],
)
def test_command_substitution_is_read_as_a_command_too(command, powershell, inner):
    assert inner in words_of(command, powershell=powershell)


@pytest.mark.parametrize(
    "command, expected",
    [
        ("timeout 60 python x", ["python", "x"]),
        ("npx -y wrangler deploy", ["wrangler", "deploy"]),
        ("env A=1 B=2 python x", ["python", "x"]),
        ("sudo nice -n 5 rm x", ["rm", "x"]),
        ("nohup python x", ["python", "x"]),
        ("python x", ["python", "x"]),
    ],
)
def test_unwrap_removes_wrappers_in_front(command, expected):
    assert unwrap(words_of(command)[0]) == expected


@pytest.mark.parametrize(
    "command",
    [
        'echo "unclosed',
        "echo 'unclosed",
        'echo "$(cat x',
        "echo `cat x",
        "",
        "   ",
        "<<E",
        "cat <<E\nbody",
        "\\",
        "#only",
        ";;",
        "&&",
        "|",
        "$(",
        "$((((",
        "echo $(" * 50,
        'git commit -m "x\r\n',
        "cat <<'E'\r\nx\r\n",
        'echo "a\\',
        "echo ${",
        "\x00",
    ],
)
@pytest.mark.parametrize("powershell", [False, True])
def test_odd_input_is_read_without_an_error(command, powershell):
    assert isinstance(parse(command, "/w/app", powershell, {}), list)


def test_quoted_command_name_is_one_word():
    assert words_of('"rm" -rf x') == [["rm", "-rf", "x"]]


@pytest.mark.parametrize("command", ['echo "<<X"\nls', "cat <<<x\nls"])
def test_angle_brackets_in_quotes_or_here_strings_do_not_hide_the_next_line(command):
    assert [simple.words[0] for simple in parse(command, "/w/app", False, {})][-1] == "ls"


def test_arithmetic_shift_does_not_hide_the_next_line():
    assert [simple.words[0] for simple in parse("echo $((1<<n))\nls", "/w/app", False, {})][-1] == "ls"


def test_powershell_environment_variable_is_known_after_assignment():
    assert words_of('$env:P = "x"; Remove-Item $env:P/a.txt', powershell=True)[-1] == ["Remove-Item", "x/a.txt"]
