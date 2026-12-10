"""
base dictionary
"""
import os
from pathlib import Path
from datetime import datetime, timedelta
import pandas as pd
# exchange_calendars, talib, and s_data_prep are now lazy-loaded via __getattr__ at the bottom of this file.

try:
    from dotenv import load_dotenv
    # Load .env from root or config directory
    for env_path in [".env", "config/.env", "../.env", "../../.env"]:
        # Resolve absolute paths relative to this file
        abs_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", env_path))
        if os.path.exists(abs_path):
            load_dotenv(abs_path)
            break
    else:
        load_dotenv()
except ImportError:
    pass

PROJECT_ROOT = Path(__file__).resolve().parents[2]
default_csv_path = PROJECT_ROOT / "data" / "market"

sql_sg = "nas-cy"
sql_hk = "192.168.8.113"
sql_server = os.getenv("DB_SERVER", sql_sg)
db_user = os.getenv("DB_USER", "")
db_password = os.getenv("DB_PASSWORD", "")
db_port = os.getenv("DB_PORT", "3307")

sql_string1 = f"mysql+mysqldb://{db_user}:{db_password}@{sql_server}:{db_port}/"
sql_string2 = f"mysql+mysqlconnector://{db_user}:{db_password}@{sql_server}:{db_port}/"
sql_string = f"mysql+pymysql://{db_user}:{db_password}@{sql_server}:{db_port}/"
sql_maria = f'mariadb+mariadbconnector://{db_user}:{db_password}@{sql_server}:{db_port}/'
sql_fast = f'mssql+pymssql://{db_user}:{db_password}@{sql_server}:{db_port}/'
sql_fast1 = f'mssql+pyodbc://{db_user}:{db_password}@{sql_server}:{db_port}/'
VNPY_DB_URL = os.getenv("VNPY_DB_URL", f"{sql_string}vnpy")
sql_flag = True
SQL_REM_STR = "DELETE E FROM `{tbname}` as E INNER JOIN (SELECT *, RANK() OVER(PARTITION BY `datetime`,`open_price`, `high_price` ORDER BY `datetime`) as rank FROM `{tbname}`) AS T ON E.`datetime`=T.`datetime` WHERE rank >1"

MINIMAX_API_KEY = os.getenv("MINIMAX_API_KEY", "")
MINIMAX_BASE_URL = os.getenv("MINIMAX_BASE_URL", "https://api.minimax.io/v1")
MINIMAX_MODEL = os.getenv("MINIMAX_MODEL", "MiniMax-M2.7")

MINIMAX_AVAILABLE_MODELS = [
    "MiniMax-M2.7",
    "MiniMax-M2.7-highspeed",
    "MiniMax-M2.5",
    "MiniMax-M2.5-highspeed",
    "M2-her",
]

