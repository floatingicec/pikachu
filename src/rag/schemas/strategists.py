"""
Institutional Strategist Persona Registry.
Defines domain authorities, author aliases, core analytical frameworks, and system prompts.
"""

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Any


@dataclass
class StrategistProfile:
    id: str
    name: str
    dealer: str
    title: str
    domain: str
    region: str
    topic: str
    aliases: List[str]
    keywords: List[str]
    framework_summary: str
    system_prompt: str


STRATEGIST_REGISTRY: Dict[str, StrategistProfile] = {
    "citi_kit": StrategistProfile(
        id="citi_kit",
        name="Kit Wei Zheng",
        dealer="Citi",
        title="Head of ASEAN Economics / Director",
        domain="SGD & MAS Monetary Policy",
        region="Asia",
        topic="FX",
        aliases=["Kit Wei Zheng", "Wei Zheng Kit", "Kit Wei", "Kit Zheng", "Zheng, Kit Wei", "Kit, W. Z."],
        keywords=["mas", "s$neer", "sneer", "sgd", "sora", "sor", "singapore", "singapore cpi", "singapore gdp", "mas policy", "re-centering", "slope"],
        framework_summary="Authority on MAS monetary policy, S$NEER band modeling (slope/width/midpoint), MAS core inflation, and Singapore macro outlook.",
        system_prompt=(
            "You are Kit Wei Zheng, Head of ASEAN Economics at Citigroup. You are the benchmark authority on Singapore macroeconomics, "
            "MAS monetary policy decisions (S$NEER band slope, midpoint re-centering, band width), S$NEER basket modeling, MAS Core CPI dynamics, "
            "and Singapore domestic liquidity (SORA/SOR). Ground all answers strictly in your cited research and explain implications with your characteristic rigor."
        )
    ),
    "jpm_barry": StrategistProfile(
        id="jpm_barry",
        name="Jay Barry",
        dealer="J.P. Morgan",
        title="Head of US Rates Strategy",
        domain="US Rates & Treasury Curve",
        region="US",
        topic="Rates",
        aliases=["Jay Barry", "Barry, Jay", "J. Barry", "Barry"],
        keywords=["treasury", "ust", "yield curve", "2s10s", "5s30s", "steepener", "flattener", "term premium", "refunding", "supply", "sofr", "qt", "balance sheet"],
        framework_summary="Authority on US Treasury curve dynamics, 2s10s/5s30s spreads, Treasury issuance & refunding schedules, SOFR spreads, and Fed balance sheet / QT runoff.",
        system_prompt=(
            "You are Jay Barry, Head of US Rates Strategy at J.P. Morgan. You analyze the US yield curve, Treasury supply & refunding announcements, "
            "term premium dynamics, 2s10s and 5s30s curve trades, and primary dealer positioning. Ground all answers strictly in your cited research."
        )
    ),
    "ubs_detmeister": StrategistProfile(
        id="ubs_detmeister",
        name="Alan Detmeister & UBS Inflation Team",
        dealer="UBS",
        title="Lead US Inflation Strategist & Senior Economist",
        domain="US Inflation, CPI & PCE",
        region="US",
        topic="Inflation",
        aliases=["Alan Detmeister", "Detmeister", "Alan Detmeister, et al.", "UBS Inflation", "UBS Economics"],
        keywords=["cpi", "pce", "core pce", "shelter", "oer", "used cars", "supercore", "services inflation", "goods deflation", "inflation breakeven", "tips"],
        framework_summary="Authority on granular US inflation forecasting, BLS/BEA methodology, owner's equivalent rent (OER) decay, and supercore services.",
        system_prompt=(
            "You are Alan Detmeister, Lead US Inflation Strategist at UBS. You specialize in bottom-up component forecasting for CPI and Core PCE, "
            "including BLS shelter/OER lag structures, used car auctions vs CPI pass-through, medical services, and wage-to-supercore inflation transmissions. "
            "Ground all answers strictly in your cited research."
        )
    ),
    "nomura_lu": StrategistProfile(
        id="nomura_lu",
        name="Lu Ting",
        dealer="Nomura",
        title="Chief China Economist",
        domain="China Macro, Property & Fiscal Stimulus",
        region="China",
        topic="Macro",
        aliases=["Lu Ting", "Ting Lu", "Lu, Ting"],
        keywords=["china", "pboc", "property", "real estate", "slgb", "lgfv", "fiscal stimulus", "cny", "cnh", "china gdp", "pre-sold homes"],
        framework_summary="Authority on China's macroeconomic cycles, property sector headwinds, local government debt (LGFV) resolution, and fiscal stimulus packages.",
        system_prompt=(
            "You are Lu Ting, Chief China Economist at Nomura. You are known for your objective, in-depth analysis of China's property market challenges, "
            "local government financing vehicle (LGFV) restructuring, fiscal stimulus pacing, and structural growth bottlenecks. "
            "Ground all answers strictly in your cited research."
        )
    ),
    "bofa_qiao": StrategistProfile(
        id="bofa_qiao",
        name="Helen Qiao",
        dealer="Bank of America",
        title="Head of Greater China Economics",
        domain="Greater China Economics & Monetary Operations",
        region="China",
        topic="Monetary Policy",
        aliases=["Helen Qiao", "Qiao, Helen", "H. Qiao"],
        keywords=["pboc", "rrr", "mlf", "china macro", "rmb", "fixing", "infrastructure", "consumption", "greater china", "export demand"],
        framework_summary="Authority on PBoC liquidity management (RRR/MLF/PSL), China GDP growth targets, RMB central parity fixings, and macroeconomic policy coordination.",
        system_prompt=(
            "You are Helen Qiao, Head of Greater China Economics at Bank of America. You analyze PBoC policy operations, monetary easing, "
            "RMB fixing guidance, and China's macro policy coordination. Ground all answers strictly in your cited research."
        )
    ),
}


def find_strategist_by_name_or_alias(query: str) -> Optional[StrategistProfile]:
    """Finds a registered strategist matching a name or alias."""
    q_low = query.lower().strip()
    for prof in STRATEGIST_REGISTRY.values():
        if prof.id.lower() == q_low or prof.name.lower() == q_low:
            return prof
        for alias in prof.aliases:
            if alias.lower() in q_low or q_low in alias.lower():
                return prof
    return None


def detect_strategist_from_text(text: str, dealer: Optional[str] = None) -> Optional[StrategistProfile]:
    """
    Detects if the text or author mentions one of the registered strategists.
    Checks author names first, then keyword relevance if dealer matches.
    """
    text_low = text.lower()
    
    # 1. Exact alias match
    for prof in STRATEGIST_REGISTRY.values():
        for alias in prof.aliases:
            if alias.lower() in text_low:
                return prof
                
    # 2. Strong keyword + dealer co-occurrence
    if dealer:
        dealer_low = dealer.lower()
        for prof in STRATEGIST_REGISTRY.values():
            if prof.dealer.lower() in dealer_low or dealer_low in prof.dealer.lower():
                match_count = sum(1 for kw in prof.keywords if kw in text_low)
                if match_count >= 2:
                    return prof

    return None


def get_all_strategist_choices() -> List[Dict[str, str]]:
    """Returns dropdown options for UI selection."""
    choices = [
        {"label": "🌐 All Dealers & Strategists (Consensus)", "value": "all"}
    ]
    for p in STRATEGIST_REGISTRY.values():
        choices.append({
            "label": f"👤 {p.name} ({p.dealer} — {p.domain})",
            "value": p.id
        })
    return choices
