# impactest

[![CI](https://github.com/yassinebenacha/impactest/actions/workflows/ci.yml/badge.svg)](https://github.com/yassinebenacha/impactest/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**Run the tests your diff actually needs. Flag the tests you can't trust.**

impactest is a small, dependency-free Python CLI for teams whose CI is slow and
whose pipelines get "rerun until green":

1. **`impactest select`** — maps a change (git diff) through a static import
   graph and lists only the test files that can observe the change.
2. **`impactest flake`** — reads a history of JUnit XML reports and scores each
   test's flakiness, so you can quarantine the tests that fail at random.

Python 3.9+, standard library only, MIT licensed.

## Why this exists

Slow and flaky CI is one of the most common recurring complaints in developer
communities (see [docs/evidence.md](docs/evidence.md) for the research):

- "Our CI strategy is basically 'rerun until green' and I hate it" — r/devops
- "e2e tests in CI are the bottleneck now. 35 min pipeline is killing velocity" — r/node
- "our ci/cd testing is so slow devs just ignore failures now" — r/devops
- "An LLM tool that can sit on a CI pipeline to propose what tests should be
  blocking" — Ask HN: What developer tool do you wish existed in 2026?

Commercial test-impact tools exist (e.g. Launchable) but are SaaS and closed.
impactest is a transparent, hackable starting point you can run anywhere.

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

`tests/test_shipping.py` is left out because nothing it imports changed. See
[examples/README.md](examples/README.md) for more cases.

## `select`: impact-based test selection

```bash
impactest select                      # diff against HEAD
impactest select --base origin/main   # diff against a branch
impactest select --files pkg/core.py tests/test_api.py
impactest select --format pytest      # prints args you can hand to pytest
impactest select --explain            # show why each test was picked
```

In GitHub Actions:

```yaml
- name: Select impacted tests
  id: sel
  run: echo "tests=$(impactest select --base origin/${{ github.base_ref }} --format pytest)" >> "$GITHUB_OUTPUT"
- name: Run impacted tests
  run: pytest ${{ steps.sel.outputs.tests }} --junitxml=report.xml
```

(`--format pytest` prints nothing when the safe fallback triggers, and
`pytest` with no path arguments runs the whole suite, which is exactly right.)

### Design rules (the safety model)

1. **Static analysis first.** Changed `.py` files are mapped through the local
   import graph; every test that transitively imports a changed module runs.
2. **Safe fallback, always.** Anything the graph cannot follow — `conftest.py`
   or pytest config changes, data files (`*.sql`, `*.json`, ...), files with
   syntax errors or dynamic imports, unknown file types — **widens** the
   selection to a full run. Added, deleted and renamed files (from `git diff
   --name-status`) always widen too: their pre-change edges are unknowable
   from the post-change tree. It never narrows. Documentation changes
   (`*.md`, `*.rst`, ...) are ignored.
3. **The LLM is additive only.** The optional LLM assist can only *add* tests.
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
logs. If the LLM call fails, or the model suggests nothing usable, impactest
keeps the full-run fallback and says so on stderr; the JSON output marks the
case where the fallback really was disabled with `"llm_narrowed": true`.

Caution: `--ignore-noncode` tells impactest to *not* widen the selection for
data/config changes it cannot map. Only use it in repos where those files are
known to be inert for the test suite; it can skip affected tests.

## `flake`: flaky-test scoring

Save each CI run's JUnit XML (`pytest --junitxml=report.xml`) and score the
history, oldest to newest:

```bash
impactest flake 'ci-reports/*.xml'
impactest flake 'ci-reports/*.xml' --json --min-runs 5
impactest flake 'ci-reports/*.xml' --quarantine | while read t; do echo "--deselect $t"; done
```

`--quarantine` prints flaky tests as pytest node ids, ready for `--deselect`.

Output classifies each test as `stable`, `flaky` (pass/fail transitions),
`always-failing`, or `insufficient-data`, with a flake score
(transitions / runs) you can threshold in CI.

## Limitations

- The import graph is static. Files using dynamic imports (`importlib`,
  `__import__`) are detected and force the safe full-run fallback when
  changed, but plugin entry points and monkey-patching can still create
  invisible edges.
- Python projects only, for now.
- Impact selection is conservative on `from x import *`: it treats the whole
  module as a dependency.
- Flakiness scoring assumes each XML file is one full run of the same suite.

## Roadmap

- Coverage-informed selection (use `coverage.py` data when available)
- More languages (JS/TS, Go)
- Quarantine-list generation for flaky tests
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
