# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- `impactest run [options] [-- pytest arguments]` runs pytest on the tests a
  change impacts: only those files, the full suite when the change cannot be
  mapped, or nothing (exit 0) when no test is impacted. It returns pytest's
  exit code. `--format pytest` cannot tell "run nothing" from "run
  everything" (both print nothing), so recipes built on it ran the full suite
  for documentation-only changes. When no change is found at all, `run` runs
  the full suite, so a CI job with a wrong `--base` never passes untested.
- CI runs the example through `impactest run`, and on pull requests runs
  impactest on its own changes with the README recipe.

### Fixed

- `select` now follows pytest's own dependency channels, so it no longer skips
  tests that reach a change only through them:
  - fixtures and hooks from `conftest.py`: a change that a conftest depends on
    selects every test in that conftest's folder, and a root `conftest.py`
    means a full run;
  - plugins named in `pytest_plugins` or loaded with `-p` in `addopts`;
  - parent packages: `from pkg.core import f` runs `pkg/__init__.py` first, so
    a change there now selects the tests that import `pkg.core`.
- `select` no longer drops import edges silently:
  - imports are resolved from the nearest folder that is not a package and
    from pytest's `pythonpath` setting, not only from the root and `src/`.
    Projects that import `app.models` from a `backend/` folder, or a sample
    project below the root, used to select nothing;
  - files saved with a UTF-8 byte-order mark or a `coding:` line are parsed
    the way Python reads them;
  - a file that cannot be parsed (for example newer syntax than the Python
    running impactest) is treated as depending on everything: the tests that
    use it are selected for every change, with a warning;
  - a change to an `__init__.py` that makes the root a package widens to a
    full run;
  - two files with the same module name (`foo.py` and `foo/__init__.py`)
    keep the edges of both.
- Changed files are detected correctly in more cases:
  - `--diff-file` reads renames and copies (a rename is a deletion plus an
    addition, as with git), paths with spaces, and git's quoted paths. A
    rename used to look like an edit of the new file, and a path with a space
    was dropped;
  - with git, `--root` can be a subfolder of the repository (a monorepo
    project). Paths used to be relative to the repository top, so nothing
    matched and every run was a full run. A change outside `--root` widens
    to a full run, except documentation;
  - files git does not track yet (and does not ignore) count as added, so a
    new test file is no longer invisible;
  - a `diff.relative` git setting no longer hides changes;
  - `--files` accepts absolute paths and Windows backslashes.
- `flake` no longer calls a regression flaky. A test that passed and then
  kept failing was classified `flaky`, and `--quarantine` offered it for
  `--deselect`, which hid a real failure. Such tests are now `failing`, and
  `--quarantine` never lists a test whose latest run failed.
- `flake` skips a JUnit XML file it cannot parse (for example one truncated
  by a killed CI job) with a warning, instead of crashing.
- `flake` counts a report passed twice (a glob plus an explicit path) once.
- `--quarantine` builds valid node ids for nested test classes
  (`tests/test_api.py::TestA::TestB::test_x`) and writes its notes to stderr,
  so stdout can be piped into `--deselect`.
- Bad input gives a one-line `error:` message and exit code 2, never a
  traceback: a missing or unreadable `--diff-file`, a diff with no
  `diff --git` sections, a `--root` that is not a directory. git errors
  include git's own message.
- `--llm-narrow` no longer sends the model a truncated list. With more than
  100 unmapped changes or 500 test files it keeps the full-run fallback and
  says why. It used to cut both lists at 100 entries and still disable the
  fallback.

### Changed

- `select` lists only files pytest collects tests from (the `python_files`
  setting; `test_*.py` and `*_test.py` by default). `conftest.py`,
  `__init__.py` and helpers such as `tests/helpers.py` are no longer printed as
  test paths, but changing them still selects the tests that use them.