bbg_fx_dict = {'CNH': 'CNH Curncy', 'KRW': 'KRW Curncy', 'NTN+1M': 'NTN+1M Curncy', 'SGD': 'SGD Curncy', 'THB': 'THB Curncy', 'PPN+1M': 'PPN+1M CUrncy', 'JPY': 'JPY Curncy', 'AUDJPY': 'AUDJPY Curncy', 'EURJPY': 'EURJPY Curncy', 'EUR': 'EUR Curncy', 'GBP': 'GBP Curncy', 'AUD': 'AUD Curncy', 'NZD': 'NZD Curncy', 'LACI': 'LACI Index', 'ILS': 'ILS Curncy', 'BBDXY': 'BBDXY Index', 'ASIADOLR': 'ASIADOLR Index', 'EURGBP': 'EURGBP Curncy', 'USSW10': 'USSW10 Curncy', 'KWN+1M': 'KWN+1M Curncy', 'XAU': 'XAU Curncy', 'XAG': 'XAG Curncy', 'NTN': 'NTN+1M Curncy', 'KWN': 'KWN+1M Curncy', 'DXY': 'DXY Curncy'}
bbg_eq_dict = {'XLE': 'XLE US Equity', 'TWSE': 'TWSE Index', 'HI1': 'HI1 Index', 'HC1': 'HC1 Index', 'XU1': 'XU1 Index', 'KOSPI': 'KOSPI Index', 'NQA': 'NQA Index', 'ES1': 'ES1 Index', 'NQ1':'NQ1 Index', 'SB': '.SCSBA Index','NB':'SCNBA Index'}
bbg_fi_dict = {'CCSWNI5': 'CCSWNI5 Curncy', 'GCNY5YR': 'GCNY5YR Index', 'USSW10': 'USSW10 Curncy', 'USGGBE10': 'USGGBE10 Index', 'SDSOA2': 'SDSOA2 Curncy', 'US10': 'USSW10 Curncy', 'USGG2YR': 'USGG2YR Curncy', 'USGG5YR': 'USGG5YR Curncy', 'USGG10YR': 'USGG10YR Curncy', 'USGGBE2': 'USGGBE2 Index', 'USGGBE5': 'USGGBE5 Index', 'SDSOA5': 'SDSOA5 Curncy',"FFZ3Z4":"FFZ3FFZ4 Comdty","FFZ4U5":"FFZ4FFU5 Comdty","ESTRZ3Z4":"KTRZ3Z4 Comdty","ESTRZ4U5":"KTRZ4U5 Comdty","TY1":"TY1 Comdty"}
bbg_ir_fut_dict = {
    'SFR': 'SFR1 Comdty',
    'FF': 'FF1 Comdty',
    'ED': 'ED1 Comdty',
    'TY': 'TY1 Comdty',
    'FV': 'FV1 Comdty',
    'TU': 'TU1 Comdty',
    'SFRZ6': 'SFRZ6 Comdty'
}
# Option formatting for IR Futures: [FutureTicker][C/P] [Strike] Comdty
bbg_ir_opt_config = {
    'SFR': {'strike_fmt': '.4f', 'suffix': 'Comdty'},
    'FF':  {'strike_fmt': '.4f', 'suffix': 'Comdty'},
    'ED':  {'strike_fmt': '.3f', 'suffix': 'Comdty'},
    'TY':  {'strike_fmt': '',    'suffix': 'Comdty'},
    'FV':  {'strike_fmt': '',    'suffix': 'Comdty'},
    'TU':  {'strike_fmt': '',    'suffix': 'Comdty'}
}

