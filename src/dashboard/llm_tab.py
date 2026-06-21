import streamlit as st
import plotly.graph_objects as go
from src.strategies.central_bank_nlp import get_central_bank_sentiment, get_rolling_sentiment_timeseries
from src.core.llm_agent import run_agent, stream_agent, build_messages
from src.core.llm_providers import load_provider_config

_HISTORY_KEY = "llm_chat_history"


def _init_chat_state() -> None:
    if _HISTORY_KEY not in st.session_state:
        st.session_state[_HISTORY_KEY] = []


def _render_chat_history() -> None:
    for msg in st.session_state[_HISTORY_KEY]:
        with st.chat_message(msg["role"]):
            st.write(msg["content"])


def _build_agent_config(provider: str, model: str, temperature: float, max_tokens: int):
    return load_provider_config(
        provider=provider,
        model=model,
        temperature=temperature,
        max_tokens=max_tokens,
    )


def _call_agent_stream(messages, config):
    """
    Stream an LLM response. Yields text chunks. Falls back to a non-streaming
    call if the provider / model does not support streaming.
    """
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
    providers = ["deepseek", "openai", "anthropic", "minimax", "groq", "ollama"]
    provider_labels = {
        "deepseek": "DeepSeek",
        "openai": "OpenAI",
        "anthropic": "Anthropic",
        "minimax": "MiniMax",
        "groq": "Groq",
        "ollama": "Ollama (local)",
    }

    c1, c2, c3 = st.columns([1, 1, 1])
    with c1:
        provider_key = st.selectbox(
            "Provider",
            providers,
            format_func=lambda k: provider_labels.get(k, k),
            key="llm_provider",
        )
    with c2:
        model = st.text_input("Model (optional)", value="", key="llm_model")
    with c3:
        temperature = st.slider("Temperature", 0.0, 1.5, 0.3, 0.05, key="llm_temperature")

    max_tokens = st.number_input(
        "Max tokens", min_value=128, max_value=8192, value=2048, step=128, key="llm_max_tokens"
    )

    try:
        config = _build_agent_config(provider_key, model, float(temperature), int(max_tokens))
    except Exception as exc:
        st.error(f"Failed to build provider config: {exc}")
        config = None

    if config is not None and not config.api_key and provider_key not in ("ollama",):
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
                st.plotly_chart(fig, width="stretch")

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
