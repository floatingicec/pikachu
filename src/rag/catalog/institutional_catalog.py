"""
Institutional Data Catalog Registry & Multi-Source Routing.
Codifies 25 institutional sources derived from Capula / MSF Data Catalog architecture.
"""

from typing import Dict, List, Optional
import re

from src.rag.schemas.data_catalog import (
    CatalogSourceCategory,
    AccessProtocol,
    UpdateCadence,
    DataCatalogEntry,
)


INSTITUTIONAL_DATA_CATALOG: Dict[str, DataCatalogEntry] = {
    # -------------------------------------------------------------------------
    # 1. Macro & Central Banks (Official Sovereign & Multilateral)
    # -------------------------------------------------------------------------
    "fred": DataCatalogEntry(
        id="fred",
        name="Federal Reserve Economic Data (FRED)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env="FRED_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Official Sovereign (St. Louis Fed)",
        description=(
            "Premier macroeconomic database of the St. Louis Fed. Over 800,000 time series "
            "covering US Treasury constant maturity yields, breakeven inflation, Fed Funds rate, "
            "credit spreads, monetary aggregates, and foreign exchange rates."
        ),
        key_series_or_endpoints=[
            "DGS2, DGS5, DGS10, DGS30 (US Treasury yields)",
            "T5YIE, T10YIE (Breakeven inflation expectations)",
            "FEDFUNDS, DFEDTARU (Federal funds target rate)",
            "BAMLC0A0CM, BAMLH0A0HYM2 (ICE BofA IG/HY OAS spreads)",
            "VIXCLS (CBOE Volatility Index)",
            "RRPONTSYD (Overnight Reverse Repo take-up)",
            "WALCL (Fed Total Assets balance sheet)",
        ],
        supported_query_types=["macro", "rates", "yield_curve", "credit_spreads", "inflation_breakeven"],
        sample_queries=[
            "What is the current 10-year US Treasury yield and 2s10s spread?",
            "US 5-year and 10-year breakeven inflation rates trend",
            "Fed balance sheet runoff and reverse repo facility drainage",
        ],
        documentation_url="https://fred.stlouisfed.org/docs/api/fred/",
    ),
    "bls": DataCatalogEntry(
        id="bls",
        name="Bureau of Labor Statistics (BLS)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.MONTHLY,
        auth_env="BLS_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Official Sovereign (US Dept of Labor)",
        description=(
            "Primary US federal agency for labor economics and inflation statistics. "
            "Delivers high-precision time series for Consumer Price Index (CPI-U, Core, Shelter, OER), "
            "Producer Price Index (PPI), Nonfarm Payrolls (CES), JOLTS job openings, and Employment Cost Index (ECI)."
        ),
        key_series_or_endpoints=[
            "CUSR0000SA0 (CPI-U All Items)",
            "CUSR0000SA0L1E (Core CPI Ex-Food & Energy)",
            "CUSR0000SAH1 (Shelter) & CUSR0000SEHA (Rent of Primary Residence)",
            "CES0000000001 (Total Nonfarm Payrolls)",
            "JTS000000000000000JOL (JOLTS Total Job Openings)",
            "CIU1010000000000A (Employment Cost Index)",
        ],
        supported_query_types=["inflation", "labor_market", "cpi_breakdown", "wage_growth", "jolts"],
        sample_queries=[
            "US Core CPI inflation components breakdown and shelter trajectory",
            "Non-farm payroll job growth vs average hourly earnings",
            "JOLTS quits rate and labor market cooling",
        ],
        documentation_url="https://www.bls.gov/developers/",
    ),
    "ecb_sdw": DataCatalogEntry(
        id="ecb_sdw",
        name="European Central Bank Data Portal (SDW)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.SDMX_WEB_SERVICE,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Central Bank (ECB)",
        description=(
            "European Central Bank Statistical Data Warehouse. Official provider of Euro area "
            "monetary policy rates (Deposit Facility, Main Refinancing, Marginal Lending), €STR benchmark, "
            "harmonised HICP inflation, Euro sovereign yield curves (AAA and all-bonds), and MFI balance sheets."
        ),
        key_series_or_endpoints=[
            "FM.D.U2.EUR.4F.KR.DFR.LEV (Deposit Facility Rate)",
            "EST.B.EU000A2X2A25.WT (Euro Short-Term Rate €STR)",
            "YC.B.U2.EUR.4F.G_N_A.SV_C_YM.PY_10Y (Euro AAA 10Y Yield)",
            "ICP.M.U2.N.000000.4.ANR (Euro Area HICP Inflation YoY)",
            "BSI.M.U2.Y.V.M30.X.1.U2.2300.Z01.E (M3 Broad Money Supply)",
        ],
        supported_query_types=["euro_rates", "ecb_policy", "estr", "hicp", "bund_spreads"],
        sample_queries=[
            "ECB deposit facility rate and market pricing for future cuts",
            "Euro area HICP core inflation rate vs services inflation",
            "€STR benchmark rate fixing and daily transaction volume",
        ],
        documentation_url="https://data.ecb.europa.eu/",
    ),
    "boe_iadb": DataCatalogEntry(
        id="boe_iadb",
        name="Bank of England Interactive Database (IADB)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Central Bank (Bank of England)",
        description=(
            "Bank of England official statistical database. Provides Bank Rate decisions, "
            "SONIA (Sterling Overnight Index Average), UK Gilt spot and forward yield curve models, "
            "Sterling effective exchange rate indices, and UK banking credit conditions."
        ),
        key_series_or_endpoints=[
            "IUMABEDR (Official Bank Rate)",
            "IUDSOIA (SONIA Daily Rate)",
            "GLC Spot Curves (Nominal UK Gilt curve 1Y to 40Y)",
            "XUDLBK67 (Sterling Effective Exchange Rate Index)",
        ],
        supported_query_types=["uk_rates", "sonia", "gilt_curve", "boe_mpc", "sterling_fx"],
        sample_queries=[
            "Bank of England Bank Rate expectations and SONIA curve",
            "UK Gilt 10-year yield curve model and term premium",
        ],
        documentation_url="https://www.bankofengland.co.uk/boeapps/database/",
    ),
    "bundesbank": DataCatalogEntry(
        id="bundesbank",
        name="Deutsche Bundesbank Statistics",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.SDMX_WEB_SERVICE,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Central Bank (Deutsche Bundesbank)",
        description=(
            "Central bank of Germany statistical web service. Official German Federal benchmark "
            "securities yield curves (Bund, Bobl, Schatz yields derived by Svensson method), "
            "Target2 balances, and German macroeconomic indicators."
        ),
        key_series_or_endpoints=[
            "BBSIS.D.I.ZAR.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A (German 10Y Yield)",
            "Target2 Net Balances Time Series",
            "German Industrial Production and Factory Orders",
        ],
        supported_query_types=["german_rates", "bund_curve", "target2", "german_macro"],
        sample_queries=[
            "German Bund 10-year yield curve estimation and BTP/Bund spread",
            "Bundesbank Target2 balance claims",
        ],
        documentation_url="https://www.bundesbank.de/en/statistics/time-series-databases",
    ),
    "uk_ons": DataCatalogEntry(
        id="uk_ons",
        name="UK Office for National Statistics (ONS)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.MONTHLY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Sovereign (UK National Statistics)",
        description=(
            "UK national statistical institute. Primary source for UK Consumer Price Inflation (CPI, CPIH, RPI), "
            "Gross Domestic Product (GDP), Labor Market stats (unemployment rate, regular pay excluding bonuses), "
            "and Public Sector Net Borrowing."
        ),
        key_series_or_endpoints=[
            "MM23 (Consumer Price Inflation CPI/CPIH)",
            "LMS (Labour Market Statistics - A01, KAC3 regular pay)",
            "PN2 (Quarterly National Accounts GDP)",
        ],
        supported_query_types=["uk_cpi", "uk_gdp", "uk_wages", "uk_labour"],
        sample_queries=[
            "UK CPI inflation rate headline vs core services",
            "UK wage growth regular pay excluding bonuses",
        ],
        documentation_url="https://developer.ons.gov.uk/",
    ),
    "eurostat": DataCatalogEntry(
        id="eurostat",
        name="Eurostat European Statistics",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.SDMX_WEB_SERVICE,
        cadence=UpdateCadence.MONTHLY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Sovereign (European Commission)",
        description=(
            "Statistical office of the European Union. Comprehensive harmonised macroeconomic aggregates "
            "for 27 EU member states, including HICP inflation, quarterly GDP growth, industrial output, "
            "general government gross debt % of GDP, and employment rates."
        ),
        key_series_or_endpoints=[
            "prc_hicp_midx (Harmonised Indices of Consumer Prices)",
            "namq_10_gdp (Quarterly National Accounts GDP)",
            "gov_10dd_edp (Government Deficit and Debt EDP)",
        ],
        supported_query_types=["eu_macro", "eurostat_hicp", "eu_gdp", "eu_debt_gdp"],
        sample_queries=[
            "Eurozone member state inflation differentials (Germany vs France vs Italy)",
            "EU government debt as a percentage of GDP",
        ],
        documentation_url="https://ec.europa.eu/eurostat/web/main/data/web-services",
    ),
    "bis": DataCatalogEntry(
        id="bis",
        name="Bank for International Settlements (BIS)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.SDMX_WEB_SERVICE,
        cadence=UpdateCadence.MONTHLY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Multilateral ('Central Bank of Central Banks')",
        description=(
            "Bank for International Settlements. Central bank policy rates across 40+ countries, "
            "Real and Nominal Effective Exchange Rates (REER/NEER), Credit-to-GDP Gaps, "
            "Residential Property Prices, and Cross-Border Locational Banking Statistics."
        ),
        key_series_or_endpoints=[
            "WS_CBPOL (Central Bank Policy Rates)",
            "WS_EER (Effective Exchange Rate Indices Narrow/Broad)",
            "WS_CREDIT_GAP (Credit-to-GDP gaps)",
            "WS_SPP (Residential Property Price Indices)",
        ],
        supported_query_types=["central_bank_rates", "reer_neer", "credit_gaps", "global_liquidity"],
        sample_queries=[
            "Global central bank policy rates comparison across G10 and EM",
            "US Dollar and Japanese Yen Real Effective Exchange Rate (REER) valuation",
        ],
        documentation_url="https://stats.bis.org/api-doc/v1/",
    ),
    "oecd": DataCatalogEntry(
        id="oecd",
        name="OECD Data Explorer",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.SDMX_WEB_SERVICE,
        cadence=UpdateCadence.MONTHLY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Multilateral (OECD)",
        description=(
            "Organization for Economic Co-operation and Development. Composite Leading Indicators (CLI) "
            "designed to anticipate turning points in economic activity, Economic Outlook medium-term forecasts, "
            "and Main Economic Indicators (MEI)."
        ),
        key_series_or_endpoints=[
            "MEI_CLI (Composite Leading Indicators amplitude-adjusted)",
            "EO (Economic Outlook projections for GDP, inflation, trade)",
        ],
        supported_query_types=["oecd_cli", "leading_indicators", "economic_outlook"],
        sample_queries=[
            "OECD Composite Leading Indicators for US, Euro Area, and China",
            "OECD projections for global trade growth and inflation",
        ],
        documentation_url="https://data-explorer.oecd.org/",
    ),
    "imf": DataCatalogEntry(
        id="imf",
        name="International Monetary Fund (IMF WEO & IFS)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.QUARTERLY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Multilateral (IMF)",
        description=(
            "IMF World Economic Outlook (WEO) and International Financial Statistics (IFS). "
            "Sovereign fiscal balance, gross government debt to GDP, current account balances, "
            "and medium-term global macroeconomic projections."
        ),
        key_series_or_endpoints=[
            "WEO NGDP_RPCH (Real GDP growth rate)",
            "WEO PCPIPCH (Inflation average consumer prices)",
            "WEO GGXWDG_NGDP (General government gross debt % GDP)",
            "IFS International Financial Statistics (Reserves, Balance of Payments)",
        ],
        supported_query_types=["imf_weo", "sovereign_debt", "current_account", "global_forecasts"],
        sample_queries=[
            "IMF forecast for US vs Euro Area GDP growth and fiscal deficit",
            "Sovereign debt-to-GDP trajectories across advanced economies",
        ],
        documentation_url="https://data.imf.org/",
    ),
    "world_bank": DataCatalogEntry(
        id="world_bank",
        name="World Bank (World Development Indicators - WDI)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.ANNUAL,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Multilateral (World Bank)",
        description=(
            "World Bank WDI database. Long-term structural metrics across 200+ countries: "
            "GDP in constant and current USD, external debt stocks, population demographics, "
            "and trade balance shares."
        ),
        key_series_or_endpoints=[
            "NY.GDP.MKTP.CD (GDP current USD)",
            "DT.DOD.DECT.CD (External debt stocks)",
            "SP.POP.TOTL (Total population)",
        ],
        supported_query_types=["world_bank_wdi", "structural_macro", "emerging_markets_debt"],
        sample_queries=[
            "Emerging market external debt stocks and interest burden",
            "Long-term real GDP per capita growth rates",
        ],
        documentation_url="https://datahelpdesk.worldbank.org/knowledgebase/topics/125589",
    ),
    "japan_estat_boj": DataCatalogEntry(
        id="japan_estat_boj",
        name="Japan e-Stat & Bank of Japan (BoJ)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env="ESTAT_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Official Sovereign (Statistics Japan & BoJ)",
        description=(
            "Official statistics of Japan and Bank of Japan time-series database. "
            "Provides Japan National CPI, Tokyo CPI, Tankan Corporate Survey (Large Manufacturing D.I.), "
            "Japanese Government Bond (JGB) yields, BoJ balance sheet operations, and uncollateralized call rate."
        ),
        key_series_or_endpoints=[
            "Japan National Core CPI (Ex-Fresh Food)",
            "BoJ Tankan Survey Business Conditions Index",
            "JGB 10Y Yield & Yield Curve Control benchmark",
            "BoJ Total Assets and JGB purchase operations",
        ],
        supported_query_types=["japan_macro", "boj_policy", "jgb_yields", "tankan", "tokyo_cpi"],
        sample_queries=[
            "Bank of Japan policy rate hikes and JGB 10-year yield curve",
            "Tokyo CPI inflation print and Tankan large manufacturer sentiment",
        ],
        documentation_url="https://www.stat.go.jp/english/api/index.html",
    ),
    "singapore_mas": DataCatalogEntry(
        id="singapore_mas",
        name="Monetary Authority of Singapore (MAS) & data.gov.sg",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Central Bank (MAS)",
        description=(
            "Monetary Authority of Singapore API and Singapore open data portal. "
            "Provides MAS exchange rates (USD/SGD, S$NEER basket proxies), SORA interest rate benchmark, "
            "Singapore Government Securities (SGS) yields, and domestic economic data."
        ),
        key_series_or_endpoints=[
            "MAS Daily Exchange Rates (USD/SGD, EUR/SGD)",
            "SORA (Singapore Overnight Rate Average) Index & Compounded Rates",
            "SGS Sovereign Benchmark Yields (2Y, 5Y, 10Y, 30Y)",
        ],
        supported_query_types=["mas_policy", "sora", "sgs_yields", "sneer", "sgd_fx"],
        sample_queries=[
            "MAS monetary policy statement slope and S$NEER band positioning",
            "SORA benchmark rate fixing and SGS 10-year bond yield",
        ],
        documentation_url="https://eservices.mas.gov.sg/statistics/masapi.html",
    ),
    "bok_ecos": DataCatalogEntry(
        id="bok_ecos",
        name="Bank of Korea Economic Statistics System (BOK ECOS)",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env="BOK_ECOS_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Official Central Bank (BOK)",
        description=(
            "Bank of Korea ECOS Open API. Official source for Bank of Korea Base Rate, "
            "Korea Treasury Bonds (KTB yields), KORIBOR, CD rates, Korea CPI, "
            "and export/import price indices (memory semiconductor cycles)."
        ),
        key_series_or_endpoints=[
            "722Y001 (BOK Base Policy Rate)",
            "817Y002 (Korea Treasury Bond yields 3Y, 10Y, 30Y)",
            "Korea Semiconductor Export Index & CPI",
        ],
        supported_query_types=["korea_rates", "ktb_curve", "bok_policy", "krw_macro"],
        sample_queries=[
            "Bank of Korea base rate decision and KTB 3-year yield",
            "South Korea semiconductor export volumes and tech export cycle",
        ],
        documentation_url="https://ecos.bok.or.kr/api/",
    ),
    "india_rbi": DataCatalogEntry(
        id="india_rbi",
        name="Reserve Bank of India (RBI DBIE) & data.gov.in",
        category=CatalogSourceCategory.MACRO_CENTRAL_BANKS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Official Central Bank (RBI)",
        description=(
            "Reserve Bank of India Database on Indian Economy (DBIE). Policy repo and reverse repo rates, "
            "Government Securities (G-Sec) sovereign yields, CPI combined inflation, "
            "foreign exchange reserves, and commercial bank credit growth."
        ),
        key_series_or_endpoints=[
            "RBI Policy Repo Rate",
            "India 10Y Benchmark G-Sec Yield",
            "CPI Combined Inflation YoY",
            "Foreign Exchange Reserves (Weekly)",
        ],
        supported_query_types=["india_rates", "rbi_repo", "gsec_curve", "inr_macro"],
        sample_queries=[
            "Reserve Bank of India policy repo rate outlook and G-Sec 10Y yield",
            "India FX reserves level and trade balance",
        ],
        documentation_url="https://dbie.rbi.org.in/",
    ),

    # -------------------------------------------------------------------------
    # 2. Rates & Sovereign Curves
    # -------------------------------------------------------------------------
    "amadis_dao": DataCatalogEntry(
        id="amadis_dao",
        name="Unified DAO / Rates & Sovereign Curves DSL (Amadis)",
        category=CatalogSourceCategory.RATES_CURVES,
        protocol=AccessProtocol.PYTHON_DAO,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Institutional Benchmark (Internal DAO)",
        description=(
            "Comprehensive Python Unified Data Access Object & Sovereign Curves DSL. "
            "Provides multi-currency sovereign curves (USD SOFR, EUR ESTR, GBP SONIA, JPY TONA, SGD SORA), "
            "curve spreads (2s5s, 5s10s, 10s30s, 2-5-10 butterfly), swaptions ATM/skew grids, "
            "market-implied FOMC path, FX spot/forwards, and equity implied volatility."
        ),
        key_series_or_endpoints=[
            "dao.get_curve(ccy='USD', tenor_range=['2Y','5Y','10Y','30Y'])",
            "dao.get_curve_spread(ccy='USD', leg1='2Y', leg2='10Y')",
            "dao.get_butterfly(ccy='USD', wings=('2Y','10Y'), body='5Y')",
            "dao.get_swaption_vol(ccy='USD', expiry='1Y', tenor='10Y')",
            "dao.get_fomc_market_implied_path()",
        ],
        supported_query_types=["sovereign_curves", "curve_steepener", "curve_fly", "swaption_vol", "fomc_path"],
        sample_queries=[
            "USD SOFR 2s10s yield curve steepener historical percentile and carry",
            "EUR ESTR 5s10s curve slope and butterfly fly valuation",
            "Swaption ATM implied volatility grid across 1Y to 10Y tenors",
        ],
        documentation_url="src/data/unified_dao.py",
    ),

    # -------------------------------------------------------------------------
    # 3. Institutional Flows & Microstructure
    # -------------------------------------------------------------------------
    "flows_api": DataCatalogEntry(
        id="flows_api",
        name="Flows API (Ecotech - Institutional Fixed Income Microstructure)",
        category=CatalogSourceCategory.FLOWS_MICROSTRUCTURE,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env="FLOWS_API_KEY",
        is_free=False,
        reliability_tier="Tier-1 Curated Microstructure (Capula/MSF Catalog)",
        description=(
            "Comprehensive institutional fixed income market microstructure suite from Ecotech: "
            "1. Bank balance sheets (Fed H.8, BoE MFI, ECB MFI)\n"
            "2. US Treasury cash & TGA (DTS fiscal flows, receipts, outlays, TGA balance, debt ceiling days-of-cash)\n"
            "3. Fed Z.1 Financial Accounts Treasury demand (F.210 flows & L.210 holdings by sector)\n"
            "4. Treasury STRIPS (MSPD Table 5 principal/coupon decomposition)\n"
            "5. Treasury auction results & tails (J.P. Morgan auction tails, dealer allotments, bid-to-cover)\n"
            "6. Bills spreads (Constant-maturity bill spreads vs OIS)\n"
            "7. Treasury buybacks & DMO issuance (WAM, rollover schedules, T-bill share %)\n"
            "8. Central bank balance sheets (Fed, ECB, BoE, BoC, BoJ, RBA rolling changes)\n"
            "9. CFTC Commitments of Traders (COT/TFF futures positioning TU, FV, TY, UXY, US, WN)\n"
            "10. FX hedge costs & pickup (CIP basis and carry heatmaps)\n"
            "11. US Treasury market liquidity (JPM bid-ask spreads, curve dispersion, ASW spline spreads)\n"
            "12. Money markets (SOFR, EFFR, TGCR, BGCR, Tri-party repo, ON RRP facility)\n"
            "13. Fed OMO & Primary Dealer positions (FR2004 weekly net positioning by maturity bucket)\n"
            "14. TIC foreign holdings (Foreign official/private Treasury holdings & duration profile)."
        ),
        key_series_or_endpoints=[
            "TGA_BALANCE & DTS_RECEIPTS_OUTLAYS (Daily Treasury Statement)",
            "Z1_TREASURY_DEMAND_F210 (Foreign, Household, Mutual Fund flows)",
            "MSPD_STRIPS_TABLE5 (Principal/Coupon gross & net stripped)",
            "JPM_AUCTION_TAILS (2Y, 5Y, 7Y, 10Y, 20Y, 30Y tails & dealer bids)",
            "CFTC_COT_TFF_POSITIONS (Speculative & Asset Manager net contracts)",
            "FR2004_DEALER_INVENTORY (Net Primary Dealer holdings by bucket)",
            "TIC_FOREIGN_HOLDINGS (Major foreign holders Japan, China, UK)",
            "TRACE_TREASURY_LIQUIDITY (Dispersion index, bid-ask, OFTR basis)",
        ],
        supported_query_types=[
            "treasury_supply", "auction_tails", "tga_cash", "cftc_positioning",
            "primary_dealer_inventory", "tic_flows", "strips", "money_markets",
        ],
        sample_queries=[
            "Upcoming US Treasury auction schedule, tail risk, and primary dealer take-down %",
            "Treasury General Account (TGA) cash drain projection and reserve impact",
            "CFTC speculative net positioning in 10-Year Note (TY) and Ultra-Bond futures",
            "Primary Dealer FR2004 net inventory of US Treasuries across curve buckets",
            "Foreign TIC demand for long-duration US Treasuries by Japanese and European accounts",
        ],
        documentation_url="https://api.ecotech.internal/flows/v2",
    ),

    # -------------------------------------------------------------------------
    # 4. Corporate Disclosures & Filings
    # -------------------------------------------------------------------------
    "sec_edgar": DataCatalogEntry(
        id="sec_edgar",
        name="SEC EDGAR & Company XBRL Financials",
        category=CatalogSourceCategory.CORPORATE_FILINGS,
        protocol=AccessProtocol.XBRL_API,
        cadence=UpdateCadence.REALTIME,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Public Regulatory (US SEC)",
        description=(
            "U.S. Securities and Exchange Commission EDGAR system. Access to all public company "
            "statutory filings: 10-K (Annual Reports), 10-Q (Quarterly Reports), 8-K (Material Events), "
            "Form 4 (Insider Transactions), 13F (Institutional Holdings), and normalized XBRL Company Facts financial data."
        ),
        key_series_or_endpoints=[
            "https://data.sec.gov/api/xbrl/companyfacts/CIK{cik}.json",
            "https://data.sec.gov/submissions/CIK{cik}.json",
            "Full-Text Search (Form 10-K Item 7 MD&A, Risk Factors)",
        ],
        supported_query_types=["sec_filings", "10k_annual", "10q_quarterly", "xbrl_financials", "insider_form4"],
        sample_queries=[
            "Where can I find Apple's latest 10-K annual report and XBRL balance sheet?",
            "NVIDIA gross margin and inventory disclosures from Form 10-Q",
            "Microsoft 8-K filings on material corporate developments",
        ],
        documentation_url="https://www.sec.gov/edgar/sec-api-documentation",
    ),
    "uk_companies_house": DataCatalogEntry(
        id="uk_companies_house",
        name="UK Companies House API",
        category=CatalogSourceCategory.CORPORATE_FILINGS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env="COMPANIES_HOUSE_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Public Regulatory (UK Govt)",
        description=(
            "United Kingdom official company registrar. Provides corporate registry profiles, "
            "annual accounts filings, balance sheets, director registers, and Persons with Significant Control (PSC)."
        ),
        key_series_or_endpoints=[
            "GET /company/{company_number}",
            "GET /company/{company_number}/filing-history",
            "GET /company/{company_number}/officers",
        ],
        supported_query_types=["uk_company_accounts", "director_filings", "corporate_registry"],
        sample_queries=[
            "UK Companies House filing history and annual accounts for Barclays PLC",
            "Corporate directors and registered office verification",
        ],
        documentation_url="https://developer.company-information.service.gov.uk/",
    ),
    "japan_edinet": DataCatalogEntry(
        id="japan_edinet",
        name="Japan FSA EDINET (Electronic Disclosure)",
        category=CatalogSourceCategory.CORPORATE_FILINGS,
        protocol=AccessProtocol.XBRL_API,
        cadence=UpdateCadence.DAILY,
        auth_env="EDINET_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Public Regulatory (Japan Financial Services Agency)",
        description=(
            "Japanese Financial Services Agency corporate disclosure network. Access to Yukashoken Hokokusho "
            "(Annual Securities Reports), quarterly financial statements, and XBRL filings for all TSE-listed companies."
        ),
        key_series_or_endpoints=[
            "GET /api/v2/documents.json",
            "GET /api/v2/documents/{docId}?type=1 (XBRL download)",
        ],
        supported_query_types=["japan_edinet", "yukashoken_hokokusho", "japan_corporate_filings"],
        sample_queries=[
            "Toyota Motor Corporation Yukashoken Hokokusho annual securities report",
            "TSE listed companies quarterly financial disclosure XBRL",
        ],
        documentation_url="https://disclosure2.edinet-fsa.go.jp/weee0010.aspx",
    ),
    "korea_dart": DataCatalogEntry(
        id="korea_dart",
        name="South Korea FSS OpenDART Corporate Filings",
        category=CatalogSourceCategory.CORPORATE_FILINGS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env="OPENDART_API_KEY",
        is_free=True,
        reliability_tier="Tier-1 Public Regulatory (Korea Financial Supervisory Service)",
        description=(
            "South Korea Financial Supervisory Service (FSS) Data Analysis, Retrieval and Transfer System. "
            "Provides financial statements, business reports, and dividend disclosures for KRX-listed companies."
        ),
        key_series_or_endpoints=[
            "GET /api/fnlttSinglAcnt.json (Single company financial statements)",
            "GET /api/list.json (Filing search list)",
        ],
        supported_query_types=["korea_dart", "krx_financials", "samsung_electronics_filings"],
        sample_queries=[
            "Samsung Electronics quarterly business report and financial statement",
            "SK Hynix operating profit and semiconductor capex disclosures",
        ],
        documentation_url="https://opendart.fss.or.kr/",
    ),

    # -------------------------------------------------------------------------
    # 5. Sell-Side Dealer Research & Strategy
    # -------------------------------------------------------------------------
    "agent_hub_research": DataCatalogEntry(
        id="agent_hub_research",
        name="Agent Hub / MSF Research Library (Sell-Side Dealer PDFs)",
        category=CatalogSourceCategory.DEALER_RESEARCH,
        protocol=AccessProtocol.LOCAL_STORE,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Primary Dealer Strategy Desks (Tier-1 Investment Banks)",
        description=(
            "Institutional multi-dealer strategy research vault (Barclays, Morgan Stanley, Deutsche Bank, "
            "Credit Agricole, Commerzbank, Citi, Goldman Sachs, J.P. Morgan, BNP Paribas). "
            "Precomputed zero-latency sidecars, FinBERT Hawk/Dove policy scores, extracted charts, "
            "and trade ideas normalized into Unified DAO pricing conventions."
        ),
        key_series_or_endpoints=[
            "data/processed/*.json (Sidecar metadata)",
            "ChromaDB / DuckDB vector embeddings",
            "Normalized trade blotter entries",
            "Extracted chart exhibit gallery",
        ],
        supported_query_types=["dealer_research", "trade_ideas", "macro_themes", "hawk_dove_stance"],
        sample_queries=[
            "What is Goldman Sachs view on US core CPI inflation and shelter moderation?",
            "What are dealer trade recommendations for yield curve steepeners?",
            "What are Morgan Stanley signals on FX volatility and EUR/USD positioning?",
        ],
        documentation_url="src/rag/pipeline.py",
    ),

    # -------------------------------------------------------------------------
    # 6. News, Events & Fallback Market Data
    # -------------------------------------------------------------------------
    "news_wires": DataCatalogEntry(
        id="news_wires",
        name="News Wires & FinBERT Macro Sentiment Stream",
        category=CatalogSourceCategory.NEWS_EVENTS,
        protocol=AccessProtocol.RSS_STREAM,
        cadence=UpdateCadence.INTRADAY,
        auth_env=None,
        is_free=True,
        reliability_tier="Institutional News Wires & FinBERT NLP",
        description=(
            "Real-time news stream from Reuters, Bloomberg, Financial Times, BBC, and Google News. "
            "Coupled with fine-tuned FinBERT models for instant sentiment classification, "
            "macro narrative clustering, and central bank statement tone scoring."
        ),
        key_series_or_endpoints=[
            "Reuters Business & Financial News RSS",
            "BBC Economics & Market Wires",
            "FinBERT sentiment score (-1.0 to +1.0) and confidence",
        ],
        supported_query_types=["news_headlines", "market_breaking_news", "finbert_sentiment"],
        sample_queries=[
            "Breaking market headlines on Fed chair speech and Treasury yields",
            "FinBERT macro sentiment score on Middle East energy supply disruption",
        ],
        documentation_url="https://huggingface.co/ProsusAI/finbert",
    ),
    "macro_calendar": DataCatalogEntry(
        id="macro_calendar",
        name="Institutional Macro Calendar & Event Engine",
        category=CatalogSourceCategory.NEWS_EVENTS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.DAILY,
        auth_env=None,
        is_free=True,
        reliability_tier="Tier-1 Macro Event Infrastructure",
        description=(
            "Centralized institutional event calendar tracking upcoming central bank rate decisions "
            "(FOMC, ECB, BoE, BoJ, RBA, SNB, BOC), macroeconomic data releases (CPI, Non-Farm Payrolls, GDP, PMIs), "
            "sovereign debt auction schedules (US Treasury, DMO Gilts, Bunds), and geopolitical milestones."
        ),
        key_series_or_endpoints=[
            "Upcoming Central Bank Decision Dates & Consensus",
            "Global Tier-1 Economic Indicator Release Timetable",
            "Sovereign Debt Issuance & Auction Calendar",
        ],
        supported_query_types=["economic_calendar", "fomc_dates", "auction_dates", "cpi_release_dates"],
        sample_queries=[
            "Next FOMC meeting date and market-implied rate probability",
            "Upcoming US CPI release schedule and auction dates for 10Y and 30Y Treasuries",
        ],
        documentation_url="src/data/macro_calendar.py",
    ),
    "yahoo_finance": DataCatalogEntry(
        id="yahoo_finance",
        name="Yahoo Finance / Fallback Market Data",
        category=CatalogSourceCategory.NEWS_EVENTS,
        protocol=AccessProtocol.REST_API,
        cadence=UpdateCadence.REALTIME,
        auth_env=None,
        is_free=True,
        reliability_tier="Public Market Data Fallback",
        description=(
            "Universal public market data fallback service. Delivers real-time and historical "
            "candles for global equities, ETFs, FX spot rates, commodity futures (Crude Oil, Gold), "
            "and index quotes."
        ),
        key_series_or_endpoints=[
            "Equity & ETF quotes (SPY, QQQ, TLT, HYG)",
            "Commodities (CL=F Crude, GC=F Gold, HG=F Copper)",
            "FX Crosses (EURUSD=X, USDJPY=X, GBPUSD=X)",
        ],
        supported_query_types=["ticker_lookup", "historical_candles", "etf_pricing"],
        sample_queries=[
            "Historical OHLCV for SPY, TLT, and crude oil futures",
            "USD/JPY and EUR/USD daily price trends",
        ],
        documentation_url="https://pypi.org/project/yfinance/",
    ),
}


