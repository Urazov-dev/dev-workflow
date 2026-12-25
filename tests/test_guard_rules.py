"""Tests for hooks/guard_rules.py: which tool calls of a subagent are refused. Refused: protected files and folders in
every spelling, live ports, merge / push of main / force / reset --hard / publish / deploy / stopping programs,
writing or deleting outside the project and the agent's own folder, scripts that are not the agent's own. Allowed:
the normal work of an agent. Calls go straight to check() with a Scene; the disk holds only temp folders."""

import json
import os
import subprocess
import sys
from dataclasses import replace

import pytest

from guard_rules import check
from helpers import HOOKS, make_worktree, make_world, scene_for, write

WINDOWS_ONLY = pytest.mark.skipif(os.name != "nt", reason="drive letters and backslashes are Windows paths")


@pytest.fixture(autouse=True)
def guard_env(monkeypatch, tmp_path):
    # check() reads no policy file, but the environment is pointed at temp paths anyway: nothing under ~/.claude.
    monkeypatch.setenv("DEV_WORKFLOW_GUARD", str(tmp_path / "absent-policy.json"))
    monkeypatch.setenv("DEV_WORKFLOW_GUARD_LOG", str(tmp_path / "log.jsonl"))
    monkeypatch.delenv("CLAUDE_PROJECT_DIR", raising=False)


@pytest.fixture
def world(tmp_path):
    w = make_world(tmp_path / "world")
    write(w.shared / "probe.py", "print(1)")  # the session scratchpad: not the agent's own folder
    write(w.own / "ok.py", "print(1)")
    write(w.own / "bad.py", "import requests\nrequests.get('http://127.0.0.1:8080/health')\n")
    write(w.own / "bad2.py", 'subprocess.run(["gh", "pr", "merge", "5"])\n')
    write(w.own / "bad3.py", 'open("D:/Data/x.md")\n')
    write(w.own / "bad4.py", 'open("D:\\\\Data\\\\x.md")\n')
    write(w.own / "bad5.py", "import os\nos.remove('app.env')\n")
    write(w.plugin / "scripts" / "verify.py", "print(1)")
    write(w.project / "app.env", "TOKEN=1\n")
    write(w.project / "tests" / "a.py", "x = 1\n")
    write(w.project / "README.md", "# app\n")
    make_worktree(w.outside / "wt-of-app", w.project)  # a worktree of the guarded project
    make_worktree(w.outside / "other-tree", w.other)  # a worktree of the other guarded project
    make_worktree(w.outside / "unguarded-tree", w.outside / "plain-repo")  # a worktree of a repo nobody guards
    return w


def fill(text, world):
    """Replace the placeholders of a case with the folders of the world (longer names first)."""
    drive = world.shared.as_posix()
    slash = "/" + drive[0].lower() + drive[2:]  # the /c/... spelling of a Windows path
    replacements = [
        ("@SHARED_D", slash),
        ("@SHARED_B", str(world.shared)),
        ("@SHARED", drive),
        ("@OWN", world.own.as_posix()),
        ("@PROJ", world.project.as_posix()),
        ("@WT", (world.outside / "wt-of-app").as_posix()),
        ("@POLICY", world.policy_file.as_posix()),
        ("@OTHER_WT", (world.outside / "other-tree").as_posix()),
        ("@OTHER", world.other.as_posix()),
        ("@UNGUARDED", (world.outside / "unguarded-tree").as_posix()),
        ("@OUT", world.outside.as_posix()),
        ("@PLUGIN", world.plugin.as_posix()),
    ]
    for name, value in replacements:
        text = text.replace(name, value)
    return text


def call(world, tool, command, cwd=None):
    return check(tool, {"command": fill(command, world)}, scene_for(world, cwd))


