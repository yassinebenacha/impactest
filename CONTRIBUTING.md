# Contributing to impactest

Thanks for your interest. Bug reports, fixes and small focused features are all
welcome.

## Set up

impactest needs Python 3.9 or newer and has no runtime dependencies.

```bash
git clone https://github.com/yassinebenacha/impactest
cd impactest
python -m venv .venv
source .venv/bin/activate
pip install -e ".[test]"
```

## Run the checks

```bash
pytest
impactest select --root examples/sample_repo --diff-file examples/change.diff --explain
impactest run --root examples/sample_repo --diff-file examples/change.diff
```

CI runs these checks on Python 3.9 to 3.13 for every push to `main` and every
pull request. On a pull request it also runs `impactest run` on the pull
request's own changes, as the README recipe does.

## Ground rules

- **Keep the safety model.** impactest must never narrow a test run on a guess.
  Anything the import graph cannot follow widens to a full run, and the LLM
  assist only adds tests unless `--llm-narrow` is passed. Changes that weaken
  this need a strong case in the pull request.
- **Standard library only** at runtime. Test-only dependencies go in the
  `test` extra in `pyproject.toml`.
- **Add a test** for every bug fix and new behaviour, in `tests/`.
- **Update `CHANGELOG.md`** under `Unreleased` for anything a user would notice.
- **Never commit API keys.** The LLM assist reads `IMPACTEST_LLM_API_KEY` from
  the environment only.

## Pull requests

Keep each pull request to one change, describe what it does and why, and say how
you tested it. The pull request template has a short checklist.

## Reporting bugs

Open an issue with the bug report form. The output of
`impactest select ... --format json` or `--explain` and the changed file list
make selection bugs much easier to reproduce.