def get_catalog_entries(
    category: Optional[CatalogSourceCategory] = None,
    query: Optional[str] = None,
) -> List[DataCatalogEntry]:
    """Retrieve catalog entries filtered by category and search keyword."""
    entries = list(INSTITUTIONAL_DATA_CATALOG.values())

    if category:
        entries = [e for e in entries if e.category == category]

    if query and query.strip():
        q_lower = query.strip().lower()
        filtered = []
        for e in entries:
            # Check ID, name, description, key series, sample queries
            combined_text = (
                f"{e.id} {e.name} {e.description} "
                f"{' '.join(e.key_series_or_endpoints)} "
                f"{' '.join(e.sample_queries)} "
                f"{' '.join(e.supported_query_types)}"
            ).lower()
            if q_lower in combined_text:
                filtered.append(e)
        return filtered

    return entries


def get_categories_summary() -> Dict[CatalogSourceCategory, int]:
    """Return count of registered sources per category."""
    counts: Dict[CatalogSourceCategory, int] = {cat: 0 for cat in CatalogSourceCategory}
    for e in INSTITUTIONAL_DATA_CATALOG.values():
        counts[e.category] = counts.get(e.category, 0) + 1
    return counts


def match_sources_for_query(query: str, max_sources: int = 5) -> List[DataCatalogEntry]:
    """
    Intelligent routing of a user query to relevant institutional data sources.
    Uses regex rules, domain entity tokens, and keyword matching.
    """
    q_low = query.lower()
    scored_sources: List[tuple[int, DataCatalogEntry]] = []

    for entry in INSTITUTIONAL_DATA_CATALOG.values():
        score = 0

        # Exact ID match
        if entry.id in q_low:
            score += 10

        # Category & Name match
        name_words = re.findall(r'\b\w+\b', entry.name.lower())
        for nw in name_words:
            if len(nw) > 3 and nw in q_low:
                score += 3

        # Domain Keyword Specific Rules
        # 1. Treasury Auctions / TGA / Debt ceiling / Supply / Positioning
        if entry.id == "flows_api":
            if any(term in q_low for term in [
                "auction", "tail", "tga", "strips", "cftc", "cot", "fr2004", "tic",
                "liquidity", "dispersion", "primary dealer", "treasury supply", "issuance",
                "h.8", "balance sheet", "z.1", "holder", "demand", "bill spread", "buyback"
            ]):
                score += 15

        # 2. Sovereign Curves / DSL / Swaptions / Spreads
        elif entry.id == "amadis_dao":
            if any(term in q_low for term in [
                "sovereign curve", "sofr", "estr", "sonia", "sora", "tona",
                "curve spread", "steepener", "flattener", "butterfly", "fly",
                "swaption", "implied vol", "fomc path", "2s10s", "5s30s", "2s5s"
            ]):
                score += 12

        # 3. Macro & Central Banks (FRED, BLS, ECB, BoE, etc.)
        elif entry.id == "fred":
            if any(term in q_low for term in ["fred", "treasury yield", "breakeven", "credit spread", "vix", "fed funds", "reverse repo"]):
                score += 10
        elif entry.id == "bls":
            if any(term in q_low for term in ["cpi", "inflation", "shelter", "oer", "payroll", "nonfarm", "jolts", "wage", "eci", "labor"]):
                score += 12
        elif entry.id == "ecb_sdw":
            if any(term in q_low for term in ["ecb", "deposit rate", "lagarde", "euro area", "eurozone", "estr", "hicp"]):
                score += 12
        elif entry.id == "boe_iadb":
            if any(term in q_low for term in ["boe", "bank of england", "sonia", "bank rate", "gilt", "mpc"]):
                score += 12
        elif entry.id == "bundesbank":
            if any(term in q_low for term in ["bund", "bobl", "schatz", "bundesbank", "target2", "german"]):
                score += 10
        elif entry.id == "eurostat":
            if any(term in q_low for term in ["eurostat", "hicp", "eu debt", "eu gdp", "european statistics"]):
                score += 10
        elif entry.id == "japan_estat_boj":
            if any(term in q_low for term in ["boj", "bank of japan", "jgb", "tankan", "tokyo cpi", "japan"]):
                score += 12
        elif entry.id == "singapore_mas":
            if any(term in q_low for term in ["mas", "s$neer", "sneer", "sora", "sgs", "singapore"]):
                score += 12
        elif entry.id == "sec_edgar":
            if any(term in q_low for term in ["10-k", "10k", "10-q", "10q", "8-k", "8k", "edgar", "sec", "xbrl", "filing", "annual report"]):
                score += 15
        elif entry.id == "agent_hub_research":
            if any(term in q_low for term in ["dealer", "goldman", "morgan stanley", "barclays", "deutsche bank", "research", "sidecar"]):
                score += 10
        elif entry.id == "macro_calendar":
            if any(term in q_low for term in ["calendar", "meeting date", "release schedule", "upcoming", "timetable", "fomc date"]):
                score += 10

        # Query Type & Sample Queries overlap
        for qt in entry.supported_query_types:
            if qt.replace("_", " ") in q_low:
                score += 5

        if score > 0:
            scored_sources.append((score, entry))

    # Sort descending by relevance score
    scored_sources.sort(key=lambda x: x[0], reverse=True)
    return [entry for score, entry in scored_sources[:max_sources]]
