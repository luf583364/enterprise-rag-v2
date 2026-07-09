import json

from app.domain.retrieval.evidence import EvidencePack
from app.infrastructure.llm.generator import GLMConfig, GLMGenerator, OllamaConfig, OllamaGenerator


def test_glm_generator_streams_sse_delta_tokens(monkeypatch):
    response = _LineResponse(
        [
            'data: {"choices":[{"delta":{"content":"你"}}]}\n\n'.encode("utf-8"),
            'data: {"choices":[{"delta":{"content":"好"}}]}\n\n'.encode("utf-8"),
            b"data: [DONE]\n\n",
        ]
    )

    def fake_urlopen(request, timeout):
        assert json.loads(request.data.decode("utf-8"))["stream"] is True
        return response

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = GLMGenerator(
        GLMConfig(api_key="test-key", model="glm-test", base_url="http://glm.test", retry_times=0)
    )

    chunks = list(generator.stream_generate("prompt", EvidencePack(query="q")))

    assert chunks == ["你", "好"]


def test_ollama_generator_streams_jsonl_tokens(monkeypatch):
    response = _LineResponse(
        [
            '{"response":"你","done":false}\n'.encode("utf-8"),
            '{"response":"好","done":false}\n'.encode("utf-8"),
            b'{"response":"","done":true}\n',
        ]
    )

    def fake_urlopen(request, timeout):
        assert json.loads(request.data.decode("utf-8"))["stream"] is True
        return response

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = OllamaGenerator(
        OllamaConfig(model="ollama-test", base_url="http://ollama.test", retry_times=0)
    )

    chunks = list(generator.stream_generate("prompt", EvidencePack(query="q")))

    assert chunks == ["你", "好"]


class _LineResponse:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def __iter__(self):
        return iter(self._lines)
