# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