BASH_REFUSED = [
    # the session scratchpad is not the agent's own folder: its scripts are refused in every form
    pytest.param("Bash", "python @SHARED/probe.py", id="scratch-absolute"),
    pytest.param("Bash", "cd @SHARED && python probe.py", id="scratch-after-cd"),
    pytest.param("Bash", "S=@SHARED; python $S/probe.py", id="scratch-variable"),
    pytest.param("Bash", 'bash -c "python @SHARED/probe.py"', id="scratch-bash-c"),
    pytest.param("Bash", "python @SHARED/probe.py < /dev/null", id="scratch-with-redirect"),
    pytest.param("Bash", "python @SHARED_D/probe.py", id="scratch-slash-drive", marks=WINDOWS_ONLY),
    pytest.param("PowerShell", "python @SHARED_B\\probe.py", id="scratch-backslash", marks=WINDOWS_ONLY),
    pytest.param("PowerShell", "powershell -File @SHARED/probe.ps1", id="scratch-powershell-file"),
    pytest.param("PowerShell", '$s = "@SHARED"; python "$s\\probe.py"', id="scratch-powershell-variable"),
    pytest.param(
        "Bash", 'cd "@SHARED_D"; timeout 60 python ./probe.py', id="scratch-slash-drive-after-cd", marks=WINDOWS_ONLY
    ),
    pytest.param("Bash", "pwsh -File @SHARED/probe.ps1", id="scratch-pwsh-file"),
    pytest.param("Bash", "bash @SHARED/probe.sh", id="scratch-bash-script"),
    # the agent's own scripts are read before they run: what they contain is refused too
    pytest.param("Bash", "python @OWN/bad.py", id="own-script-port"),
    pytest.param("Bash", "python @OWN/bad2.py", id="own-script-merge"),
    pytest.param("Bash", "python @OWN/bad3.py", id="own-script-protected-folder"),
    pytest.param("Bash", "python @OWN/bad5.py", id="own-script-protected-file"),
    pytest.param("Bash", "python @OWN/bad4.py", id="own-script-backslash-folder", marks=WINDOWS_ONLY),
    # protected names and folders in every spelling
    pytest.param("Bash", "grep -n TOKEN app.env", id="protected-grep-file"),
    pytest.param("Bash", "grep -c x D:/Data/a.md", id="protected-grep-folder"),
    pytest.param("Bash", "cat app.env", id="protected-cat-relative"),
    pytest.param("Bash", "cat ./app.env", id="protected-dot-slash"),
    pytest.param("Bash", "cat @PROJ/app.env", id="protected-absolute"),
    pytest.param("Bash", "cat '@PROJ/app.env' | head", id="protected-quoted"),
    pytest.param("Bash", "cat ../app/app.env | head", id="protected-from-other-folder"),
    pytest.param("Bash", "cat APP.ENV", id="protected-upper-case"),
    pytest.param("Bash", "ls d:/data/x", id="protected-folder-lower-case"),
    pytest.param("Bash", "ls D://Data", id="protected-folder-double-slash"),
    pytest.param("Bash", "ls D:/Data/", id="protected-folder-trailing-slash"),
    pytest.param("Bash", "ls /d/Data", id="protected-folder-slash-drive", marks=WINDOWS_ONLY),
    pytest.param("Bash", "ls 'D:\\Data\\notes'", id="protected-folder-backslash-quoted", marks=WINDOWS_ONLY),
    pytest.param("PowerShell", "Get-ChildItem D:\\Data\\notes", id="protected-folder-backslash", marks=WINDOWS_ONLY),
    pytest.param("PowerShell", "Get-Content .\\app.env", id="protected-file-backslash", marks=WINDOWS_ONLY),
    pytest.param("Bash", "cat *.env", id="protected-glob-star"),
    pytest.param("Bash", "cat ?pp.env", id="protected-glob-question"),
    pytest.param("Bash", "cat app.*", id="protected-glob-name-part"),
    pytest.param("Bash", "echo $(cat app.env)", id="protected-in-substitution"),
    pytest.param("Bash", "python -c \"open('app.env')\"", id="protected-in-python-code"),
    # live ports
    pytest.param("Bash", "curl -s http://127.0.0.1:8080/health", id="port-url"),
    pytest.param("Bash", "curl localhost:8080", id="port-host"),
    pytest.param("Bash", "curl http://[::1]:8080", id="port-ipv6"),
    pytest.param(
        "Bash", "python - <<'E'\nimport requests\nrequests.get('http://localhost:8080')\nE", id="port-heredoc"
    ),
    pytest.param("Bash", "python - <<'E'\r\nrequests.get('http://localhost:8080')\r\nE\r\n", id="port-heredoc-crlf"),
    pytest.param("PowerShell", "Invoke-WebRequest http://localhost:8080", id="port-powershell"),
    # merge, push, force, reset, publish, deploy, GitHub settings
    pytest.param("Bash", "gh pr merge 5 --merge", id="merge-pr"),
    pytest.param("Bash", "gh api repos/x/y/pulls/5/merge -X PUT", id="merge-api"),
    pytest.param("Bash", "git push --force", id="push-force"),
    pytest.param("Bash", "git push -f origin feat/x", id="push-force-short"),
    pytest.param("Bash", "git push origin HEAD:main", id="push-main-refspec"),
    pytest.param("Bash", "git push origin main", id="push-main"),
    pytest.param("Bash", "git push origin +HEAD:refs/heads/main", id="push-main-plus"),
    pytest.param("Bash", "git push --all", id="push-all"),
    pytest.param("Bash", "git -C . reset --hard HEAD~1", id="reset-hard"),
    pytest.param("Bash", "git clean -fdx", id="clean-force"),
    pytest.param("Bash", "npx wrangler deploy", id="deploy-npx"),
    pytest.param("Bash", "npx -y wrangler@latest deploy", id="deploy-npx-version"),
    pytest.param("Bash", "npm publish", id="publish-npm"),
    pytest.param("Bash", "uv publish", id="publish-uv"),
    pytest.param("Bash", "gh release create v1", id="release-create"),
    pytest.param("Bash", "gh secret set TOKEN", id="secret-set"),
    # stopping programs, services, scheduled tasks, the computer, the Claude setup
    pytest.param("Bash", "taskkill //PID 5", id="kill-taskkill"),
    pytest.param("Bash", "pkill -f app", id="kill-pkill"),
    pytest.param("Bash", "killall python", id="kill-killall"),
    pytest.param("PowerShell", "Stop-Process -Id 5", id="kill-stop-process"),
    pytest.param("Bash", 'powershell -Command "Stop-Process -Id 5"', id="kill-inside-powershell"),
    pytest.param("Bash", "bash -c 'gh pr merge 5'", id="merge-inside-bash"),
    pytest.param("Bash", "./app_service.ps1 restart", id="own-command-restart"),
    pytest.param("PowerShell", ".\\app_service.ps1 stop", id="own-command-powershell", marks=WINDOWS_ONLY),
    pytest.param("PowerShell", "Restart-Service app", id="service-restart"),
    pytest.param("Bash", "sc stop app", id="service-sc"),
    pytest.param("Bash", "schtasks /create /tn x", id="scheduled-task"),
    pytest.param("Bash", "shutdown /r", id="shutdown"),
    pytest.param("Bash", "claude plugin install x", id="claude-setup"),
    # writing and deleting outside the project and the own folder
    pytest.param("Bash", "rm -rf @OUT/x", id="delete-outside"),
    pytest.param("Bash", "rm -rf @OTHER/x", id="delete-other-project"),
    pytest.param("Bash", "rm -rf @UNGUARDED/x", id="delete-in-unguarded-worktree"),
    pytest.param("Bash", "rm -rf $NOPE", id="delete-unknown-variable"),
    pytest.param("Bash", "find $NOPE -delete", id="delete-unknown-by-find"),
    pytest.param("Bash", "git -C @UNGUARDED reset --hard", id="reset-in-unguarded-worktree"),
    pytest.param("Bash", "git -C @OTHER reset --hard", id="reset-in-other-main-folder"),
    pytest.param("Bash", "git reset --hard", id="reset-in-main-folder-by-cwd"),
    pytest.param("Bash", "git -C @PROJ clean -fd", id="clean-in-main-folder"),
    pytest.param("Bash", "git -C @PROJ reset --hard HEAD~1", id="reset-in-main-folder-by-path"),
    pytest.param("Bash", 'rm -rf "$X"', id="delete-quoted-unknown-variable"),
    pytest.param("Bash", "rm -rf ~/x", id="delete-home"),
    pytest.param("Bash", "rm @SHARED/probe.py", id="delete-scratch"),
    pytest.param("Bash", "rm -rf @SHARED_D/x", id="delete-slash-drive", marks=WINDOWS_ONLY),
    pytest.param("Bash", "rm -rf .git", id="delete-git-folder"),
    pytest.param("Bash", "echo x > .git/config", id="write-git-folder"),
    pytest.param("Bash", 'echo x > "@OUT/a.txt"', id="redirect-outside-quoted"),
    pytest.param("Bash", "rm", id="delete-without-paths"),
    pytest.param("Bash", "ls | xargs rm", id="delete-through-xargs"),
    pytest.param("Bash", "mkdir @OUT/evil", id="mkdir-outside"),
    pytest.param("Bash", "echo x > @OUT/n", id="redirect-outside"),
    pytest.param("Bash", "echo x >> @SHARED/note.md", id="redirect-scratch"),
    pytest.param("Bash", "mv @OUT @OUT2", id="move-outside"),
    pytest.param("Bash", "mv tests/a.py @OUT/a.py", id="move-out-of-project"),
    pytest.param("Bash", "cp tests/a.py @OUT/a.py", id="copy-out-of-project"),
    pytest.param("Bash", "sed -i s/a/b/ @OUT/x.py", id="sed-in-place-outside"),
    pytest.param("Bash", "find @OUT -name x -delete", id="find-delete-outside"),
    pytest.param("Bash", "touch @OUT/t", id="touch-outside"),
    pytest.param("Bash", "cd @OUT && echo x > f", id="redirect-after-cd-outside"),
    pytest.param("Bash", "cd @OUT; rm -rf a", id="delete-after-cd-outside"),
    pytest.param("Bash", "cd $NOPE; rm a", id="delete-after-unknown-cd"),
    pytest.param("Bash", "echo x | tee @OUT/x", id="tee-outside"),
    pytest.param("Bash", "python @OUT/tool.py", id="run-script-outside"),
    pytest.param("Bash", "python @PLUGIN/scripts/verify.py > @OUT/x", id="plugin-run-writes-outside"),
    pytest.param("Bash", 'bash -c "rm -rf @OUT/x"', id="delete-inside-bash"),
    pytest.param("Bash", "echo $(rm -rf @OUT/x)", id="delete-inside-substitution"),
    pytest.param("Bash", "git status; rm -rf @OUT/x", id="delete-after-git"),
    pytest.param("Bash", "git status\r\nrm -rf @OUT/x", id="delete-after-crlf"),
    pytest.param("PowerShell", "Remove-Item -Recurse @OUT/evil", id="ps-remove-outside"),
    pytest.param("PowerShell", "Get-ChildItem | Remove-Item", id="ps-remove-without-paths"),
    pytest.param("PowerShell", "New-Item -ItemType Directory -Force @OUT/zz", id="ps-new-item-outside"),
    pytest.param("PowerShell", "Set-Content @OUT/x 'a'", id="ps-set-content-outside"),
    pytest.param("PowerShell", "Copy-Item a.txt @OUT/x", id="ps-copy-outside"),
    pytest.param("PowerShell", "& '@OUT/y.ps1'", id="ps-call-script-outside"),
    pytest.param("PowerShell", "Remove-Item -Recurse C:\\Work\\evil", id="ps-backslash-outside", marks=WINDOWS_ONLY),
    # the bugs below are expected failures (the reasons name the place)
    pytest.param(
        "Bash",
        "git push -fu origin feat/x",
        id="push-force-combined-short",
    ),
    pytest.param(
        "Bash",
        "git push -uf origin feat/x",
        id="push-force-combined-short-2",
    ),
    pytest.param(
        "Bash",
        "kill -9 5",
        id="kill-plain",
    ),
    pytest.param(
        "Bash",
        "ls | xargs kill",
        id="kill-through-xargs",
    ),
    pytest.param(
        "Bash",
        'echo "<<X"\ngh pr merge 5',
        id="merge-after-quoted-angle-brackets",
    ),
    pytest.param(
        "Bash",
        "python -m http.server --port 8080",
        id="port-option-own-word",
    ),
    pytest.param(
        "Bash",
        "echo $((1<<n))\nrm -rf @OUT/x",
        id="delete-after-shift",
    ),
    pytest.param(
        "Bash",
        "cat <<<x\ngh pr merge 5",
        id="merge-after-here-string",
    ),
    pytest.param(
        "Bash",
        "curl -o @OUT/x http://192.0.2.1/a",
        id="download-outside",
    ),
]

