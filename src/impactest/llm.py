"""Optional LLM assist for changes static analysis cannot map.

Provider-agnostic: any OpenAI-compatible chat-completions endpoint.
Configured purely through environment variables - no keys in code or config:

  IMPACTEST_LLM_API_KEY   (required to enable)
  IMPACTEST_LLM_BASE_URL  (default https://api.openai.com/v1)
  IMPACTEST_LLM_MODEL     (default gpt-4o-mini)

Design rule: the LLM output is validated against the real test list and can
only ADD tests. It is never trusted to remove them. When the lists are too
long to send whole, it refuses instead of showing the model part of them, so
the caller keeps the full-run fallback.
"""
from __future__ import annotations

import json
import os
import urllib.request

MAX_UNMAPPED_IN_PROMPT = 100
MAX_TESTS_IN_PROMPT = 500


def _extract_json(text: str) -> dict:
    text = text.strip()
    if text.startswith("```"):
        text = text.strip("`").lstrip()
        if text.lower().startswith("json"):
            text = text[4:]
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1 or end < start:
        raise ValueError("no JSON object found in model response")
    return json.loads(text[start:end + 1])


def suggest_tests(changed_unmapped: list[str], all_tests: list[str]) -> list[str]:
    """Return test paths (subset of all_tests) the model considers plausibly affected."""
    api_key = os.environ.get("IMPACTEST_LLM_API_KEY")
    if not api_key:
        raise RuntimeError("IMPACTEST_LLM_API_KEY is not set")
    base = os.environ.get("IMPACTEST_LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.environ.get("IMPACTEST_LLM_MODEL", "gpt-4o-mini")
    if len(changed_unmapped) > MAX_UNMAPPED_IN_PROMPT or len(all_tests) > MAX_TESTS_IN_PROMPT:
        raise RuntimeError(
            f"too many files to send whole ({len(changed_unmapped)} unmapped changes, "
            f"{len(all_tests)} test files; the limits are {MAX_UNMAPPED_IN_PROMPT} and "
            f"{MAX_TESTS_IN_PROMPT}), and a partial list would hide tests from the model"
        )

    prompt = (
        "You select which tests to run for a code change.\n"
        "Static import analysis could not map these changed files to tests:\n"
        + "\n".join(f"- {c}" for c in changed_unmapped)
        + "\n\nAvailable test files in the repository:\n"
        + "\n".join(f"- {t}" for t in all_tests)
        + "\n\nReturn JSON only, no prose:\n"
        '{"tests": ["paths from the available list that could plausibly be affected"]}\n'
        "Rules: only use paths from the available list; when unsure, include the "
        "broader test files rather than fewer."
    )
    req = urllib.request.Request(
        base + "/chat/completions",
        data=json.dumps({
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0,
        }).encode(),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        payload = json.loads(resp.read().decode())
    content = payload["choices"][0]["message"]["content"]
    data = _extract_json(content)
    valid = set(all_tests)
    return sorted({t for t in data.get("tests", []) if isinstance(t, str) and t in valid})
