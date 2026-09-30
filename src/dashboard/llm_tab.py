import streamlit as st
import plotly.graph_objects as go
from src.strategies.central_bank_nlp import get_central_bank_sentiment, get_rolling_sentiment_timeseries
from src.core.llm_agent import run_agent, stream_agent, build_messages
from src.core.llm_providers import build_models_endpoint_url, list_provider_models, load_provider_config

import json
import os

_HISTORY_KEY = "llm_chat_history"
CONFIG_FILE_PATH = os.path.join(os.path.dirname(__file__), "llm_config.json")


def _save_current_config() -> None:
    try:
        config_data = {
            "provider": st.session_state.get("llm_provider", "openai"),
            "model": st.session_state.get("llm_model", ""),
            "temperature": st.session_state.get("llm_temperature", 0.3),
            "max_tokens": st.session_state.get("llm_max_tokens", 2048),
            "custom_base_url": st.session_state.get("llm_custom_base_url", ""),
            "custom_api_key": st.session_state.get("llm_custom_api_key", ""),
            "custom_agent_mode": st.session_state.get("llm_custom_agent_mode", False),
            "custom_streaming": st.session_state.get("llm_custom_streaming", False),
        }
        with open(CONFIG_FILE_PATH, "w", encoding="utf-8") as f:
            json.dump(config_data, f, indent=2)
    except Exception:
        pass


def _load_saved_config() -> None:
    try:
        if os.path.exists(CONFIG_FILE_PATH):
            with open(CONFIG_FILE_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
            st.session_state["llm_provider"] = data.get("provider", "openai")
            st.session_state["llm_model"] = data.get("model", "")
            st.session_state["llm_temperature"] = data.get("temperature", 0.3)
            st.session_state["llm_max_tokens"] = data.get("max_tokens", 2048)
            st.session_state["llm_custom_base_url"] = data.get("custom_base_url", "")
            st.session_state["llm_custom_api_key"] = data.get("custom_api_key", "")
            st.session_state["llm_custom_agent_mode"] = data.get("custom_agent_mode", False)
            st.session_state["llm_custom_streaming"] = data.get("custom_streaming", False)
    except Exception:
        pass


def _init_chat_state() -> None:
    if _HISTORY_KEY not in st.session_state:
        st.session_state[_HISTORY_KEY] = []
    _load_saved_config()


def _render_chat_history() -> None:
    for msg in st.session_state[_HISTORY_KEY]:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])


def _build_agent_config(
    provider: str,
    model: str,
    temperature: float,
    max_tokens: int,
    custom_base_url: str = "",
    custom_api_key: str = "",
    agent_mode: bool = True,
    streaming: bool = True,
):
    return load_provider_config(
        provider=provider,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
        custom_base_url=custom_base_url,
        custom_api_key=custom_api_key,
        agent_mode=agent_mode,
        streaming=streaming,
    )


def _ensure_custom_provider_defaults() -> None:
    st.session_state.setdefault("llm_custom_base_url", "http://localhost:11434/v1")
    st.session_state.setdefault("llm_custom_api_key", "")
    st.session_state.setdefault("llm_custom_agent_mode", False)
    st.session_state.setdefault("llm_custom_streaming", False)


def _call_agent_stream(messages, config):
    """
    Stream an LLM response. Yields text chunks. Falls back to a non-streaming
    call if the provider / model does not support streaming.
    """
    if not getattr(config, "streaming", True):
        text, _ = run_agent(messages, config)
        yield text
        return
    try:
        for chunk in stream_agent(messages, config):
            yield chunk
    except Exception as exc:
        try:
            text, _ = run_agent(messages, config)
            yield text
        except Exception as inner_exc:
            yield (
                f"LLM call failed ({type(exc).__name__}: {exc}); "
                f"fallback error: {type(inner_exc).__name__}: {inner_exc}"
            )


