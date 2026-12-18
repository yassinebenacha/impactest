# Multi-model review

Date: 2026-12-06. As required by the project workflow, the design and the three
core modules (`select.py`, `graph.py`, `flake.py`) were reviewed by independent
LLMs served over an OpenAI-compatible endpoint. Two models were available at
review time and returned reports; three others were unavailable (provider
congestion). Reviewers: `gpt-6.2-astra` (reasoning), `glm-5.4`.

Both reviewers independently flagged the same five weaknesses. What we did:

| # | Finding (both reviewers) | Action |
|---|---|---|
| 1 | Parse failures produced an empty import set, so a broken file could silently narrow the selection | **Fixed.** The graph now tracks `incomplete` modules; changing one widens to a full run. |
| 2 | Dynamic imports (`importlib.import_module`, `__import__`, `importlib.reload`) are invisible to the AST scan | **Mitigated.** Files using them are marked `incomplete`; changing one widens to a full run. Full modeling is on the roadmap. |
| 3 | A deleted test path was added to the selection as a nonexistent file | **Fixed.** Changed test files that are not in the graph (deleted/unparsable) now trigger the safe fallback instead of being "selected". |
| 4 | `parse_junit` overwrote duplicate testcase keys, hiding retry-then-pass flakiness inside one report | **Fixed.** All attempts are preserved; a key with both outcomes in one report counts as a flaky observation. |
| 5 | Report history was ordered by file mtime, which can differ from run order | **Fixed.** Reports are ordered by the JUnit `timestamp` attribute when present, falling back to mtime then name. |

## Not applied, with reasons

- **Remove `--ignore-noncode`.** Kept as an explicit opt-in for repos with large
  inert data dirs, but the README and `--help` now state clearly that it can
  skip affected tests. The default behavior (widen to full run) is unchanged.
- **Diff file-status awareness (added/modified/deleted).** Partially covered:
  anything missing from the graph widens to a full run. Parsing `git diff
  --name-status` for finer-grained reasons is on the roadmap.

New tests cover every applied fix: 28 tests passed at the time of the review.

## Since the review

- Diff file-status awareness has shipped. impactest reads the status of each
  changed file from git (`--name-status`) or from `--diff-file`, and added,
  deleted and renamed files widen to a full run with their own reason.
- A file that cannot be parsed is now also treated as depending on
  everything: the tests that use it are selected for every change, with a
  warning.
- Dynamic imports are still only mitigated. See the README's limitations.

See [CHANGELOG.md](../CHANGELOG.md) for everything that changed later.
