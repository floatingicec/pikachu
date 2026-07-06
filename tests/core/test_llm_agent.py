from src.core.llm_agent import build_messages
from src.core.llm_providers import ProviderConfig


def test_build_messages_custom_plain_mode_omits_tool_catalog():
    config = ProviderConfig(
        provider="custom",
        api_key="secret",
        base_url="https://model2.rosematcha.cc/antigravity/v1",
        model="gemini-2.5-flash",
        agent_mode=False,
    )

    messages = build_messages([{"role": "user", "content": "hello"}], config)

    assert messages[0]["role"] == "system"
    assert "Available Tools" not in messages[0]["content"]
    assert "tool_call" not in messages[0]["content"]


def test_build_messages_custom_agent_mode_keeps_tool_catalog():
    config = ProviderConfig(
        provider="custom",
        api_key="secret",
        base_url="https://model2.rosematcha.cc/antigravity/v1",
        model="gemini-2.5-flash",
        agent_mode=True,
    )

    messages = build_messages([{"role": "user", "content": "hello"}], config)

    assert "Available Tools" in messages[0]["content"]
