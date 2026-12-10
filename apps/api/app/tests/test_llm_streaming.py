import json
import pytest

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


def test_glm_stream_captures_usage_finish_reason_and_request_budget(monkeypatch):
    captured: dict = {}
    response = _LineResponse(
        [
            b'data: {"choices":[{"delta":{"content":"answer"}}]}\n\n',
            b'data: {"usage":{"prompt_tokens":120,"completion_tokens":64,'
            b'"completion_tokens_details":{"reasoning_tokens":8}},'
            b'"choices":[{"delta":{},"finish_reason":"length"}]}\n\n',
            b"data: [DONE]\n\n",
        ]
    )

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return response

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = GLMGenerator(
        GLMConfig(
            api_key="test-key",
            model="glm-test",
            base_url="http://glm.test",
            retry_times=0,
            max_tokens=512,
        )
    )
    usage: dict = {"existing": "preserved"}

    chunks = list(
        generator.stream_generate(
            "prompt",
            EvidencePack(query="q"),
            max_tokens=123,
            usage_sink=usage,
        )
    )

    assert chunks == ["answer"]
    assert captured["body"]["max_tokens"] == 123
    assert usage == {
        "existing": "preserved",
        "prompt_tokens": 120,
        "completion_tokens": 64,
        "reasoning_tokens": 8,
        "finish_reason": "length",
        "model": "glm-test",
    }


def test_glm_stream_uses_config_budget_when_request_budget_is_omitted(monkeypatch):
    captured: dict = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _LineResponse([b"data: [DONE]\n\n"])

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = GLMGenerator(
        GLMConfig(
            api_key="test-key",
            base_url="http://glm.test",
            retry_times=0,
            max_tokens=777,
        )
    )

    list(generator.stream_generate("prompt", EvidencePack(query="q")))

    assert captured["body"] == {
        "model": "glm-4-flash",
        "messages": [{"role": "user", "content": "prompt"}],
        "temperature": 0.05,
        "max_tokens": 777,
        "stream": True,
    }


def test_glm_stream_captures_stop_and_ignores_malformed_usage(monkeypatch):
    response = _LineResponse(
        [
            b'data: {"usage":"invalid","choices":[{"delta":{"content":"ok"},'
            b'"finish_reason":"stop"}]}\n\n',
            b"data: [DONE]\n\n",
        ]
    )

    monkeypatch.setattr("urllib.request.urlopen", lambda request, timeout: response)
    generator = GLMGenerator(
        GLMConfig(api_key="test-key", base_url="http://glm.test", retry_times=0)
    )
    usage: dict = {}

    chunks = list(generator.stream_generate("prompt", EvidencePack(query="q"), usage_sink=usage))

    assert chunks == ["ok"]
    assert usage == {"finish_reason": "stop", "model": "glm-4-flash"}


@pytest.mark.parametrize("model_id", ["glm-5.1", "glm-5.2", "glm-5.3"])
def test_glm_thinking_disabled_is_sent_in_request(monkeypatch, model_id):
    # glm-5.1 thinks by default; hidden reasoning burns max_tokens and truncated
    # the visible answer. thinking_type="disabled" must reach the request body.
    captured: dict = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _LineResponse([b"data: [DONE]\n\n"])

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = GLMGenerator(
        GLMConfig(
            api_key="k", model=model_id, base_url="http://glm.test", thinking_type="disabled"
        )
    )
    list(generator.stream_generate("prompt", EvidencePack(query="q")))
    assert captured["body"]["thinking"] == {"type": "enabled" if model_id == "glm-5.3" else "disabled"}
    assert captured["body"].get("reasoning_effort") == ("low" if model_id == "glm-5.3" else None)


def test_glm_thinking_omitted_when_unset(monkeypatch):
    captured: dict = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _LineResponse([b"data: [DONE]\n\n"])

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = GLMGenerator(
        GLMConfig(api_key="k", model="glm-4-flash", base_url="http://glm.test")
    )
    list(generator.stream_generate("prompt", EvidencePack(query="q")))
    assert "thinking" not in captured["body"]  # non-thinking models get no param


def test_glm_json_object_format_is_sent_in_non_stream_request(monkeypatch):
    captured: dict = {}

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return _JsonResponse(b'{"choices":[{"message":{"content":"{}"}}]}')

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = GLMGenerator(
        GLMConfig(
            api_key="k",
            model="glm-5.1",
            base_url="http://glm.test",
            response_format="json_object",
        )
    )

    assert generator.generate("prompt", EvidencePack(query="q")) == "{}"
    assert captured["body"]["response_format"] == {"type": "json_object"}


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


def test_ollama_stream_captures_best_effort_usage_and_budget(monkeypatch):
    captured: dict = {}
    response = _LineResponse(
        [
            b'{"response":"ok","done":false}\n',
            b'{"response":"","done":true,"done_reason":"stop",'
            b'"prompt_eval_count":12,"eval_count":7}\n',
        ]
    )

    def fake_urlopen(request, timeout):
        captured["body"] = json.loads(request.data.decode("utf-8"))
        return response

    monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
    generator = OllamaGenerator(
        OllamaConfig(model="ollama-test", base_url="http://ollama.test", retry_times=0)
    )
    usage: dict = {}

    chunks = list(
        generator.stream_generate(
            "prompt",
            EvidencePack(query="q"),
            max_tokens=321,
            usage_sink=usage,
        )
    )

    assert chunks == ["ok"]
    assert captured["body"]["options"]["num_predict"] == 321
    assert usage == {
        "prompt_tokens": 12,
        "completion_tokens": 7,
        "finish_reason": "stop",
        "model": "ollama-test",
    }


class _LineResponse:
    def __init__(self, lines: list[bytes]) -> None:
        self._lines = lines

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def __iter__(self):
        return iter(self._lines)


class _JsonResponse:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def read(self) -> bytes:
        return self._payload
