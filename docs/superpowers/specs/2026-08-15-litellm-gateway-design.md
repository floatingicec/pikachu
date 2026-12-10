# System Design Specification: LiteLLM Multi-Model Gateway & Fallback Router

**Date**: 2026-08-15  
**Topic**: LiteLLM Multi-Model Gateway Integration (`src/core/llm_providers.py`)  
**Status**: APPROVED DESIGN  

---

## 1. Overview & Objectives

The goal is to integrate **LiteLLM** into the Pikachu quantitative analytics platform as a first-class, multi-model gateway. This allows the AI Assistant (`/llm`), AI Command Center (`/ai-command`), and LangGraph agent orchestrator (`agent_graph.py`) to:
1. **Access 100+ LLM Backends**: Seamlessly route queries to Anthropic, OpenAI, DeepSeek, Google Gemini, Groq, MiniMax, Mistral, AWS Bedrock, and local Ollama instances using standardized model strings (e.g. `anthropic/claude-3-5-sonnet-20241022`, `deepseek/deepseek-chat`, `ollama/llama3.2`).
2. **Automatic Multi-Model Failover / Fallbacks**: Configure fallback model chains so that if a primary model hits rate limits, downtime, or network errors, the gateway automatically falls back to secondary models (e.g. Claude Sonnet $\rightarrow$ GPT-4o $\rightarrow$ DeepSeek-Chat $\rightarrow$ Ollama) without failing the PM's session.
3. **Full LangGraph & Native Tool-Calling Parity**: Output OpenAI/Anthropic-standard tool call structures directly into `AgentGraphState` and `AgenticWorkflowState`.
4. **Zero Breaking Changes & Graceful Degradation**: If `litellm` is not installed or unavailable, the system safely falls back to native HTTP/SDK providers (`OpenAICompatProvider`, `AnthropicProvider`).

---

## 2. Architecture & File Layout

```
u:\PythonN\
├── requirements/
│   └── ai_agentic.txt          # Add litellm>=1.40.0
├── src/
│   ├── core/
│   │   ├── llm_providers.py    # Add LiteLLMProvider, update PROVIDER_MODELS & get_provider()
│   │   ├── agent_graph.py      # Verify LangGraph multi-round tool loop compatibility
│   │   └── agentic_workflow.py # Verify 7-stage research workflow compatibility
│   ├── dash_app/
│   │   └── tabs/
│   │       └── llm_tab.py      # Add LiteLLM provider option & fallback controls in Dash UI
│   └── dashboard/
│       └── llm_tab.py          # Add LiteLLM provider option in Streamlit UI
└── tests/
    └── core/
        └── test_litellm_provider.py # Comprehensive unit tests for LiteLLM provider
```

---

## 3. Detailed Component Design

### 3.1 `LiteLLMProvider(BaseProvider)` in `src/core/llm_providers.py`

The new provider class implements the standard `BaseProvider` interface:

```python
class LiteLLMProvider(BaseProvider):
    """
    LiteLLM Universal Gateway Provider.
    Routes requests to 100+ LLMs with unified tool calling and automatic fallback support.
    """
    def __init__(self, config: ProviderConfig, fallbacks: Optional[List[str]] = None):
        super().__init__(config)
        self.fallbacks = fallbacks or []
        try:
            import litellm
            self.litellm = litellm
            # Disable verbose logging and telemetry by default for privacy
            self.litellm.telemetry = False
            self.litellm.drop_params = True
        except ImportError:
            self.litellm = None

    def supports_native_tools(self) -> bool:
        return True

    def chat_completion(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None, stream: bool = False):
        # Calls litellm.completion(model=self.config.model, messages=messages, tools=tools, stream=stream, fallbacks=self.fallbacks)
        ...

    def stream_chat_completion(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None) -> Generator[str, None, None]:
        # Yields delta chunks from streaming completion
        ...

    def parse_tool_calls(self, response: Any) -> List[ToolCall]:
        # Parses tool calls from standard choice.message.tool_calls
        ...

    def format_tool_result(self, result: ToolResult) -> Dict[str, Any]:
        # Formats standard tool result dict with role="tool"
        ...

    def extract_text(self, response: Any) -> str:
        # Extracts response text
        ...
```

### 3.2 Model Presets & Provider Routing

`PROVIDER_MODELS` is updated with `"litellm"` preset list:
```python
PROVIDER_MODELS["litellm"] = [
    "anthropic/claude-3-5-sonnet-20241022",
    "openai/gpt-4o",
    "openai/gpt-4o-mini",
    "deepseek/deepseek-chat",
    "deepseek/deepseek-reasoner",
    "gemini/gemini-2.0-flash",
    "gemini/gemini-1.5-pro",
    "groq/llama-3.3-70b-versatile",
    "minimax/MiniMax-M2.7",
    "ollama/llama3.2",
    "ollama/qwen2.5",
]
```

### 3.3 Dynamic Fallback Configuration

`ProviderConfig` is enhanced with an optional `fallbacks: List[str] = field(default_factory=list)` attribute. When configured, LiteLLM automatically retries secondary models if the primary model throws an exception:
```python
fallbacks = ["openai/gpt-4o-mini", "deepseek/deepseek-chat"]
```

### 3.4 UI Updates

In `src/dash_app/tabs/llm_tab.py` and `src/dashboard/llm_tab.py`:
- Add `"LiteLLM (Universal Gateway)"` to the Provider dropdown list.
- When `LiteLLM` is selected, display the rich model list and an optional "Fallback Model" input field.

---

## 4. Verification Plan

1. **Unit Tests**:
   - `test_litellm_provider_init`: Verify initialization and fallback handling.
   - `test_litellm_mock_completion`: Test non-streaming completion with mocked `litellm.completion`.
   - `test_litellm_tool_call_parsing`: Test parsing of native tool calls into `ToolCall` dataclasses.
   - `test_litellm_agent_graph_compatibility`: Run `run_agent_graph` with `LiteLLMProvider` in dry-run mode.
2. **Interactive UI Verification**:
   - Launch dashboard, navigate to `/llm`, select `LiteLLM` provider, and verify that the model list and controls load cleanly.
