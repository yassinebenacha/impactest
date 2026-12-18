# impactest

[![CI](https://github.com/yassinebenacha/impactest/actions/workflows/ci.yml/badge.svg)](https://github.com/yassinebenacha/impactest/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Run the tests your diff actually needs. Flag the tests you can't trust.**

impactest is a small, dependency-free Python CLI for teams whose CI is slow and
whose pipelines get "rerun until green":

1. **`impactest select`** maps a change (a git diff) through a static import
   graph and lists only the test files that can observe it.
   **`impactest run`** runs pytest on exactly that selection.
2. **`impactest flake`** reads a history of JUnit XML reports, separates flaky
   tests from tests that are simply failing, and lists the flaky ones for
   quarantine.

Python 3.9+, standard library only, MIT licensed. Status: alpha.

## Why this exists

Slow and flaky CI is one of the most common recurring complaints in developer
communities (see [docs/evidence.md](docs/evidence.md) for the research):

- "Our CI strategy is basically 'rerun until green' and I hate it" — r/devops
- "e2e tests in CI are the bottleneck now. 35 min pipeline is killing velocity" — r/node
- "our ci/cd testing is so slow devs just ignore failures now" — r/devops
- "An LLM tool that can sit on a CI pipeline to propose what tests should be
  blocking" — Ask HN: What developer tool do you wish existed in 2026?

## How it compares

- [pytest-testmon](https://github.com/tarpas/pytest-testmon) (open source)
  selects tests from a dependency database it records while your tests run.
  Knowing what each test actually ran makes it more precise, but it needs that
  first run and its `.testmondata` file before it can select anything, and CI
  has to keep the file between runs or rebuild it.
- [pytest-picked](https://github.com/anapaulagomes/pytest-picked) (open
  source) runs the test files that changed in git. It does not map changes to
  source code onto the tests that use it.
- Commercial services (e.g. Launchable) predict which tests to run from
  history. They are hosted and closed.

impactest is static: no prior run, no database, no service, so it works on
the first CI run of any branch. The price is precision. It selects every test
that *imports* a change, not only those that execute it, and it falls back to
the full suite whenever it cannot follow a change.

## Install

impactest is not on PyPI yet, so `pip install impactest` will not work. Install
it from GitHub:

```bash
pip install "git+https://github.com/yassinebenacha/impactest"
impactest --version
```

Or from a clone of this repository:

```bash
pip install .
# or run without installing:
PYTHONPATH=src python -m impactest.cli --help
```

## Try it in one minute

[`examples/`](examples/) has a tiny project and a real diff that changes
`shop/pricing.py`. From the root of this repository:

```bash
impactest select --root examples/sample_repo --diff-file examples/change.diff --explain
```

```text
selected 2 test file(s):
  tests/test_cart.py
      - imports shop/pricing.py (transitively)
  tests/test_pricing.py
      - imports shop/pricing.py (transitively)
```

`tests/test_shipping.py` is left out because nothing it imports changed. To
run the selected tests:

```bash
impactest run --root examples/sample_repo --diff-file examples/change.diff
```

See [examples/README.md](examples/README.md) for more cases.

## `select` and `run`

```bash
impactest select                      # changes against HEAD (untracked files included)
impactest select --base origin/main   # changes against a branch
impactest select --files pkg/core.py tests/test_api.py
impactest select --diff-file change.diff
impactest select --explain            # why each test was picked
impactest select --format pytest      # arguments for pytest
impactest select --format json        # selection, reasons and warnings

impactest run --base origin/main            # run pytest on the selection
impactest run --base origin/main -- -x -q   # arguments after -- go to pytest
```

`run` decides what pytest does:

| The change | `impactest run` |
|---|---|
| maps to some test files | runs pytest on those files |
| cannot be followed (see the safety model) | runs the full suite |
| impacts no test (docs only, an unused module) | runs nothing, exit 0 |
| no changed files found at all | runs the full suite, so a wrong `--base` never passes untested |

It exits with pytest's exit code. pytest runs from `--root`, so relative paths
in pytest arguments (such as `--junitxml=report.xml`) are relative to it.

Prefer `run` over `$(impactest select --format pytest)`. In pytest format,
"run everything" and "run nothing" both print nothing, so that recipe runs
the full suite for a docs-only change.

### In GitHub Actions

```yaml
on: pull_request

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          fetch-depth: 0  # the base branch must be fetched to diff against it
      - uses: actions/setup-python@v6
        with:
          python-version: "3.12"
      - run: pip install -e ".[test]"  # your project and its test dependencies
      - run: pip install "git+https://github.com/yassinebenacha/impactest"
      - run: impactest run --base "origin/$GITHUB_BASE_REF" --explain -- --junitxml=report.xml
```

`GITHUB_BASE_REF` is set on `pull_request` events. If impactest cannot work,
for example because the base branch was not fetched, it exits with code 2 and
the job fails. It does not skip tests.

### How selection works (the safety model)

1. **Static analysis first.** Changed `.py` files are mapped through the
   local import graph, and every test that imports a changed module, directly
   or through other modules, is selected. The graph also follows what pytest
   and Python load without an import in the test file:
   - fixtures and hooks from `conftest.py`: a change that a conftest depends
     on selects every test in that conftest's folder, and a root
     `conftest.py` means a full run;
   - plugins named in `pytest_plugins` or loaded with `-p` in `addopts`;
   - parent packages: `pkg/__init__.py` runs before `pkg/core.py`.

   Imports are resolved from the root, from `src/`, from pytest's
   `pythonpath`, and from the nearest folder that is not a package, so
   `backend/app/...` layouts and projects below the root work.
2. **Safe fallback, always.** Anything the graph cannot follow **widens** the
   selection to a full run:
   - changes to `conftest.py`, or to pytest or packaging config
     (`pytest.ini`, `pyproject.toml`, `setup.cfg`, `tox.ini`,
     `requirements*`, ...);
   - data and other non-Python files (`*.json`, `*.sql`, `*.yaml`, ...) and
     unknown file types;
   - deleted or renamed files of any kind, and added files other than
     documentation. Their pre-change import edges are unknowable from the
     post-change tree. Files git does not track yet count as added;
   - changes outside `--root`, when `--root` is a subfolder of the repository;
   - a changed file that cannot be parsed, or that uses dynamic imports
     (`importlib.import_module`, `importlib.reload`, `__import__`) or a
     computed `pytest_plugins`.

   A file that cannot be parsed (for example newer syntax than the Python
   running impactest) is also treated as depending on everything: the tests
   that use it are selected for every change, with a warning. Changed or added
   documentation (`*.md`, `*.rst`, `*.adoc`) is ignored.
3. **Only what pytest collects.** The selection lists the files pytest
   collects tests from (`python_files`, by default `test_*.py` and
   `*_test.py`), inside `testpaths` if that is set. impactest reads these
   settings from the pytest config file in `--root`. If it cannot read it, it
   warns and counts every file that looks like test code.
4. **The LLM is additive only.** The optional LLM assist can only *add* tests.
   It replaces the full-run fallback solely under the explicit
   `--llm-narrow` flag, and its suggestions are validated against the real
   test list before use. It never skips a test on the model's say-so.

### Optional LLM narrowing

For changes static analysis cannot map (e.g. a shared `data.yaml`), the
default is a full run. If you accept a heuristic, an LLM can map those files
to plausible tests instead:

```bash
export IMPACTEST_LLM_API_KEY=...           # any OpenAI-compatible provider
export IMPACTEST_LLM_BASE_URL=https://api.openai.com/v1   # optional
export IMPACTEST_LLM_MODEL=gpt-4o-mini                     # optional
impactest select --llm-narrow
```

Keys come from environment variables only. Never put them in code, config or CI
logs. impactest keeps the full-run fallback, and says so on stderr, if the
call fails, if the model suggests nothing usable, or if there are more than
100 unmapped files or 500 test files (it never sends the model a partial
list). The JSON output marks the case where the fallback really was disabled
with `"llm_narrowed": true`.

Caution: `--ignore-noncode` tells impactest to *not* widen the selection for
data files it cannot map (`.json`, `.yaml`, `.sql`, `.txt`, `.ini`, ...);
pytest and packaging config still widen. Only use it in repos where those
files are known to be inert for the test suite; it can skip affected tests.

## `flake`: flaky-test detection

Save each CI run's JUnit XML (`pytest --junitxml=report.xml`), then score the
history:

```bash
impactest flake 'ci-reports/*.xml'
impactest flake 'ci-reports/*.xml' --json --min-runs 5
impactest flake 'ci-reports/*.xml' --quarantine | while read t; do echo "--deselect $t"; done
```

```text
classification     flake fail/runs  last   test
flaky               0.40    2/5     pass   tests.test_shop::test_search
failing             0.00    2/5     fail   tests.test_shop::test_checkout
stable              0.00    0/5     pass   tests.test_shop::test_login
```

| Label | Meaning |
|---|---|
| `flaky` | a retry disagreed inside one run, or a failure recovered (passed before and after it) |
| `failing` | failed in the latest two runs or more, or in the latest run with no earlier sign of flakiness: a regression, not a flake |
| `always-failing` | every run failed |
| `stable` | everything else: always passed, or failed at the start of the history and has passed since |
| `insufficient-data` | fewer runs than `--min-runs` (default 2) |

`flake` is the share of runs that show flakiness (retries that disagreed, plus
failing runs that recovered), from 0 to 1. The JSON output adds the evidence
for each test: `retry_flips`, `recoveries`, `failing_streak` and `last`.

`--quarantine` prints flaky tests as pytest node ids, ready for `--deselect`.
It never lists a test whose latest run failed, and its notes go to stderr, so
stdout is safe to pipe. Review the list before you deselect anything. Without
knowing which commit each run tested, a failure that recovered may also be a
regression that a later commit fixed.

Each XML file counts as one run. Runs are ordered by the report's `timestamp`
(pytest writes one), then by file modification time. A retry is recognised when
one report holds both a failure and a pass for the same test, either as repeated
`<testcase>` entries or as `flakyFailure`/`rerunFailure` elements inside one.
A file that cannot be parsed is skipped with a warning.

## Exit codes

| Code | Meaning |
|---|---|
| 0 | success; for `run`, pytest passed or no test was impacted |
| 1 | `select` found no changed files |
| 2 | error: invalid arguments, a git failure, or unreadable input |

Otherwise `run` exits with pytest's own exit code.

## Limitations

- The import graph is static. A changed file that calls
  `importlib.import_module`, `importlib.reload` or `__import__` widens to a
  full run. The modules such a file loads are not connected to the tests,
  though, so changing one of them does not select the tests that reach it
  only through the dynamic import. `import_module` imported by name
  (`from importlib import import_module`) is not detected at all. Plugin entry
  points, strings such as Django's `INSTALLED_APPS`, and monkey-patching are
  invisible too.
- Doctests are not modeled: with `--doctest-modules` or `--doctest-glob`, the
  doctests in a changed module or document run only in a full run.
- Any change to a `conftest.py`, however deep in the tree, widens to a full
  run.
- pytest settings are read only from the config file in `--root`. Reading
  TOML config (`pyproject.toml`, `pytest.toml`) needs Python 3.11+ or the
  `tomli` package, which pytest installs on older Pythons.
- Deleting or renaming a document widens to a full run, like any deletion.
- Untracked files count as added, so an untracked code or data file widens to
  a full run. Keep generated files ignored by git, or run impactest before
  creating them.
- Selection works per test file, not per test function.
- Python projects only, for now.
- `flake` assumes each XML file is one full run of the same suite, and cannot
  tell a flaky failure from a regression fixed by a later commit.

## Roadmap

- Model dynamic imports with literal targets (`import_module("pkg.plugins.x")`)
- Doctest awareness
- Commit-aware flake detection (record the commit each run tested)
- Coverage-informed selection (use `coverage.py` data when available)
- More languages (JS/TS, Go)
- Historical runtime balancing across shards

## Development

```bash
pip install -e ".[test]"
pytest
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for the ground rules and
[CHANGELOG.md](CHANGELOG.md) for release history.

Multi-model review: the design and core modules were reviewed by independent
LLMs; findings and what we changed are in [docs/model-review.md](docs/model-review.md).

## License

MIT — see [LICENSE](LICENSE).
