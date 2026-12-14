"""
Deutsche Bank Research Harvester.
Targets Deutsche Bank institutional research portal (research.db.com / Autobahn).
"""
from __future__ import annotations

import re

from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester


class DeutscheBankHarvester(ConfigurableWebHarvester):
    """Concrete harvester for Deutsche Bank institutional research publications."""

    portal_id = "db"
    portal_name = "Deutsche Bank Research"
    login_url = "https://research.db.com/Research/"
    research_url = "https://research.db.com/Research/"
    default_category = "Global Economics"
    embedded_state_js = (
        "() => (window.__DB_RESEARCH__ || window.__REPORTS_DATA__ "
        "|| window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    blocked_url_tokens = (
        "/welcome/login",
        "/login",
        "/signin",
        "/sign-in",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "/adfs",
        "/register",
        "/research/register",
        "/registration",
        "/enroll",
        "login.db.com",
        "sso.db.com",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/Research/Document",
        "/research/document",
        "/Research/Publication",
        "/PROD/",
        "Document/Redirect",
    )
    report_url_regex = re.compile(
        r"(?:/Research/(?:Document|Publication|Report)[^/]*[/?](?:.*?(?:docId|id|documentId)=)?|/(?:reports?|publications?)/)([a-zA-Z0-9_-]{4,})",
        re.IGNORECASE,
    )

    def _infer_category(self, title: str) -> str:
        cat = super()._infer_category(title)
        if cat == "G10 FX Strategy":
            return "FX Strategy"
        if cat == "Global Rates Strategy":
            return "Rates Research"
        return cat