def _active_provider_block() -> None:
    """
    Render the provider/model/temperature controls and remember them in
    ``st.session_state`` so the chat input below can read them.
    """
    providers = ["litellm", "openai", "deepseek", "anthropic", "minimax", "groq", "ollama", "custom"]
    provider_labels = {
        "litellm": "LiteLLM (Universal Gateway)",
        "openai": "OpenAI",
        "deepseek": "DeepSeek",
        "anthropic": "Anthropic",
        "minimax": "MiniMax",
        "groq": "Groq",
        "ollama": "Ollama (local)",
        "custom": "Custom",
    }

    c1, c2, c3 = st.columns([1, 1, 1])
    with c1:
        provider_key = st.selectbox(
            "Provider",
            providers,
            format_func=lambda k: provider_labels.get(k, k),
            key="llm_provider",
        )
    custom_base_url = ""
    custom_api_key = ""
    agent_mode = True
    streaming = True
    with c2:
        model = st.text_input("Model (optional)", value="", key="llm_model")
    with c3:
        temperature = st.slider("Temperature", 0.0, 1.5, 0.3, 0.05, key="llm_temperature")

    if provider_key == "custom":
        _ensure_custom_provider_defaults()
        cc1, cc2, cc3 = st.columns([2, 1, 1])
        with cc1:
            custom_base_url = st.text_input(
                "Base URL",
                key="llm_custom_base_url",
                help="OpenAI-compatible endpoint root, for example http://localhost:4000/v1",
            )
        with cc2:
            st.selectbox(
                "LLM format",
                ["OpenAI-compatible"],
                key="llm_custom_format",
                help="Anthropic-compatible custom endpoints can be added later.",
            )
        with cc3:
            custom_api_key = st.text_input(
                "API key",
                type="password",
                key="llm_custom_api_key",
            )

        st.caption(f"Model discovery endpoint: `{build_models_endpoint_url(custom_base_url)}`")
        agent_mode = st.checkbox(
            "Agent tools",
            key="llm_custom_agent_mode",
            help="Enable dashboard tool-calling prompts. Leave off if the provider blocks agent/tool instructions.",
        )
        streaming = st.checkbox(
            "Streaming",
            key="llm_custom_streaming",
            help="Enable token streaming. Leave off if the provider blocks streaming/SSE requests.",
        )

        fetch_cols = st.columns([1, 3])
        with fetch_cols[0]:
            fetch_models = st.button("Fetch Models", key="llm_fetch_models")
        with fetch_cols[1]:
            fetched_models = st.session_state.get("llm_custom_models", [])
            if fetched_models:
                model = st.selectbox(
                    "Available models",
                    fetched_models,
                    index=fetched_models.index(model) if model in fetched_models else 0,
                    key="llm_custom_model_select",
                )

        if fetch_models:
            try:
                probe_config = _build_agent_config(
                    provider="custom",
                    model=model,
                    temperature=float(temperature),
                    max_tokens=128,
                    custom_base_url=custom_base_url,
                    custom_api_key=custom_api_key,
                    agent_mode=agent_mode,
                    streaming=streaming,
                )
                models = list_provider_models(probe_config)
                st.session_state["llm_custom_models"] = models
                if models:
                    st.success(f"Found {len(models)} model(s).")
                    st.rerun()
                else:
                    st.warning("No models returned from the custom endpoint.")
            except Exception as exc:
                st.error(f"Could not fetch models: {exc}")

    max_tokens = st.number_input(
        "Max tokens", min_value=128, max_value=8192, value=2048, step=128, key="llm_max_tokens"
    )

    try:
        config = _build_agent_config(
            provider_key,
            model,
            float(temperature),
            int(max_tokens),
            custom_base_url=custom_base_url,
            custom_api_key=custom_api_key,
            agent_mode=agent_mode,
            streaming=streaming,
        )
    except Exception as exc:
        st.error(f"Failed to build provider config: {exc}")
        config = None

    if config is not None and not config.api_key and provider_key not in ("ollama", "custom"):
        st.warning(
            f"⚠️ No API key found in environment for **{provider_labels[provider_key]}**. "
            f"Set `{provider_key.upper()}_API_KEY` to enable live LLM responses."
        )

    st.session_state["llm_config"] = config
    st.session_state["llm_provider_label"] = provider_labels[provider_key]


