# Evidence: the problem is real and recurring

Research date: 2026-12-06. Sources: Reddit, Hacker News. Quotes are short and
attributed; usernames omitted here, follow the links for the originals.

## Slow CI / long test suites

- r/devops, Jan 2026 (94 points, 39 comments): "Our CI strategy is basically
  'rerun until green' and I hate it" — "Tests pass locally. Push to main.
  Pipeline fails. Rerun... nobody even checks what failed anymore."
  https://www.reddit.com/r/devops/comments/1qas4ft/our_ci_strategy_is_basically_rerun_until_green/
- r/node: "e2e tests in CI are the bottleneck now. 35 min pipeline is killing
  velocity" — https://www.reddit.com/r/node/comments/1qzqmba/e2e_tests_in_ci_are_the_bottleneck_now_35_min/
- r/devops: "our ci/cd testing is so slow devs just ignore failures now"
  https://www.reddit.com/r/devops/comments/1qr00b5/our_cicd_testing_is_so_slow_devs_just_ignore/
- r/devops: "QA tests blocking our CI/CD pipeline 45min per run"
  https://www.reddit.com/r/devops/comments/1p1uh6c/qa_tests_blocking_our_cicd_pipeline_45min_per_run/
- r/devops: "qa tests blocking deploys 6 times today, averaging 40min per run"
  https://www.reddit.com/r/devops/comments/1pzgupz/qa_tests_blocking_deploys_6_times_today_averaging/
- r/cicd: "Flaky tests in CI are destroying merge confidence for our team"
  https://www.reddit.com/r/cicd/comments/1x6rdmd/flaky_tests_in_ci_are_destroying_merge_confidence/
- r/QAProfessionals: "Flaky automated tests are killing our release velocity"
  https://www.reddit.com/r/QAProfessionals/comments/1n369zi/flaky_automated_tests_are_killing_our_release/

## Explicit tool wishes

- Ask HN, Dec 2025, "What developer tool do you wish existed in 2026?":
  "An LLM tool that can sit on a CI pipeline to propose what tests should be
  blocking. Instead of brute-force... have LLM analyze changes and propose the
  set of test suites that is relevant to the change. If there are new complex
  tests added..., estimates how many times to run them to ensure they are not
  flaky."
  https://news.ycombinator.com/item?id=46345827
- Same thread: "I could use a sane CI system... Solve this and I would pay for
  it." https://news.ycombinator.com/item?id=46345827

## Existing solutions and their limits

- Sharding (splitting the full suite N ways) still runs every test; it
  parallelizes, it does not select. Example write-up:
  https://www.reddit.com/r/devops/comments/ugzb2a/how_we_sharded_our_test_suite_for_10x_faster_runs/
- Commercial SaaS (Launchable, etc.) does predictive selection but is closed
  and hosted.
- Open-source pytest plugins exist, with other trade-offs.
  [pytest-testmon](https://github.com/tarpas/pytest-testmon) selects from a
  dependency database (`.testmondata`) built by running the tests, so it needs
  a first run and that file before it can select.
  [pytest-picked](https://github.com/anapaulagomes/pytest-picked) runs the
  test files changed in git; it does not map source changes to tests.
- Flaky-test quarantine is usually manual: people add retries or delete tests.

## Gap

An open, local, transparent tool that (a) selects impacted tests from a diff
statically, with no prior run and a safety-first fallback, and (b) scores
flakiness from the JUnit XML that CI already produces. That is impactest.
