import sys
sys.path.insert(0, "U:/PythonN")
import os
import dash
from src.dash_app.tabs.llm_tab import layout, switch_llm_tab, switch_profile_in_chat, handle_llm_chat

print("[1] Testing layout()...")
lay = layout()
print("Layout generated successfully.")

print("[2] Testing switch_llm_tab('tab-chat')...")
res_chat = switch_llm_tab('tab-chat')
print("Switch to tab-chat OK:", res_chat[:2])

print("[3] Testing switch_llm_tab('tab-nlp')...")
try:
    res_nlp = switch_llm_tab('tab-nlp')
    print("Switch to tab-nlp OK:", res_nlp[:2])
except Exception as e:
    import traceback
    print("Error in tab-nlp:")
    traceback.print_exc()

print("[4] Testing handle_llm_chat (Empty / Initial)...")
chat_out = handle_llm_chat(None, None, None, None, None, None, None, None, None, None, None)
print("Initial chat handle OK, messages:", len(chat_out[0]))

print("[5] Testing handle_llm_chat (Send message)...")
try:
    chat_out2 = handle_llm_chat(1, None, None, "custom", "gemini-3.7-flash-high", 0.3, "Hello", 1000, "password1", "https://model2.rosematcha.cc/antigravity/v1", "Antigravity Gateway (Rosematcha)")
    print("Send chat message OK, status:", chat_out2[2])
    print("Assistant response:", chat_out2[0][-1])
except Exception as e:
    import traceback
    print("Error in send chat:")
    traceback.print_exc()