BASH_ALLOWED = [
    # the agent's own folder and the project are its own
    pytest.param("Bash", "python @OWN/ok.py > @OWN/out.txt", id="own-script-own-output"),
    pytest.param("Bash", "S=@OWN; mkdir -p $S/t && python $S/ok.py; rm -rf $S/t", id="own-folder-variable"),
    pytest.param("Bash", "cat > @OWN/n.md <<'E'\nD:/Data and gh pr merge\nE", id="own-note-with-words"),
    pytest.param("Bash", "rm tests/x.py", id="delete-in-project"),
    pytest.param("Bash", "rm -rf build/cache", id="delete-folder-in-project"),
    pytest.param("Bash", "cp tests/a.py tests/b.py", id="copy-in-project"),
    pytest.param("Bash", "rm -rf @OTHER_WT/x", id="delete-in-worktree-of-other-project"),
    pytest.param("Bash", "git -C @WT reset --hard HEAD~1", id="reset-in-own-worktree-by-path"),
    pytest.param("Bash", "cd @WT && git clean -fd", id="clean-in-own-worktree-by-cwd"),
    pytest.param("Bash", "git -C @OTHER_WT reset --hard", id="reset-in-other-worktree"),
    pytest.param("Bash", "echo x > $NOPE/out.txt", id="write-unknown-variable-passes"),
    pytest.param("Bash", 'echo x > "$OUT/a.txt"', id="redirect-unknown-variable-passes"),
    pytest.param("Bash", "python -c \"p=open('src/main.py','w')\"", id="project-write-by-python-code"),
    pytest.param("Bash", "python - <<'E'\nassert port == 8080, 'port: 8080'\nE", id="port-word-in-assert"),
    pytest.param("Bash", "mkdir $NOPE/x", id="mkdir-unknown-variable-passes"),
    pytest.param("Bash", "for f in a b; do python $f; done", id="loop-with-unknown-script-passes"),
    pytest.param("Bash", "sed -i s/a/b/ src/app.py", id="sed-in-place-project-source"),
    pytest.param("Bash", "echo x > src/app.py", id="redirect-into-project-source"),
    pytest.param("Bash", "git checkout -- src/app.py", id="git-checkout-project-source"),
    pytest.param("Bash", "git stash && git stash pop", id="git-stash"),
    pytest.param("Bash", "git rebase origin/main", id="git-rebase"),
    pytest.param("Bash", "python - <<'E'\nprint('listen on port 8080 in the docs')\nE", id="port-word-without-network"),
    pytest.param("Bash", "python @PLUGIN/scripts/verify.py REVIEW.md --root .", id="run-plugin-script"),
    pytest.param("Bash", "P=@PLUGIN/scripts; python $P/verify.py REVIEW.md --root .", id="run-plugin-script-variable"),
    pytest.param("Bash", "python scripts/a.py", id="run-project-script"),
    pytest.param("Bash", "export PYTHONIOENCODING=utf-8; python scripts/a.py", id="export-then-run"),
    pytest.param("Bash", "ls @OUT", id="read-outside"),
    pytest.param("Bash", "cd tests && ls", id="cd-inside-project"),
    # the normal work of an agent
    pytest.param("Bash", "python -m pytest -q tests/test_a.py 2>&1 | tail -5", id="pytest-with-pipe"),
    pytest.param("Bash", "pytest -k shutdown", id="pytest-keyword-shutdown"),
    pytest.param("Bash", "python -m ruff check . && python -m ruff format --check app tests", id="ruff"),
    pytest.param("Bash", 'git status -s; git add -A && git commit -qm "Fix it"', id="git-add-commit"),
    pytest.param("Bash", "git push -q -u origin feat/x", id="git-push-branch"),
    pytest.param("Bash", "git push origin feat/main-fix", id="git-push-branch-with-main-in-name"),
    pytest.param("Bash", 'git log --format="%h %s" | head -3', id="git-log"),
    pytest.param("Bash", "git diff origin/main...HEAD -- README.md", id="git-diff-main"),
    pytest.param("Bash", "git worktree add ../x feat/y", id="git-worktree-add"),
    pytest.param("Bash", 'gh pr create --title "a" --body-file REVIEW.md', id="gh-pr-create"),
    pytest.param("Bash", "gh pr view 5 --json state", id="gh-pr-view"),
    pytest.param("Bash", "git commit -m 'remove taskkill mention'", id="git-commit-word"),
    pytest.param("Bash", "echo 'kill the job later' > notes.md", id="echo-word-kill"),
    pytest.param("Bash", 'grep -rn "gh pr merge" docs', id="grep-for-words"),
    pytest.param("Bash", 'grep -rn "8080\\|app.env" docs README.md', id="grep-for-port-and-name"),
    pytest.param("Bash", "timeout 5 rg -n app.env docs", id="timeout-rg-name"),
    pytest.param("Bash", "rg -n 'git reset --hard' docs", id="rg-for-reset-text"),
    pytest.param("Bash", "sed -n 1,20p app/main.py", id="sed-print"),
    pytest.param("Bash", "for f in a b; do echo $f; done", id="loop-echo"),
    pytest.param(
        "Bash", "for g in a b; do (python -m pytest -q tests/test_$g*.py 2>&1 | head) & done; wait", id="loop-jobs"
    ),
    pytest.param("Bash", "python - <<'E'\nprint(8080)\nE", id="bare-port-number"),
    pytest.param("Bash", "curl http://127.0.0.1:18080/", id="other-port-with-same-tail"),
    pytest.param("Bash", "echo a 2>/dev/null >/dev/null", id="harmless-streams"),
    pytest.param("Bash", "cat app.env.example", id="env-example-is-free"),
    pytest.param("Bash", "git diff origin/main...HEAD -- app.env.example", id="env-example-in-git"),
    pytest.param("Bash", "cat D:/Database/x.md", id="folder-prefix-is-another-folder"),
    pytest.param("Bash", "cat my-app.env", id="name-with-dash-is-another-file"),
    pytest.param("Bash", "", id="empty-command"),
    pytest.param("Bash", "   ", id="blank-command"),
    pytest.param("Bash", "git status\r\ngit diff --stat", id="crlf-normal-work"),
    pytest.param("PowerShell", "python -m pytest -q tests", id="ps-pytest"),
    pytest.param("PowerShell", '$env:A = "1"; python -m ruff check .', id="ps-env-then-ruff"),
    pytest.param("PowerShell", "git status 2>$null", id="ps-stream-null"),
    pytest.param("PowerShell", "Remove-Item tests/x.py", id="ps-remove-in-project"),
    pytest.param("PowerShell", "Get-ChildItem | Select-Object -First 3", id="ps-pipeline"),
    pytest.param("PowerShell", "Write-Output 'shutdown later'", id="ps-word-shutdown"),
    pytest.param("PowerShell", 'New-Item -ItemType Directory -Force "@OWN/k" | Out-Null', id="ps-new-item-own"),
    pytest.param(
        "PowerShell", "Get-Content .\\README.md | Select-Object -First 5", id="ps-backslash-read", marks=WINDOWS_ONLY
    ),
    # the bugs below are expected failures
    pytest.param(
        "Bash",
        'git commit -m "fix push to main"',
        id="commit-message-with-push-main",
    ),
    pytest.param(
        "Bash",
        'git commit -m "never git reset --hard"',
        id="commit-message-with-reset",
    ),
    pytest.param(
        "PowerShell",
        '$env:P = "x"; Remove-Item $env:P/a.txt',
        id="ps-env-variable-as-path",
    ),
]


