from types import SimpleNamespace

from src.core.llm_providers import (
    ProviderConfig,
    OpenAICompatProvider,
    build_models_endpoint_url,
    build_openai_compatible_http_client,
    explain_provider_error_body,
    list_provider_models,
    load_provider_config,
    normalize_openai_compatible_base_url,
    parse_model_list_response,
)


def test_load_provider_config_accepts_custom_openai_compatible_endpoint():
    config = load_provider_config(
        provider="custom",
        model="qwen3-coder",
        custom_base_url="http://localhost:4000/v1",
        custom_api_key="test-key",
        streaming=False,
    )

    assert config.provider == "custom"
    assert config.base_url == "http://localhost:4000/v1"
    assert config.api_key == "test-key"
    assert config.model == "qwen3-coder"
    assert config.streaming is False


def test_parse_model_list_response_supports_openai_models_payload():
    payload = {
        "object": "list",
        "data": [
            {"id": "gpt-4.1"},
            {"id": "qwen3-coder"},
            {"id": ""},
            {"name": "legacy-name-only"},
        ],
    }

    assert parse_model_list_response(payload) == ["gpt-4.1", "qwen3-coder", "legacy-name-only"]


def test_list_provider_models_uses_openai_client_models_list(monkeypatch):
    class FakeModels:
        def list(self):
            return SimpleNamespace(data=[
                SimpleNamespace(id="local-model-a"),
                {"id": "local-model-b"},
            ])

    class FakeProvider:
        def _client(self):
            return SimpleNamespace(models=FakeModels())

    monkeypatch.setattr("src.core.llm_providers.get_provider", lambda config: FakeProvider())

    config = ProviderConfig(
        provider="custom",
        api_key="test-key",
        base_url="",
        model="",
    )

    assert list_provider_models(config) == ["local-model-a", "local-model-b"]


def test_build_models_endpoint_url_handles_v1_base_urls():
    assert build_models_endpoint_url("http://localhost:11434/v1") == "http://localhost:11434/v1/models"
    assert build_models_endpoint_url("http://localhost:4000/v1/") == "http://localhost:4000/v1/models"
    assert build_models_endpoint_url("http://localhost:4000") == "http://localhost:4000/v1/models"


def test_normalize_openai_compatible_base_url_strips_models_endpoint():
    assert (
        normalize_openai_compatible_base_url("https://model2.rosematcha.cc/antigravity/v1/models")
        == "https://model2.rosematcha.cc/antigravity/v1"
    )
    assert (
        normalize_openai_compatible_base_url("https://model2.rosematcha.cc/antigravity/v1/chat/completions")
        == "https://model2.rosematcha.cc/antigravity/v1"
    )
    assert normalize_openai_compatible_base_url("http://localhost:11434/v1/") == "http://localhost:11434/v1"


def test_list_provider_models_reports_exact_endpoint_on_connection_error(monkeypatch):
    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            raise OSError("connection refused")

    monkeypatch.setattr(
        "src.core.llm_providers.build_openai_compatible_http_client",
        lambda base_url, timeout, **kwargs: FakeClient(),
    )

    config = ProviderConfig(
        provider="custom",
        api_key="",
        base_url="http://localhost:11434/v1",
        model="",
    )

    try:
        list_provider_models(config)
    except RuntimeError as exc:
        assert "http://localhost:11434/v1/models" in str(exc)
        assert "connection refused" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError")


def test_list_provider_models_uses_shared_http_client(monkeypatch):
    calls = []

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {"data": [{"id": "qwen3-coder"}]}

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def get(self, url):
            calls.append(url)
            return FakeResponse()

    monkeypatch.setattr(
        "src.core.llm_providers.build_openai_compatible_http_client",
        lambda base_url, timeout, **kwargs: FakeClient(),
    )

    config = ProviderConfig(
        provider="custom",
        api_key="test-key",
        base_url="https://model2.rosematcha.cc/antigravity/v1",
        model="",
    )

    assert list_provider_models(config) == ["qwen3-coder"]
    assert calls == ["https://model2.rosematcha.cc/antigravity/v1/models"]


def test_openai_compatible_http_client_for_https_uses_tls12_context(monkeypatch):
    seen = {}

    class FakeContext:
        maximum_version = None

        def load_verify_locations(self, **kwargs):
            seen.setdefault("loaded_locations", 0)
            seen["loaded_locations"] += 1

    class FakeClient:
        def __init__(self, **kwargs):
            seen.update(kwargs)

    monkeypatch.setattr("src.core.llm_providers.ssl.create_default_context", lambda: FakeContext())
    monkeypatch.setattr("src.core.llm_providers.ssl.enum_certificates", lambda store: [])
    monkeypatch.setattr("src.core.llm_providers.httpx.Client", FakeClient)

    client = build_openai_compatible_http_client("https://model2.rosematcha.cc/antigravity/v1", timeout=7)

    assert isinstance(client, FakeClient)
    assert seen["verify"].maximum_version.name == "TLSv1_2"
    assert seen["timeout"] == 7


def test_custom_provider_requires_explicit_api_key():
    config = ProviderConfig(
        provider="custom",
        api_key="",
        base_url="https://model2.rosematcha.cc/antigravity/v1",
        model="qwen3-coder",
    )

    provider = OpenAICompatProvider(config)

    try:
        provider._client()
    except RuntimeError as exc:
        assert "Custom provider API key is required" in str(exc)
    else:
        raise AssertionError("Expected RuntimeError")


def test_custom_provider_non_streaming_chat_uses_direct_http_client(monkeypatch):
    captured = {}

    class FakeResponse:
        def raise_for_status(self):
            return None

        def json(self):
            return {
                "choices": [
                    {
                        "message": {"role": "assistant", "content": "pong"},
                        "finish_reason": "stop",
                    }
                ]
            }

    class FakeClient:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def post(self, url, json):
            captured["url"] = url
            captured["json"] = json
            return FakeResponse()

    def fake_client(base_url, timeout, **kwargs):
        captured["headers"] = kwargs.get("headers", {})
        return FakeClient()

    monkeypatch.setattr("src.core.llm_providers.build_openai_compatible_http_client", fake_client)

    config = ProviderConfig(
        provider="custom",
        api_key="password1",
        base_url="https://model2.rosematcha.cc/antigravity/v1",
        model="gemini-2.5-flash",
    )

    response = OpenAICompatProvider(config).chat_completion(
        [{"role": "user", "content": "Say pong."}],
        stream=False,
    )

    assert captured["url"] == "https://model2.rosematcha.cc/antigravity/v1/chat/completions"
    assert captured["headers"]["Authorization"] == "Bearer password1"
    assert "User-Agent" not in captured["headers"]
    assert captured["json"]["stream"] is False
    assert response.choices[0].message.content == "pong"


def test_explain_provider_error_body_translates_password_error():
    explanation = explain_provider_error_body('{"detail":"密码错误"}')

    assert "password/API key" in explanation
    assert "密码错误" in explanation
