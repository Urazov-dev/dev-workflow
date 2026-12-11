---
name: prune-tests
description: One-off cleanup of a project's existing tests down to the test rules of the dev-workflow plugin - removes tests of prose wording, duplicates and tests with no nameable risk, merges copies into parametrized tests - as its own branch and PR. Use only when the user runs /dev-workflow:prune-tests or asks to clean up or shrink a project's tests.
---

# prune-tests: bring a project's tests down to the plugin's rules

Run only when the user asks; never on your own. It is its own change: branch, review, PR.

The test rules are in the `test-writer` agent of this plugin ("Test budget"); the project's "Agent notes" may tighten or override them with a reason, and then they win.

1. Read `PROJECT_CONTEXT.md` (index, "Agent notes", code map). Start a branch from an up-to-date `main`: `chore/prune-tests`.
2. Run the test command and record the count and time (baseline).
3. Inventory each test file against the code it covers. Candidates to remove or merge:
   - tests that assert wording of docs, prompts or Markdown (headings, phrases, order, BOM) instead of behaviour;
   - duplicates: the same path through the code with different literals (merge into one parametrized test, or keep one);
   - tests of private details that block refactoring while the public behaviour is already covered;
   - tests whose risk you cannot name in one line ("what breaks if this test is gone").
   - test files not named after one module (a file per change or version, a file covering several modules): their tests move to the module's own file.
   Keep: tests of real bugs found earlier (an `xfail` or a regression test with a reason), error paths, data-loss and security paths, Windows path / encoding cases the project needs.
4. Show the user a short plan in Russian before deleting anything: per file, how many tests go, how many merge, how many stay, with the reason classes. Wait for their approval; apply only what they approve.
4a. Coverage baseline (see "Tests" in the `project-context` skill): with the tests as they are now, run coverage on the modules whose tests will change, writing the report to a temp folder outside the repo (Python, bash: `COVERAGE_FILE=<tmp>/.coverage pytest --cov=<pkg> --cov-branch --cov-report=json:<tmp>/cov-before.json`; PowerShell: `$env:COVERAGE_FILE = "<tmp>/.coverage"; pytest --cov=<pkg> --cov-branch --cov-report=json:<tmp>/cov-before.json; Remove-Item Env:COVERAGE_FILE`). If the project has no coverage tool, say so and skip 4a and 6a; do not add one without the user's approval.
5. Apply: delete and merge tests; move each test into the file of the module it tests, named after it (`test_<module>.py`, `<module>.test.ts`, `<module>_test.go`, ...), splitting files that cover several modules; shared fixtures go to the framework's shared place. Do not change application code.
6. Run the tests: all pass (or keep the existing expected failures). Report count and time before and after.
6a. Coverage check after the cleanup: run the same command into `<tmp>/cov-after.json` and compare per file (Python JSON: `files.<path>.executed_lines` and `files.<path>.executed_branches`; other tools: the same covered lines and branches in their report). A line or branch in the before report and missing from the after report is a lost test: bring it back. Then hand-mutate the few conditions on error, data-loss and security paths of the changed modules as the `project-context` skill describes (copy to `<tmp>`, one change, that module's test file only, copy back); a mutation the new tests miss gets a test or a one-line reason in the report. Delete `<tmp>` when done.
7. Agent `code-reviewer` checks that coverage of behaviour did not drop (a removed test that guarded a real path is a finding). Then commit, PR with `REVIEW.md` as body, merge, update the context ("Agent notes": test count, rules) and reindex.
