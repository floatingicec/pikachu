import sys
sys.path.insert(0, "U:/PythonN")
import os
from src.core.llm_profiles import get_active_profile
from src.core.llm_providers import load_provider_config
from src.core.llm_agent import run_agent, build_messages

p = get_active_profile()
print("Testing active profile:", p)

config = load_provider_config(
    provider=p.get("provider", "custom"),
    model=p.get("model", ""),
    temperature=float(p.get("temperature", 0.3)),
    max_tokens=int(p.get("max_tokens", 2048)),
    custom_base_url=p.get("base_url", ""),
    custom_api_key=p.get("api_key", ""),
    agent_mode=True,
    streaming=False,
)
print("Config built:", config)

messages = build_messages([{"role": "user", "content": "What is 2+2?"}], config)
print("Built messages:", messages)

try:
    print("Calling run_agent...")
    text, tools = run_agent(messages, config)
    print("Agent response:", text)
    print("Tool calls:", tools)
except Exception as e:
    import traceback
    print("Agent execution exception:")
    traceback.print_exc()
