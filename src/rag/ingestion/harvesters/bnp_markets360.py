"""
BNP Paribas Markets 360 Research Harvester.
Targets BNP Paribas Global Markets / Markets 360 institutional research portal.
"""
from __future__ import annotations

import re

from src.rag.ingestion.harvesters.web_portal import ConfigurableWebHarvester


class BNPParibasHarvester(ConfigurableWebHarvester):
    """Concrete harvester for BNP Paribas Markets 360 research publications."""

    portal_id = "bnp"
    portal_name = "BNP Paribas Markets 360"
    login_url = "https://markets360.bnpparibas.com/"
    research_url = "https://markets360.bnpparibas.com/"
    default_category = "Global Economics"
    embedded_state_js = (
        "() => (window.__MARKETS360_REPORTS__ || window.__BNP_RESEARCH__ "
        "|| window.__REPORTS_DATA__ || window.__NEXT_DATA__?.props?.pageProps?.reports || null)"
    )
    blocked_url_tokens = (
        "ssologin.bnpparibas.com",
        "cib.bnpparibas/login",
        "/welcome/login",
        "/login",
        "/signin",
        "/sign-in",
        "/sso",
        "/oauth",
        "/auth/",
        "/saml",
        "/register",
        "/registration",
        "/public/",
    )
    live_link_substrings = (
        ".pdf",
        "/pdf",
        "/publications/",
        "/publication/",
        "/research/",
        "/article/",
        "/documents/",
        "/gm/commons/",
    )
    report_url_regex = re.compile(
        r"/(?:publications?|research|articles?|documents?|reports?)/([a-zA-Z0-9_-]{5,})(?:\.pdf|\.html|/|$)",
        re.IGNORECASE,
    )

    def _infer_category(self, title: str) -> str:
        cat = super()._infer_category(title)
        if cat == "Quantitative Strategy":
            return "Macro Quantitative Strategy"
        return cat
