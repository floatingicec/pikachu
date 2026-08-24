import requests

try:
    resp = requests.get("http://127.0.0.1:8050/llm")
    print(f"GET /llm -> HTTP {resp.status_code}")
except Exception as e:
    print(f"Request error: {e}")

from src.core.llm_profiles import get_active_profile, load_profiles
from src.core.llm_agent import run_agent, build_messages
from src.core.llm_providers import load_provider_config

print("Active Profile:", get_active_profile())
print("All Profiles:", [p.get("name") for p in load_profiles()])

try:
    p = get_active_profile()
    prov = p.get("provider", "openai")
    mod = p.get("model", "")
    config = load_provider_config(provider=prov, model=mod, temperature=0.3, max_tokens=1000, agent_mode=True, streaming=False)
    print("Provider Config:", config)
    messages = build_messages([{"role": "user", "content": "Hello"}], config)
    print("Messages built:", len(messages))
except Exception as e:
    import traceback
    print("Exception during LLM config/agent build:")
    traceback.print_exc()
