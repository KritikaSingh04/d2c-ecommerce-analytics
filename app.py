"""Ask the Data: a chat app that answers business questions about the Olist data.

Run:  streamlit run app.py
"""
import math

import pandas as pd
import streamlit as st

import nl2sql

EXAMPLES = [
    "Which 5 categories brought in the most revenue?",
    "What share of customers ever placed a second order?",
    "How did monthly GMV change during 2018?",
    "Which states have the highest late delivery rate?",
    "What is the average order value for health_beauty vs all orders?",
    "Which month had the most orders?",
]
MONEY_WORDS = ("gmv", "revenue", "value", "aov", "price", "spend", "sales", "lifetime", "freight")
PCT_WORDS = ("pct", "percent", "percentage")
RATIO_WORDS = ("rate", "share", "ratio")

st.set_page_config(page_title="Ask the Data", page_icon="💬", layout="centered")


# ---------- setup (cached) ----------
@st.cache_resource
def setup():
    bq = nl2sql.get_bq_client()
    return bq, nl2sql.build_schema_text(bq)


@st.cache_resource
def model_choices() -> list[str]:
    """Default model first, then other Gemini Flash/Pro text models this key can use."""
    try:
        names = [m for m in nl2sql.list_models(nl2sql.get_llm())
                 if m.startswith("gemini") and ("flash" in m or "pro" in m)
                 and not any(x in m for x in ("tts", "image", "live", "audio", "embedding"))]
    except Exception:
        names = []
    return [nl2sql.DEFAULT_MODEL] + [m for m in names if m != nl2sql.DEFAULT_MODEL]


# ---------- formatting helpers ----------
ACRONYMS = {"gmv": "GMV", "aov": "AOV", "pct": "%", "id": "ID"}


def label(col: str) -> str:
    """order_month -> Order month, gmv -> GMV"""
    words = col.replace("_", " ").strip().split()
    words = [ACRONYMS.get(w.lower(), w.lower()) for w in words]
    text = " ".join(words)
    return text[0].upper() + text[1:] if text else col


def fmt(value, col: str, col_max: float) -> str:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return ""
    if hasattr(value, "strftime"):
        return value.strftime("%b %Y") if "month" in col.lower() else value.strftime("%d %b %Y")
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return str(value)
    name = col.lower()
    if any(w in name for w in PCT_WORDS):
        return f"{value:,.1f}%"
    if any(w in name for w in RATIO_WORDS) and col_max <= 1:
        return f"{value * 100:,.1f}%"
    if any(w in name for w in MONEY_WORDS):
        return f"R$ {value:,.2f}" if abs(value) < 1000 else f"R$ {value:,.0f}"
    if float(value).is_integer():
        return f"{int(value):,}"
    return f"{value:,.2f}"


def pretty_table(df: pd.DataFrame) -> pd.DataFrame:
    out = pd.DataFrame()
    for col in df.columns:
        numeric = pd.api.types.is_numeric_dtype(df[col]) and not pd.api.types.is_bool_dtype(df[col])
        col_max = df[col].abs().max() if numeric and len(df) else 0
        out[label(col)] = [fmt(v, col, col_max) for v in df[col]]
    return out


def chart_frame(df: pd.DataFrame) -> pd.DataFrame | None:
    """Label column + first numeric column, if the result looks chartable."""
    if df is None or len(df) < 2 or df.shape[1] < 2:
        return None
    x = df.columns[0]
    numeric = [c for c in df.columns[1:]
               if pd.api.types.is_numeric_dtype(df[c]) and not pd.api.types.is_bool_dtype(df[c])]
    if not numeric:
        return None
    frame = df[[x, numeric[0]]].copy()
    frame[x] = frame[x].astype(str)
    return frame.set_index(x).rename(columns={numeric[0]: label(numeric[0])})


