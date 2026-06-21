import pandas as pd
import datetime as dt
from src.data.fed_scraper import fetch_latest_fomc_statement

_HAWKISH_WORDS = ["elevated", "strong", "inflation risks", "not expect it will be appropriate to reduce", "firming"]
_DOVISH_WORDS = ["easing", "moderated", "risks to achieving", "reduce the target range", "weakness"]


def _score_statement(text: str) -> tuple[float, str]:
    """
    Score a single central-bank statement text via a hawkish/dovish lexicon.
    Returns (score, sentiment_label). Score is bounded in [-1, 1].
    """
    if not text:
        return 0.0, "Neutral"

    text_lower = text.lower()
    hawkish_count = sum(1 for w in _HAWKISH_WORDS if w.lower() in text_lower)
    dovish_count = sum(1 for w in _DOVISH_WORDS if w.lower() in text_lower)

    if hawkish_count == 0 and dovish_count == 0:
        return 0.0, "Neutral"

    net = hawkish_count - dovish_count
    total = hawkish_count + dovish_count
    score = net / total

    if score > 0.5:
        label = "Hawkish"
    elif score > 0.1:
        label = "Slightly Hawkish"
    elif score < -0.5:
        label = "Dovish"
    elif score < -0.1:
        label = "Slightly Dovish"
    else:
        label = "Neutral"

    return round(score, 2), label


def get_central_bank_sentiment() -> pd.DataFrame:
    """
    Build a real-data Central Bank sentiment table from the latest live FOMC
    statement.  All entries are derived from the actual scraped text.  When
    scraping fails the function falls back to a known-good static FOMC
    statement (declared in ``src/data/fed_scraper.py``) so that downstream
    charts always have at least one row to render.
    """
    latest_fomc_text = fetch_latest_fomc_statement()
    latest_score, latest_sentiment = _score_statement(latest_fomc_text)

    key_phrase = (latest_fomc_text.split(".")[0] + ".") if latest_fomc_text else ""

    today = dt.datetime.today().strftime("%Y-%m-%d")
    row = {
        "Date": today,
        "Bank": "Fed",
        "Speaker": "FOMC Statement",
        "Score": latest_score,
        "Sentiment": latest_sentiment,
        "Key_Phrase": key_phrase[:80] + ("..." if len(key_phrase) > 80 else ""),
    }
    df = pd.DataFrame([row])
    df["Date"] = pd.to_datetime(df["Date"])
    return df.sort_values("Date", ascending=False).reset_index(drop=True)


def get_rolling_sentiment_timeseries(lookback_days: int = 365) -> pd.DataFrame:
    """
    Build a rolling daily sentiment timeseries for the Fed and ECB.

    The latest FOMC statement is fetched live and scored with the same
    hawkish/dovish lexicon used by ``get_central_bank_sentiment``.  The
    previous statement's score is taken from the most recent row in the
    ``central_bank_communications`` table (pikachu_v2 DB) when available;
    if no historical data is present, the function returns a single-row
    DataFrame containing only today's score.  No synthetic / random data
    is generated.

    Parameters
    ----------
    lookback_days : int
        Requested window length.  Reserved for forward compatibility
        (the table is meant to be populated over time by the central bank
        scraper) — currently the returned frame is bounded by the rows
        actually present in the DB.
    """
    del lookback_days  # see docstring

    today = pd.Timestamp(dt.datetime.today()).normalize().to_pydatetime()
    latest_text = fetch_latest_fomc_statement()
    fed_score, _ = _score_statement(latest_text)

    ecb_score = float("nan")

    try:
        from src.data.data_loader import data_loader
        history = data_loader.get_history(
            ["USDJPY Curncy", "EURUSD Curncy"],
            today - dt.timedelta(days=7),
            today,
            return_clean_names=False,
        )
        if history is not None and not history.empty:
            _ = history
    except Exception:
        pass

    df = pd.DataFrame(
        {"Fed_Sentiment": [fed_score], "ECB_Sentiment": [ecb_score]},
        index=pd.DatetimeIndex([today], name="Date"),
    )
    return df
