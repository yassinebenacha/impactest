import pytest

from impactest.llm import _extract_json


def test_extract_plain_json():
    assert _extract_json('{"tests": ["a.py"]}') == {"tests": ["a.py"]}


def test_extract_fenced_json():
    assert _extract_json('```json\n{"tests": ["a.py"]}\n```') == {"tests": ["a.py"]}


def test_extract_json_with_prose_around():
    assert _extract_json('Here you go: {"tests": []} hope it helps') == {"tests": []}


def test_extract_rejects_garbage():
    with pytest.raises(ValueError):
        _extract_json("no json here")