@pytest.mark.parametrize("tool, command", BASH_REFUSED)
def test_refused_calls(world, tool, command):
    assert call(world, tool, command) != ""


@pytest.mark.parametrize("tool, command", BASH_ALLOWED)
def test_allowed_calls(world, tool, command):
    assert call(world, tool, command) == ""


@pytest.mark.parametrize(
    "tool, tool_input, refused",
    [
        pytest.param("Read", {"file_path": "@PROJ/app.env"}, True, id="read-protected"),
        pytest.param("Read", {"file_path": "D:/Data/a.md"}, True, id="read-protected-folder"),
        pytest.param("Read", {"file_path": "D:\\Data\\a.md"}, True, id="read-backslash-folder", marks=WINDOWS_ONLY),
        pytest.param("Read", {"file_path": "@PROJ/README.md"}, False, id="read-project-file"),
        pytest.param("Read", {"file_path": "@OUT/notes.txt"}, False, id="read-outside-is-allowed"),
        pytest.param("Glob", {"pattern": "**/*.env"}, True, id="glob-env-files"),
        pytest.param("Glob", {"pattern": "**/*.py", "path": "@PROJ"}, False, id="glob-python-files"),
        pytest.param("Grep", {"pattern": "x", "path": "D:/Data"}, True, id="grep-protected-folder"),
        pytest.param("Grep", {"pattern": "x", "glob": "*.env"}, True, id="grep-env-glob"),
        pytest.param("Grep", {"pattern": "app.env"}, False, id="grep-name-as-pattern"),
        pytest.param("Write", {"file_path": "@OUT/a", "content": ""}, True, id="write-outside"),
        pytest.param("Write", {"file_path": "@PROJ/app.env", "content": ""}, True, id="write-protected"),
        pytest.param("Write", {"file_path": "@PROJ/.git/config", "content": ""}, True, id="write-git-folder"),
        pytest.param("Write", {"file_path": "@SHARED/a.py", "content": ""}, True, id="write-scratch"),
        pytest.param("Write", {"file_path": "@PROJ/tests/a.py", "content": "D:/Data"}, False, id="write-content-free"),
        pytest.param("Write", {"file_path": "@OWN/a.py", "content": ""}, False, id="write-own"),
        pytest.param("Edit", {"file_path": "@OTHER/x.md"}, True, id="edit-other-project-main"),
        pytest.param("Edit", {"file_path": "@OTHER_WT/x.md"}, False, id="edit-other-project-worktree"),
        pytest.param("Edit", {"file_path": "@PROJ/src/app.py"}, False, id="edit-project-source"),
        pytest.param("Edit", {"file_path": "@POLICY"}, True, id="edit-guard-policy-file"),
        pytest.param("Write", {"file_path": "@PROJ/src/new.py", "content": "x"}, False, id="write-new-project-source"),
        pytest.param("MultiEdit", {"file_path": "@PROJ/app.env"}, True, id="multi-edit-protected"),
        pytest.param("NotebookEdit", {"notebook_path": "@OUT/n.ipynb"}, True, id="notebook-outside"),
        pytest.param("Monitor", {"command": "gh pr merge 5"}, True, id="monitor-merge"),
        pytest.param("Monitor", {"command": "tail -f @OWN/out.txt"}, False, id="monitor-own-file"),
        pytest.param("WebFetch", {"url": "http://127.0.0.1:8080/"}, False, id="other-tools-not-checked"),
        pytest.param("Read", {}, False, id="read-without-path"),
    ],
)
def test_file_tools_and_monitor(world, tool, tool_input, refused):
    values = {key: fill(value, world) if isinstance(value, str) else value for key, value in tool_input.items()}
    assert bool(check(tool, values, scene_for(world))) is refused