- impactest reads the pytest settings file in `--root` (`pytest.ini`,
  `.pytest.ini`, `pytest.toml`, `.pytest.toml`, `pyproject.toml`, `tox.ini` or
  `setup.cfg`, in pytest's order). If it cannot read it, it warns and treats
  every file that looks like test code as a test. A change to any of these
  files is a test configuration change and widens to a full run, even with
  `--ignore-noncode`.
- `--format json` output has a `warnings` list; warnings also go to stderr.
- `flake` classifies from evidence. `flaky` needs a retry that disagreed
  inside one run, or a failure that recovered (a pass before and after it).
  The new `failing` label marks tests failing in the latest runs. A test that
  failed early and has passed since is `stable`.
- `flake_score` is now the share of runs with evidence of flakiness, from 0
  to 1. It used to be transitions / (runs - 1), which scored two runs (pass,
  fail) 1.0 and could exceed 1.
- `flake` rows carry the evidence: `retry_flips`, `recoveries`,
  `failing_streak` and `last`. The table has a `last` column. Rows are
  sorted by label (flaky first), then score.
- `flake` reads retries recorded inside a `<testcase>` (`flakyFailure`,
  `rerunFailure` and similar elements) as attempts of that run, and notes
  when reports have no timestamp.
- Exit codes are documented in `--help`: 0 success, 1 `select` found no
  changed files, 2 error.
- `--files`, `--diff-file` and `--base` cannot be combined; one used to be
  silently ignored. `--files` with no paths means "no changed files" (exit
  1) instead of falling back to git.
- `flake --min-runs` must be 1 or more.
- `--llm-narrow` warnings appear in the JSON `warnings` list too.
- Impacted tests outside pytest's `testpaths` are left out of the selection,
  because a plain `pytest` run does not collect them either. They are listed
  under `outside_testpaths` in the JSON and counted in the list output.
- The README documents `run`, the safety model as it now works, the `flake`
  labels and score, exit codes and known limitations, and compares impactest
  with pytest-testmon and pytest-picked. Its CI recipe uses `impactest run`
  and `fetch-depth: 0`.

## [0.1.0] - 2026-12-14

First release. Not yet published on PyPI; install from GitHub as the README
shows.

### Added

- `impactest select`: maps a change through a static import graph and lists
  only the test files that can observe it.
  - Reads changed files from `git diff --name-status` (`--base`), a unified
    diff file (`--diff-file`) or an explicit list (`--files`).
  - Output formats: a readable list, `--format pytest` (arguments for pytest)
    and `--format json`. `--explain` shows why each test was picked.
- Safe fallback: anything the graph cannot follow widens the selection to a
  full run. This covers `conftest.py` and pytest or packaging config, data files,
  unknown file types, files with syntax errors or dynamic imports, and added,
  deleted or renamed files. Documentation changes are ignored.
- `--ignore-noncode`: opt-in to not widen for unmapped data or config changes.
- `--llm-narrow`: optional, additive LLM assist for changes the graph cannot
  map, using any OpenAI-compatible provider configured through
  `IMPACTEST_LLM_API_KEY`, `IMPACTEST_LLM_BASE_URL` and `IMPACTEST_LLM_MODEL`.
  Suggestions are checked against the real test list, and the full-run
  fallback is kept when the call fails or suggests nothing usable.
- `impactest flake`: scores flakiness from a history of JUnit XML reports and
  classifies each test as `stable`, `flaky`, `always-failing` or
  `insufficient-data`. `--json`, `--min-runs` and `--quarantine` (pytest node
  ids for `--deselect`) are supported.
- `examples/`: a tiny sample project and a real diff to run `impactest select`
  end to end.
- GitHub Actions CI that installs the package, runs the test suite on Python
  3.9 to 3.13 and runs the example.
- Contributing guide, issue templates and a pull request template.

### Fixed (from the multi-model review in `docs/model-review.md`)

- A file that failed to parse could silently narrow the selection; it now
  widens to a full run.
- Files using dynamic imports are marked incomplete and widen to a full run.
- A deleted test path is no longer "selected" as a nonexistent file.
- Duplicate testcase keys in one JUnit report (retries) are kept, so
  retry-then-pass counts as a flaky observation.
- Report history is ordered by the JUnit `timestamp` when present.
- A `--base` ref starting with `-` is rejected so git cannot read it as an option.

[Unreleased]: https://github.com/yassinebenacha/impactest/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/yassinebenacha/impactest/releases/tag/v0.1.0