bbg_cm_dict = {'XAU': 'XAU Curncy', 'GC1': 'GC1 Comdty', 'XAG': 'XAG Curncy', 'HGA': 'HGA Comdty', 'LA1': 'LA1 Comdty', 'CO2': 'CO2 Comdty', 'XBTUSD': 'XBTUSD Curncy', 'XETUSD': 'XETUSD Curncy'}
# pd.set_option('display.max_rows', None)
bbg_code_dict= {**bbg_fx_dict,**bbg_eq_dict,**bbg_fi_dict,**bbg_cm_dict,**bbg_ir_fut_dict}
bbg_flds = {"Govt":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST'],
            "Corp":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','LAST_YLD'],
            "Mtge":["PX_LAST"],
            "M-Mkt":["PX_LAST"],
            "Pfd":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','YLD_YTM_MID'],
            "Equity":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME'],
            "Index":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME','OPEN_INT'],
            "Comdty":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME','OPEN_INT'],
            "Curncy":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST']}

bbg_column_dict = {"PX_OPEN":"open_price","PX_LAST": "close_price", "PX_OPEN": "open_price",
                  "PX_HIGH": "high_price", "PX_LOW": "low_price", "PX_VOLUME": "volume",
                  "OPEN_INT":"open_interest","index": "datetime","date":"datetime",
                  "time":"datetime","open":"open_price","high":"high_price","low":"low_price","close":"close_price","LAST_YLD":"close_yield","numEvents":"volumee"}

bbg_rev_col_dict={'open_price': 'PX_OPEN', 'close_price': 'PX_LAST', 'high_price': 'PX_HIGH', 'low_price': 'PX_LOW', 'volume': 'PX_VOLUME', 'open_interest': 'OPEN_INT','close_yield': 'LAST_YLD'}


bbg_dict= {"class":["Govt","Corp","Mtge","M-Mkt","Muni","Pfd","Equity","Index","Comdty","Curncy","curncy"],
           "flds" : bbg_flds,
           "column_dict" : bbg_column_dict,
           "elms" : [('periodicitySelection','DAILY')],
           "df_sd" : datetime.now()-timedelta(days=365),
           "df_ed" : datetime.now()}



bfix={0: 'F110 Curncy', 1: 'F120 Curncy', 2: 'F130 Curncy', 3: 'F140 Curncy', 4: 'F150 Curncy', 5: 'F160 Curncy', 6: 'F170 Curncy', 7: 'F180 Curncy',7.5: 'F183 Curncy', 8: 'F190 Curncy', 9: 'F200 Curncy', 10: 'F210 Curncy', 11: 'F220 Curncy', 12: 'F230 Curncy',13: 'F000 Curncy',
 14: 'F010 Curncy', 15: 'F020 Curncy', 16: 'F030 Curncy', 16.5: 'F033 Curncy',17: 'F040 Curncy', 18: 'F050 Curncy', 19: 'F060 Curncy', 20: 'F070 Curncy', 21: 'F080 Curncy', 22: 'F090 Curncy', 23: 'F100 Curncy'}

wind_column_dict = {"CLOSE": "close_price", "OPEN": "open_price",
                                                      "HIGH": "high_price", "LOW": "low_price", "VOLUME": "volume",
                                                      "index": "datetime"}
wind_dict= {"class":["HK","CN","FX","HI","SZ","SH","CME"],
            "column_dict":wind_column_dict}

############

agg_dict= {'open_price':'first','high_price':'max','low_price':'min','close_price':'last','volume':'sum'}
ta_dict= {'open_price':'open','high_price':'high','low_price':'low','close_price':'close','volume':'volume'}
bt_dict= {'open_price':'Open','high_price':'High','low_price':'Low','close_price':'Close','volume':'Volume'}
feat_dict= {'SMA':['close_price'],'TRANGE':['high_price','low_price','close_price'],'STDDEV':['close_price']}


# ta_input_dict is lazy-loaded at the bottom of this file.

mode_dict= {"A":"as is","C":"cumulative","M":"mean","MAX":"max","MIN":"min","Re":"Range","CRe":"Cumulative Range","Rn":"Return","CRn":"cumulative Return","SD":"stddev","SR":"Sharpe"}



#ta_output_dict= {n:list(ta.abstract.Function(n).output_names for n in ta.get_functions()}
#ta_param_dict= {n:list(ta.abstract.Function(n).parameters.values())[0] for n in ta.get_functions()}

"下载数据需要的指标"
#全球重要指数的代码
global_index=["DJI.GI", "000001.SH", "399001.SZ", "TWII.TW", "IBOVESPA.GI","FTSE.GI","FCHI.GI","GDAXI.GI","N225.GI","KS11.GI","SENSEX.GI","AS51.GI","IXIC.GI","SPX.GI","HSI.HI","RTS.GI"]
#指数期货的代码
future_index=["HHIF00.HK", "HTIF00.HK", "HHNF00.HK", "HHTF00.HK", "HSIF00.HK","CN00.SG","CH00.SG"]

"特殊时间点"
#1.A股所有交易日
#dates = pd.DataFrame(cme_calendar.sessions_in_range(datetime(2010, 1, 1).date(), datetime.today().date()).date)
#dates.columns = ['datetime']
#2.两会时间点
Two_meeting_date = pd.DataFrame([datetime(2010, 3, 13), datetime(2011, 3, 13), datetime(
    2012, 3, 13), datetime(2013, 3, 12), datetime(2014, 3, 12), datetime(2015,3, 13), datetime(
        2016, 3, 13), datetime(2017, 3, 13), datetime(2018, 3, 15), datetime(2019, 3, 15), datetime(
            2020, 5, 22),datetime(2021,3,11)])
Two_meeting_date.columns = ['datetime']
#3.春节时间点
Spring_Festival = pd.DataFrame([datetime(2010, 2, 12), datetime(2011, 2, 1), datetime(
    2012, 1, 20), datetime(2013, 2, 8), datetime(2014, 1, 30), datetime(2015, 2, 17), datetime(
        2016, 2, 5), datetime(2017, 1, 26), datetime(2018, 2, 14), datetime(2019, 2, 1), datetime(
            2020, 1, 23), datetime(2021, 2, 10),datetime(2022,2,1)])
Spring_Festival.columns = ['datetime']

#4.每月月末最后一个交易日集合
#last_month_trading_day_df = sdp.last_trading_day(cme_calendar)
#last_month_trading_day_df.columns = ['datetime']


def get_fx_corr_ticker(ccy1, ccy2, tenor='3M', corr_type='IMPL', vs_ccy='USD'):
    """
    Generate Bloomberg FX Correlation Ticker.
    Example: get_fx_corr_ticker('CNH', 'EUR', '3M', 'IMPL') 
             -> 'CNHUSD EURUSD 3M IMPL CORR BCRR Curncy'
    """
    p1 = f"{ccy1}{vs_ccy}"
    p2 = f"{ccy2}{vs_ccy}"
    type_str = "IMPL" if corr_type.upper() == "IMPL" else "HIST"
    return f"{p1} {p2} {tenor.upper()} {type_str} CORR BCRR Curncy"

def get_fwd_rate_ticker(curve_id, start_tenor, end_tenor):
    """
    Generate Bloomberg Forward Rate Ticker.
    Example: get_fwd_rate_ticker('S490', '1Y', '2Y') 
             -> 'S0490FS 1Y2Y BLC Curncy'
    """
    # Normalize Curve ID: S490 -> S0490FS
    cid = curve_id.upper()
    if cid.startswith('S') and not cid.endswith('FS'):
        try:
            num_part = ''.join(filter(str.isdigit, cid))
            if num_part:
                cid = f"S{int(num_part):04d}FS"
        except Exception:
            pass
    return f"{cid} {start_tenor.upper()}{end_tenor.upper()} BLC Curncy"

def get_fx_vol_ticker(pair, tenor, quote_type='ATM', delta='25'):
    """
    Generate Bloomberg FX Volatility Ticker using standard codes.
    Example: get_fx_vol_ticker('USDJPY', '1M', 'RR', '25') 
             -> 'USDJPY25R1M Curncy'
    """
    p = pair.upper()
    t = tenor.upper()
    qt = quote_type.upper()
    
    if qt == 'ATM':
        return f"{p}V{t} Curncy"
    
    # Map quote type to Bloomberg suffix
    suffix_map = {
        'RR': 'R',  # Risk Reversal: [PAIR][DELTA]R[TENOR]
        'BF': 'B',  # Butterfly: [PAIR][DELTA]B[TENOR]
        'C': 'C',   # Call: usually [PAIR][DELTA]C[TENOR] or similar, standardizing on typical
        'P': 'P'
    }
    s = suffix_map.get(qt, qt)
    return f"{p}{delta}{s}{t} Curncy"

timezone = ['US/Eastern','Asia/Singapore','Europe/London']

# Lazy loading cache and __getattr__ implementation for heavy imports
_lazy_attrs = {}

def __getattr__(name):
    if name == 'cme_calendar':
        if 'cme_calendar' not in _lazy_attrs:
            import exchange_calendars as tc
            _lazy_attrs['cme_calendar'] = tc.get_calendar('XSHG')
        return _lazy_attrs['cme_calendar']
    elif name == 'ta_input_dict':
        if 'ta_input_dict' not in _lazy_attrs:
            import talib as ta
            _lazy_attrs['ta_input_dict'] = {n: (ta.abstract.Function(n).input_names) for n in ta.get_functions()}
        return _lazy_attrs['ta_input_dict']
    elif name == 'sdp':
        if 'sdp' not in _lazy_attrs:
            from src.data.s_data_prep import s_data_prep as sdp
            _lazy_attrs['sdp'] = sdp
        return _lazy_attrs['sdp']
    raise AttributeError(f"module '{__name__}' has no attribute '{name}'")
