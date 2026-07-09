from app.domain.context.decomposer import (
    LlmQuestionDecomposer,
    looks_multi_question,
    parse_subquestions,
)
from app.domain.retrieval.evidence import EvidencePack


def test_looks_multi_question_detects_fenbie():
    assert looks_multi_question("永成新材生产哪些型号的碳纤维产品，分别有哪些牌号")


def test_looks_multi_question_detects_two_marks_and_yiji():
    assert looks_multi_question("有哪些型号？价格是多少？")
    assert looks_multi_question("永成新材的型号以及牌号")


def test_looks_multi_question_ignores_single_question():
    assert not looks_multi_question("永成新材生产哪些型号的碳纤维产品")
    assert not looks_multi_question("你好")


def test_parse_subquestions_extracts_json_array():
    raw = '这是拆解结果：["永成新材有哪些型号", "永成新材有哪些牌号"] 完毕'
    assert parse_subquestions(raw, fallback="orig") == [
        "永成新材有哪些型号",
        "永成新材有哪些牌号",
    ]


def test_parse_subquestions_falls_back_on_garbage():
    assert parse_subquestions("模型没有返回数组", fallback="orig") == ["orig"]
    assert parse_subquestions("", fallback="orig") == ["orig"]


class _StubGenerator:
    def __init__(self, text: str) -> None:
        self.text = text
        self.seen_prompt: str | None = None

    def generate(self, prompt: str, evidence: EvidencePack) -> str:
        self.seen_prompt = prompt
        return self.text

    def stream_generate(self, prompt: str, evidence: EvidencePack):
        yield self.text


def test_llm_decomposer_splits_compound_question():
    gen = _StubGenerator('["永成新材有哪些型号", "永成新材有哪些牌号"]')
    decomposer = LlmQuestionDecomposer(gen)
    result = decomposer.decompose("永成新材生产哪些型号的碳纤维产品，分别有哪些牌号")
    assert result == ["永成新材有哪些型号", "永成新材有哪些牌号"]
    assert "永成新材生产哪些型号的碳纤维产品，分别有哪些牌号" in (gen.seen_prompt or "")


def test_llm_decomposer_skips_single_question_without_calling_model():
    gen = _StubGenerator('["should not be used"]')
    decomposer = LlmQuestionDecomposer(gen)
    assert decomposer.decompose("永成新材生产哪些型号的碳纤维产品") == [
        "永成新材生产哪些型号的碳纤维产品"
    ]
    assert gen.seen_prompt is None  # deterministic gate short-circuits


def test_llm_decomposer_degrades_on_model_error():
    class _Boom:
        def generate(self, prompt, evidence):
            raise RuntimeError("glm down")

        def stream_generate(self, prompt, evidence):
            yield ""

    decomposer = LlmQuestionDecomposer(_Boom())
    query = "永成新材有哪些型号，分别有哪些牌号"
    assert decomposer.decompose(query) == [query]