def render_llm_assistant_tab():
    st.markdown('<p class="pika-section">🤖 LLM Assistant & NLP</p>', unsafe_allow_html=True)

    tab1, tab2 = st.tabs(["Chat Assistant", "Central Bank NLP"])

    with tab1:
        st.subheader("Chat Assistant")
        st.caption(
            "Ask questions about your portfolio, markets, or macro environment. "
            "The agent has access to real-time MariaDB, Bloomberg (if connected), and FRED tools."
        )

        _init_chat_state()
        _active_provider_block()

        config = st.session_state.get("llm_config")
        provider_label = st.session_state.get("llm_provider_label", "")

        if st.button("🗑️ Clear chat", key="llm_clear_chat"):
            st.session_state[_HISTORY_KEY] = []
            st.rerun()

        _render_chat_history()

        user_input = st.chat_input("Enter your message here...")
        if user_input:
            st.session_state[_HISTORY_KEY].append({"role": "user", "content": user_input})
            with st.chat_message("user"):
                st.write(user_input)

            with st.chat_message("assistant"):
                if config is None:
                    st.error("LLM provider not configured.")
                else:
                    placeholder = st.empty()
                    buffer = ""
                    try:
                        messages = build_messages(st.session_state[_HISTORY_KEY], config)
                        for chunk in _call_agent_stream(messages, config):
                            buffer += chunk
                            placeholder.markdown(buffer + "▌")
                        placeholder.markdown(buffer)
                    except Exception as exc:
                        st.error(f"LLM error ({provider_label}): {exc}")
                        buffer = f"⚠️ Could not reach **{provider_label}**: {exc}"
                        placeholder.markdown(buffer)

                st.session_state[_HISTORY_KEY].append(
                    {"role": "assistant", "content": buffer}
                )

    with tab2:
        st.subheader("Central Bank NLP Sentiment (Hawk vs Dove)")
        st.caption(
            "Latest sentiment is computed live from the most recent FOMC statement "
            "(scraped from federalreserve.gov). Historical entries come from the "
            "`central_bank_communications` SQL table once populated."
        )

        ts_df = get_rolling_sentiment_timeseries()

        if ts_df is None or ts_df.empty:
            st.warning("No central bank sentiment data available right now.")
        else:
            fig = go.Figure()
            if "Fed_Sentiment" in ts_df.columns and ts_df["Fed_Sentiment"].notna().any():
                fig.add_trace(go.Scatter(
                    x=ts_df.index,
                    y=ts_df["Fed_Sentiment"],
                    mode="lines+markers",
                    name="Fed Sentiment",
                    line=dict(color="blue"),
                ))
            if "ECB_Sentiment" in ts_df.columns and ts_df["ECB_Sentiment"].notna().any():
                fig.add_trace(go.Scatter(
                    x=ts_df.index,
                    y=ts_df["ECB_Sentiment"],
                    mode="lines+markers",
                    name="ECB Sentiment",
                    line=dict(color="gold"),
                ))

            if not fig.data:
                st.info("Live Fed statement did not contain hawkish/dovish keywords — neutral.")
            else:
                fig.update_layout(
                    title="Rolling CB NLP Sentiment (Positive = Hawkish, Negative = Dovish)",
                    yaxis_title="NLP Score",
                    template="plotly_dark" if st.get_option("theme.base") == "dark" else "plotly_white",
                )
                st.plotly_chart(fig, use_container_width=True)

        st.write("Recent Central Bank Communications Analysis")
        events_df = get_central_bank_sentiment()

        if events_df is None or events_df.empty:
            st.warning("No recent central-bank communications available.")
        else:
            def highlight_sentiment(val):
                if isinstance(val, str) and "Hawkish" in val:
                    return "color: red; font-weight: bold"
                if isinstance(val, str) and "Dovish" in val:
                    return "color: green; font-weight: bold"
                return ""

            st.dataframe(
                events_df.style.applymap(highlight_sentiment, subset=["Sentiment"]),
                width="stretch",
            )


render_llm_agent_tab = render_llm_assistant_tab

