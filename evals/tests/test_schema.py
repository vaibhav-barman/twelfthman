import pytest

from evals.schema import QACase, load_jsonl

GOOD = '{"id":"q1","question":"?","category":"policy_rag","expected_mode":"READ_ONLY_QA","expected_subtype":"POLICY_RAG"}'


def test_load_jsonl_good_and_bad(tmp_path):
    f = tmp_path / "a.jsonl"
    f.write_text(GOOD + "\n\n")
    assert load_jsonl(f, QACase)[0].id == "q1"
    f.write_text(GOOD + '\n{"id":"q2"}\n')
    with pytest.raises(ValueError, match=":2:"):
        load_jsonl(f, QACase)