# ---------- rendering one answer ----------
def show_answer(ans: nl2sql.Answer) -> None:
    if ans.error:
        st.warning(f"I couldn't answer that one. {ans.error}\n\n"
                   "Try rephrasing, or ask about orders, revenue, customers, categories, "
                   "payments or deliveries.")
    else:
        df = ans.data
        if ans.summary:
            st.markdown(f"**{ans.summary}**")
        elif ans.explanation:
            st.markdown(ans.explanation)

        if df is not None and len(df) == 1 and df.shape[1] == 1:
            col, value = df.columns[0], df.iloc[0, 0]
            is_number = isinstance(value, (int, float)) and not isinstance(value, bool)
            st.metric(label(col), fmt(value, col, abs(value) if is_number else 0))
        elif df is not None and len(df) == 0:
            st.info("No rows matched this question.")
        elif df is not None:
            chart = chart_frame(df)
            if chart is not None:
                tab_chart, tab_table = st.tabs(["📊 Chart", "📋 Table"])
                with tab_chart:
                    x = df.columns[0]
                    if "month" in x.lower() or "date" in x.lower() or hasattr(df[x].iloc[0], "strftime"):
                        st.line_chart(chart)
                    else:
                        st.bar_chart(chart, horizontal=len(chart) > 6)
                with tab_table:
                    st.dataframe(pretty_table(df), hide_index=True, width="stretch")
            else:
                st.dataframe(pretty_table(df), hide_index=True, width="stretch")

    if ans.sql:
        with st.expander("🔍 See how I got this"):
            if ans.explanation:
                st.markdown(ans.explanation)
            st.code(ans.sql, language="sql")
            st.caption(f"{ans.model} · {ans.attempts} attempt(s) · {ans.input_tokens:,} in / "
                       f"{ans.output_tokens:,} out tokens · {ans.bytes_processed / 1e6:.1f} MB scanned · "
                       f"{ans.seconds}s")
            for line in ans.log:
                st.caption(f"Self-corrected: {line}")


# ---------- page ----------
if "chat" not in st.session_state:
    st.session_state.chat = []  # list of (question, Answer)

with st.sidebar:
    st.markdown("### ⚙️ Settings")
    model = st.selectbox("Gemini model", model_choices())
    if st.button("🗑️ Clear chat", width="stretch"):
        st.session_state.chat = []
        st.rerun()
    with st.expander("📚 What data can I ask about?"):
        st.markdown("Brazilian marketplace orders, **Jan 2017 to Aug 2018**, money in **R$**.")
        for table, desc in nl2sql.TABLE_DESCRIPTIONS.items():
            st.markdown(f"**{label(table)}**: {desc}")
    st.caption("Answers are generated by Gemini and checked before running: read-only queries, "
               "approved tables only, 1 GB cost cap.")

st.title("💬 Ask the Data")
st.caption("Ask a question about orders, revenue, customers, categories or deliveries, in plain English.")

try:
    bq, schema_text = setup()
except Exception as exc:
    st.error(f"Could not connect to BigQuery: {exc}")
    st.stop()

# Example questions as clickable chips while the chat is empty
picked = None
if not st.session_state.chat:
    st.markdown("##### Try one of these")
    cols = st.columns(2)
    for i, ex in enumerate(EXAMPLES):
        if cols[i % 2].button(ex, key=f"ex{i}", width="stretch"):
            picked = ex

# Conversation so far
for question, ans in st.session_state.chat:
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        show_answer(ans)

typed = st.chat_input("Ask a question, e.g. Which month had the most orders?")
question = (typed or picked or "").strip()

if question:
    with st.chat_message("user"):
        st.markdown(question)
    with st.chat_message("assistant"):
        with st.spinner("Thinking..."):
            history = [(q, a.sql) for q, a in st.session_state.chat if a.sql and not a.error]
            ans = nl2sql.ask(question, bq, schema_text, model=model,
                             history=history, explain_result=True)
        show_answer(ans)
    st.session_state.chat.append((question, ans))
    if picked:
        st.rerun()  # hide the example chips once the chat has started
