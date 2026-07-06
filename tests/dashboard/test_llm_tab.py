from src.dashboard import llm_tab


def test_build_agent_config_passes_custom_provider_overrides(monkeypatch):
    captured = {}

    def fake_load_provider_config(**kwargs):
        captured.update(kwargs)
        return "config"

    monkeypatch.setattr(llm_tab, "load_provider_config", fake_load_provider_config)

    result = llm_tab._build_agent_config(
        provider="custom",
        model="qwen3-coder",
        temperature=0.2,
        max_tokens=4096,
        custom_base_url="http://localhost:4000/v1",
        custom_api_key="secret",
        agent_mode=False,
        streaming=False,
    )

    assert result == "config"
    assert captured == {
        "provider": "custom",
        "model": "qwen3-coder",
        "temperature": 0.2,
        "max_tokens": 4096,
        "custom_base_url": "http://localhost:4000/v1",
        "custom_api_key": "secret",
        "agent_mode": False,
        "streaming": False,
    }


def test_ensure_custom_provider_defaults_does_not_overwrite_existing_values(monkeypatch):
    fake_state = {
        "llm_custom_base_url": "http://litellm:4000/v1",
        "llm_custom_api_key": "abc",
    }
    monkeypatch.setattr(llm_tab.st, "session_state", fake_state)

    llm_tab._ensure_custom_provider_defaults()

    assert fake_state["llm_custom_base_url"] == "http://litellm:4000/v1"
    assert fake_state["llm_custom_api_key"] == "abc"


def test_ensure_custom_provider_defaults_sets_missing_values(monkeypatch):
    fake_state = {}
    monkeypatch.setattr(llm_tab.st, "session_state", fake_state)

    llm_tab._ensure_custom_provider_defaults()

    assert fake_state["llm_custom_base_url"] == "http://localhost:11434/v1"
    assert fake_state["llm_custom_api_key"] == ""
    assert fake_state["llm_custom_streaming"] is False


def test_call_agent_stream_uses_non_streaming_agent_when_disabled(monkeypatch):
    calls = {}

    class Config:
        streaming = False

    def fake_run_agent(messages, config):
        calls["run_agent"] = (messages, config)
        return "plain response", []

    def fake_stream_agent(messages, config):
        raise AssertionError("stream_agent should not be called")

    monkeypatch.setattr(llm_tab, "run_agent", fake_run_agent)
    monkeypatch.setattr(llm_tab, "stream_agent", fake_stream_agent)

    chunks = list(llm_tab._call_agent_stream([{"role": "user", "content": "hi"}], Config()))

    assert chunks == ["plain response"]
    assert calls["run_agent"][0] == [{"role": "user", "content": "hi"}]
