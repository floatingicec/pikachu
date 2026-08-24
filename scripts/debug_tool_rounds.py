import sys
sys.path.insert(0, "U:/PythonN")
from src.core.llm_profiles import get_active_profile
from src.core.llm_providers import load_provider_config, get_provider
from src.core.llm_tools import get_registry
from src.core.llm_agent import build_messages

p = get_active_profile()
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
provider = get_provider(config)
reg = get_registry()
tools_openai = reg.format_for_openai()

messages = build_messages([{"role": "user", "content": "What is the latest USD/KRW rate and US 10Y yield?"}], config)
loop_messages = list(messages)

for r in range(3):
    print(f"\n--- Round {r} ---")
    resp = provider.chat_completion(loop_messages, tools=tools_openai, stream=False)
    print("Response obj:", type(resp))
    tool_calls = provider.parse_tool_calls(resp)
    print("Parsed tool calls:", tool_calls)
    text = provider.extract_text(resp)
    print("Extracted text:", repr(text))
    
    if not tool_calls:
        print("No more tool calls, done.")
        break
        
    for tc in tool_calls:
        res = reg.execute(tc.name, tc.args)
        res.call_id = tc.call_id
        print(f"Tool {tc.name}({tc.args}) -> result snippet: {res.content[:100]}")
        
    msg = resp.choices[0].message
    loop_messages.append(msg.model_dump() if hasattr(msg, "model_dump") else dict(msg))
    for tc in tool_calls:
        res = reg.execute(tc.name, tc.args)
        res.call_id = tc.call_id
        loop_messages.append(provider.format_tool_result(res))