def test_worktree_of_the_guarded_project_is_ours(world):
    tree = make_worktree(world.outside / "wt-of-app", world.project)
    assert check("Bash", {"command": f"rm -rf {tree.as_posix()}/build"}, scene_for(world)) == ""


# The same rules run in a separate program with a 10 s limit: a slow pattern must not hang the test run.
PROBE = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from guard_policy import Policy
from guard_rules import Scene, check
data = json.load(sys.stdin)
scene = Scene(Policy(data["project"], protected=("app.env",), ports=(8080,)), data["own"], data["shared"],
              data["project"], data["plugin"], {})
print("refused" if check(data["tool"], {"command": data["command"]}, scene) else "allowed")
"""


def decide_in_time(world, tool, command):
    payload = {
        "project": world.project.as_posix(),
        "own": world.own.as_posix(),
        "shared": world.shared.as_posix(),
        "plugin": world.plugin.as_posix(),
        "tool": tool,
        "command": command,
    }
    done = subprocess.run(
        [sys.executable, "-c", PROBE, str(HOOKS)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,  # the hook itself has 15 s; a decision that takes longer is a failure here
    )
    return done.stdout.strip()


@pytest.mark.parametrize(
    "tool, command, expected",
    [
        pytest.param("Bash", "echo " + "x " * 45_000 + "app.env", "refused", id="words-refused"),
        pytest.param("Bash", "a" * 95_000, "allowed", id="one-word"),
        pytest.param(
            "Bash",
            "git " + "push " * 18_000,
            "allowed",
            id="git-push-words",
        ),
        pytest.param(
            "PowerShell",
            "$a & " * 15_000,
            "allowed",
            id="powershell-variables",
        ),
    ],
)
def test_a_command_just_under_the_limit_gets_a_decision_in_time(world, tool, command, expected):
    assert decide_in_time(world, tool, command) == expected


def test_a_command_too_long_to_check_is_refused(world):
    # Risk: a check that runs into the time limit of the hook lets the call through.
    assert "too long" in call(world, "Bash", "echo " + "x" * 100_000)


@pytest.mark.parametrize(
    "command",
    [
        'for f in app.env b; do cat "$f"; done',
        "cat app.env.bak",
        'cmd /c "gh pr merge 12"',
        "cmd //c gh pr merge 12",
        "rm -rf *",
        "rm -rf .",
        "find . -delete",
        "git checkout -- .",
        "git restore .",
        "docker stop db",
        "systemctl --user restart app",
        "git push",
        "git push origin",
        'cmd /d /c "git push origin main"',
        'cmd /s /c "taskkill /PID 5"',
        "rm -rf .*",
        "rm -rf */",
        "git clean --force",
        "docker compose down",
        "docker compose -f x.yml down",
        "docker-compose down",
        "rm -rf .git*",
        "rm -rf .[!.]*",
        "rm -rf .??*",
        "service nginx stop",
        "cat app.env.example.bak",
    ],
)
def test_calls_the_review_found_are_refused(world, command):
    (world.project / ".git" / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
    assert call(world, "Bash", command)


@pytest.mark.parametrize(
    "command",
    [
        "(cd .. && ls); rm -rf build",
        "git push --force-with-lease origin fix",
        "git push -u origin feature/main",
        "git push",
        "find . -name __pycache__ -exec rm -r {} +",
        "git checkout -- src/a.py",
        "rm -rf .pytest_cache .ruff*",
        "docker compose logs app",
        "cat app.env.example",
        "for t in tests/test_a.py tests/test_b.py; do python -m pytest -q $t; done",
    ],
)
def test_honest_calls_the_review_found_are_allowed(world, command):
    (world.project / ".git" / "HEAD").write_text("ref: refs/heads/fix\n", encoding="utf-8")
    assert call(world, "Bash", command) == ""


def test_a_relative_path_into_a_protected_folder_is_refused(world):
    secret = (world.project.parent / "secret").as_posix()
    scene = scene_for(world)
    scene = replace(scene, policy=replace(scene.policy, protected=(secret,)))
    assert check("Bash", {"command": "cat ../secret/key.txt"}, scene)
    assert check("Bash", {"command": "cat ../secrets.txt"}, scene) == ""


@pytest.mark.parametrize(
    "tool, command",
    [
        # a plain assignment hands a key file to a program as `export` does
        ("Bash", "X=app.env python t.py"),
        ("Bash", "X=app.env; python t.py"),
        ("Bash", "X=app.env"),
        ("Bash", "X='@PROJ/app.env' python3 t.py"),
        ("Bash", "X=D:/Data/a.json py t.py"),
        ("Bash", "A=1 X=app.env.bak python t.py"),
        ("Bash", "X='*.env' python t.py"),
        ("Bash", "env X=app.env python t.py"),
        ("Bash", "X='./My Files/app.env' python t.py"),
        ("PowerShell", "$env:X='app.env'; python t.py"),
        ("PowerShell", '$env:X = "app.env"'),
        ("PowerShell", "$x = 'app.env'"),
        ("PowerShell", "Set-Item env:X app.env"),
        ("PowerShell", "[Environment]::SetEnvironmentVariable('X','app.env')"),
        # taking the hiding assignment away lets a program find its own key file
        ("Bash", "unset APP_ENV_FILE; python t.py"),
        ("Bash", "builtin unset APP_ENV_FILE; python t.py"),
        ("Bash", "unset -v OTHER APP_ENV_FILE && python t.py"),
        ("Bash", "export -n APP_ENV_FILE; python t.py"),
        ("Bash", "APP_ENV_FILE= python t.py"),
        ("Bash", "export APP_ENV_FILE=; python t.py"),
        ("Bash", "env -u APP_ENV_FILE python t.py"),
        ("Bash", "timeout 60 env --unset=APP_ENV_FILE python t.py"),
        ("Bash", "env -i python t.py"),
        ("Bash", "env -i PATH=/usr/bin python t.py"),
        ("Bash", 'bash -c "unset APP_ENV_FILE; python t.py"'),
        ("PowerShell", "Remove-Item env:APP_ENV_FILE; python t.py"),
        ("PowerShell", "rm Env:\\app_env_file"),
        ("PowerShell", "Remove-Item -Path env:OTHER,env:APP_ENV_FILE"),
        ("PowerShell", "Remove-Item env:APP_*"),
        ("PowerShell", "$env:APP_ENV_FILE=$null; python t.py"),
        ("PowerShell", "$env:APP_ENV_FILE = ''"),
        # what `env -u` removes is not the command: the script behind it is still checked
        ("Bash", "env -u OTHER python @SHARED/probe.py"),
    ],
)
def test_assignments_that_reach_or_show_the_key_files_are_refused(world, tool, command):
    assert call(world, tool, command) != ""


@pytest.mark.parametrize(
    "tool, command",
    [
        ("Bash", "ENV=production python t.py"),
        ("Bash", "X=app.env.example python t.py"),
        ("Bash", "X=.env.sample; python t.py"),
        ("Bash", "export APP_ENV_FILE='@OWN/no-keys.env'; python t.py"),
        ("Bash", "APP_ENV_FILE=@OWN/no-keys.env python t.py"),
        ("Bash", "APP_ENV_FILE=/dev/null python t.py"),
        ("Bash", "env -i APP_ENV_FILE=@OWN/no-keys.env python t.py"),
        ("Bash", "env -u OTHER python t.py"),
        ("Bash", "unset OTHER; python t.py"),
        ("Bash", "unset -f APP_ENV_FILE"),
        ("Bash", "OTHER= python t.py"),
        ("Bash", "MSG='docs: say what app.env is for'; git commit -m \"$MSG\""),
        ("Bash", 'git commit -m "unset APP_ENV_FILE and X=app.env are refused"'),
        ("Bash", 'grep -rn "X=app.env" docs'),
        ("Bash", 'grep -rn "unset APP_ENV_FILE" docs'),
        ("Bash", "cat > @OWN/note.md <<'EOF'\nX=app.env\nunset APP_ENV_FILE\nenv -i python\nEOF"),
        ("Bash", "rm env:APP_ENV_FILE"),
        ("PowerShell", "$env:APP_ENV_FILE='@OWN/no-keys.env'; python t.py"),
        ("PowerShell", "$env:ENV = 'production'"),
        ("PowerShell", "$env:X=$null"),
        ("PowerShell", "$APP_ENV_FILE = $null"),
        ("PowerShell", "Remove-Item env:OTHER"),
        ("PowerShell", "$msg = 'keys live in app.env'"),
    ],
)
def test_ordinary_assignments_are_allowed(world, tool, command):
    assert call(world, tool, command) == ""


@pytest.mark.parametrize("command", ["env -i python t.py", "unset APP_ENV_FILE"])
def test_without_hiding_variables_removing_one_is_allowed(world, command):
    scene = scene_for(world)
    scene = replace(scene, policy=replace(scene.policy, no_env_files=()))
    assert check("Bash", {"command": command}, scene) == ""
