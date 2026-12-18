import io
import json

import pytest

import impactest.llm as llm
from impactest.llm import _extract_json, suggest_tests


def test_extract_plain_json():
    assert _extract_json('{"tests": ["a.py"]}') == {"tests": ["a.py"]}


def test_extract_fenced_json():
    assert _extract_json('```json\n{"tests": ["a.py"]}\n```') == {"tests": ["a.py"]}


def test_extract_json_with_prose_around():
    assert _extract_json('Here you go: {"tests": []} hope it helps') == {"tests": []}


def test_extract_rejects_garbage():
    with pytest.raises(ValueError):
        _extract_json("no json here")


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


@pytest.fixture
def fake_model(monkeypatch):
    """Stub the HTTP call; record each request; reply with `reply['content']`."""
    calls = []
    reply = {"content": '{"tests": []}'}

    def urlopen(request, timeout):
        calls.append(request)
        body = {"choices": [{"message": {"content": reply["content"]}}]}
        return FakeResponse(json.dumps(body).encode())

    monkeypatch.setattr(llm.urllib.request, "urlopen", urlopen)
    monkeypatch.setenv("IMPACTEST_LLM_API_KEY", "test-key")
    monkeypatch.delenv("IMPACTEST_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("IMPACTEST_LLM_MODEL", raising=False)
    return calls, reply


def test_suggestions_are_limited_to_real_test_files(fake_model):
    calls, reply = fake_model
    reply["content"] = '{"tests": ["tests/test_a.py", "tests/invented.py", 3]}'
    out = suggest_tests(["data/rates.json"], ["tests/test_a.py", "tests/test_b.py"])
    assert out == ["tests/test_a.py"]
    (request,) = calls
    assert request.full_url == "https://api.openai.com/v1/chat/completions"
    assert request.get_header("Authorization") == "Bearer test-key"
    payload = json.loads(request.data)
    assert payload["model"] == "gpt-4o-mini"
    prompt = payload["messages"][0]["content"]
    assert "- data/rates.json" in prompt and "- tests/test_b.py" in prompt


def test_missing_key_is_an_error(fake_model, monkeypatch):
    monkeypatch.delenv("IMPACTEST_LLM_API_KEY")
    with pytest.raises(RuntimeError, match="IMPACTEST_LLM_API_KEY"):
        suggest_tests(["data.json"], ["tests/test_a.py"])
    assert fake_model[0] == []


def test_too_many_tests_is_refused_instead_of_truncated(fake_model):
    tests = [f"tests/test_{i}.py" for i in range(llm.MAX_TESTS_IN_PROMPT + 1)]
    with pytest.raises(RuntimeError, match="too many files to send whole"):
        suggest_tests(["data.json"], tests)
    assert fake_model[0] == []  # nothing was sent


def test_too_many_unmapped_files_is_refused(fake_model):
    unmapped = [f"data/{i}.json" for i in range(llm.MAX_UNMAPPED_IN_PROMPT + 1)]
    with pytest.raises(RuntimeError, match="too many files"):
        suggest_tests(unmapped, ["tests/test_a.py"])
