"""
Created on Mon Aug 28 23:50:36 2023

@author: carso
"""

import pandas as pd
import numpy as np
import re
import gc
import datetime as dt
from src.data.s_data_prep import s_data_prep as sdp
from src.pricing.c_vari import c_vari
from src.data.s_data_analysis import s_data_analysis as sda
from src.data.s_data_load import s_data_load as sdl
from src.data.s_data_plot import s_data_plot as sdplot
import matplotlib.pyplot as plt
import src.core.api_bloomberg as bw
from queue import Queue
from threading import Thread
import builtins
import logging
import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

class c_ws: 
    
    def __init__(self,name1='sheet1'):

        self.tickers=["CNH Curncy",".SCNBA Index",".SCSBA Index","CNRR007 Index","HIA Index","THB Curncy","XAUTHB Curncy"]
        self.dec=[4,0,0,2,0]
        self.fields=[["close"],["EMA",10],["SMA",22],["SMA",100],["SMA",252]]
        
        self.strfields = ["".join(map(str,x)) for x in self.fields]
        self.decdict= dict(zip(self.tickers,self.dec))
        self.name=name1
        self.period = 'D'
        self.fieldalias={"".join(map(str,x)):x for x in self.fields}
        self.sheet=pd.DataFrame(columns=self.strfields) #df for holding the data
        self.ressheet=pd.DataFrame() #df for the display/results
        self.q1=Queue()
        
    def ref1(self,upload=False,days=0):  #days limit the number of days to retrieve
        self.strfields = ["".join(map(str,x)) for x in self.fields]
        if len(self.dec)<len(self.tickers):
            self.dec.extend(self.dec[-1:]*(len(self.tickers)-len(self.dec)))
        else: self.dec= self.dec[0:len(self.tickers)]
        self.decdict= dict(zip(self.tickers,self.dec))
        self.sheet=pd.DataFrame(columns=self.strfields)
        for x in self.tickers:
            if days==0:
                g = c_vari(x)
            else:
                g = c_vari(x,days1=days)
            g.ref(update=True)
            if upload:
                g.upload(mode_1='u')
            gls = []
            for y in self.fields:
                #print(y)
                h = copy.deepcopy(g.feat(*y))
                gls.extend([h])
            self.sheet.loc[x]=gls.copy()

    def ref(self, upload=False, days=0):
        self.strfields = ["".join(map(str,x)) for x in self.fields]
        if len(self.dec)<len(self.tickers):
            self.dec.extend(self.dec[-1:]*(len(self.tickers)-len(self.dec)))
        else: self.dec= self.dec[0:len(self.tickers)]
        self.decdict= dict(zip(self.tickers,self.dec))
        self.sheet=pd.DataFrame(columns=self.strfields)

        # Identify standard vs special field requests
        standard_tickers = self.tickers
        # In this worksheet system, all tickers in one ws usually share the same 'fields' list
        # We assume standard OHLC if 'close' is in fields or if no special field requested
        
        # Determine time range
        time_end = dt.datetime.now()
        if days == 0:
            time_start = time_end - dt.timedelta(days=7300)
        else:
            time_start = time_end - dt.timedelta(days=days)

        all_preloaded_data = {}

        # Use unified hub for cache → SQL pool → concurrent BBG
        try:
            from src.data.s_data_hub import hub
            lookup_days = days if days > 0 else 7300
            all_preloaded_data = hub.get_bulk(self.tickers, days=lookup_days, period=self.period)
            logger.info(f"c_ws: hub.get_bulk returned {len(all_preloaded_data)}/{len(self.tickers)} tickers")
        except ImportError:
            # Fallback to direct sdl calls if hub not available
            logger.info(f"c_ws: Bulk SQL fetch for {len(self.tickers)} tickers...")
            sql_data = sdl.load_sql_bulk(self.tickers, time_start, time_end, self.period, fld='OHLC')
            all_preloaded_data.update(sql_data)
            missing_tickers = [t for t in self.tickers if t not in all_preloaded_data]
            if missing_tickers:
                logger.info(f"c_ws: Bulk BBG fetch for {len(missing_tickers)} missing tickers...")
                bbg_data = sdl.load_bbg_bulk(missing_tickers, time_start, time_end, self.period)
                all_preloaded_data.update(bbg_data)
        
        # Handle special fields (like IVOL_MID) if they are in self.fields
        special_flds = [f[0] for f in self.fields if len(f)==1 and f[0] not in ['close', 'open', 'high', 'low', 'volume']]
        for fld in special_flds:
             logger.info(f"c_ws: Bulk fetch for special field {fld}...")
             # SQL Bulk
             sql_spec = sdl.load_sql_bulk(self.tickers, time_start, time_end, self.period, fld=fld)
             for t, df_s in sql_spec.items():
                 if t in all_preloaded_data:
                     # Merge special field into existing OHLC df
                     all_preloaded_data[t] = all_preloaded_data[t].combine_first(df_s)
                 else:
                     all_preloaded_data[t] = df_s
             
             # Bloomberg Bulk for missing special field data
             # We check if the field itself is missing from the data
             missing_spec = [t for t in self.tickers if t not in all_preloaded_data or fld not in all_preloaded_data[t].columns]
             if missing_spec:
                  logger.info(f"c_ws: Bulk BBG fetch for special field {fld} ({len(missing_spec)} tickers)...")
                  bbg_spec = sdl.load_bbg_bulk(missing_spec, time_start, time_end, self.period, fld=fld)
                  for t, df_b in bbg_spec.items():
                      if t in all_preloaded_data:
                          all_preloaded_data[t] = all_preloaded_data[t].combine_first(df_b)
                      else:
                          all_preloaded_data[t] = df_b

        # 4. Create c_vari objects and compute features
        for ticker in self.tickers:
            data = all_preloaded_data.get(ticker, pd.DataFrame())
            
            # Map Bloomberg standard fields to the specific c_vari expectations
            if not data.empty:
                if "close" in data.columns and "close_price" not in data.columns:
                    data = data.rename(columns={"close": "close_price"})
                elif "PX_LAST" in data.columns and "close_price" not in data.columns:
                    data = data.rename(columns={"PX_LAST": "close_price"})
                elif ticker in data.columns and "close_price" not in data.columns:
                    data = data.rename(columns={ticker: "close_price"})
            
            g = c_vari(v=data, code1=ticker, days1=days)
            
            # If upload is requested, we might still need individual checks or a bulk upload
            if upload:
                g.upload(mode_1='u')
            
            gls = []
            for y in self.fields:
                try:
                    result = g.feat(*y)
                    h = result.copy() if isinstance(result, (pd.DataFrame, pd.Series)) else result
                    gls.extend([h])
                except Exception as e:
                    logger.error(f"c_ws: Error computing feat {y} for {ticker}: {e}")
                    gls.extend([np.nan])
            self.sheet.loc[ticker] = gls.copy()
        
        logger.info(f"c_ws: Ref {self.name} completed.")

    def res(self): #result
        # Use map instead of deprecated applymap
        def _to_float(x):
            try:
                if isinstance(x, c_vari):
                    val = x.lf  # Extract the last float value
                    if val is None: return np.nan
                    if isinstance(val, pd.Series):
                        if val.empty: return np.nan
                        return builtins.float(val.iloc[-1])
                    if isinstance(val, (str, bytes)):
                        return val
                    return builtins.float(val)
                elif isinstance(x, pd.Series):
                    if x.empty: return np.nan
                    return builtins.float(x.iloc[-1])
                elif isinstance(x, pd.DataFrame):
                    if x.empty: return np.nan
                    return builtins.float(x.iloc[-1, -1])
                return builtins.float(x)
            except Exception as e:
                return np.nan # Return NaN instead of the object itself to allow calculations
        
        try:
            self.ressheet = self.sheet.map(_to_float, na_action="ignore")
        except TypeError as te:
            logger.critical(f"CRITICAL: sheet.map failed with: {te}")
            raise te

        #format the decimals print
        for r in self.tickers:
            if r in self.ressheet.index: #if some tickers are missing. dont display
                try:
                    self.ressheet.loc[r]=self.ressheet.loc[r].map(lambda x : ("{:,."+builtins.str(self.decdict[r])+"f}").format(x) if isinstance(x, (builtins.int, builtins.float, np.number)) and not pd.isna(x) else x)
                except Exception as e:
                    logger.error(f"Formatting error for {r}: {e}")
        return self.ressheet
    
    def reswd(self):  #result with date
        # Use map instead of deprecated applymap
        def _to_float_wd(x):
            if isinstance(x, c_vari):
                val = x.lfwd
                if isinstance(val, (str, bytes)):
                    return val
                try:
                    return builtins.float(val)
                except ValueError:
                    return val
            try:
                return builtins.float(x)
            except ValueError:
                return x
                
        self.ressheet = self.sheet.map(_to_float_wd, na_action="ignore")
        #format the decimals
        for r in self.tickers:
            if r in self.ressheet.index:
                self.ressheet.loc[r]=self.ressheet.loc[r].map(lambda x : ("{:,."+builtins.str(self.decdict[r])+"f}").format(x) if isinstance(x, (int, builtins.float, np.number)) else x)
        return self.ressheet
    
    def to_streamlit(self):
        """Returns pandas Styler with pos/neg coloring for st.dataframe()"""
        def _color(val):
            try:
                return 'color: #00c853' if float(val) > 0 else ('color: #ff1744' if float(val) < 0 else '')
            except ValueError: return ''
        return self.ressheet.style.map(_color)
    
    def to_plotly(self):
        """Returns plotly Figure with Bloomberg-style dark table"""
        import plotly.graph_objects as go
        df = self.ressheet
        def _cell_colors(col):
            colors = []
            for v in col:
                try:
                    colors.append('#1a4a1a' if float(v) > 0 else ('#4a1a1a' if float(v) < 0 else '#1a1a2e'))
                except ValueError: colors.append('#1a1a2e')
            return colors
        fill = [_cell_colors(df[c]) for c in df.columns]
        fig = go.Figure(go.Table(
            header=dict(values=[''] + list(df.columns), fill_color='#0d1117', font=dict(color='#c9d1d9', size=11)),
            cells=dict(values=[df.index] + [df[c] for c in df.columns],
                       fill_color=['#161b22'] + fill,
                       font=dict(color='#c9d1d9', size=11), align='right')
        ))
        fig.update_layout(margin=dict(l=0,r=0,t=0,b=0), paper_bgcolor='#0d1117')
        return fig
    
    def to_html(self):
        """Returns self-contained HTML string via plotly"""
        return self.to_plotly().to_html(full_html=False, include_plotlyjs='cdn')
    
    def addtic(self,add): #input can be string or a list of strings
        if type(add)==list:
            self.tickers.extend(add)
            self.tickers=list(pd.unique(self.tickers))
        else:
            self.tickers.extend([add])
            self.tickers=list(set(self.tickers))
        
    def addfld(self,add): #field special cuz it can be ema 252. so its a list regardless. just whether a list of list
        if type(add)==list:
            if type(add[0])==list:
                self.fields.extend(add)
            else:
                self.fields.extend([add])
        else:
            self.fields.extend([[add]])
        self.decdict= dict(zip(self.tickers,self.dec))
     
    def png(self):
        ax = plt.subplot(111,frame_on=True)
        ax.xaxis.set_visible(False)
        ax.yaxis.set_visible(False)
        pd.plotting.table(ax,self.ressheet)
        # Ensure png directory exists
        if not os.path.exists('png'):
            os.makedirs('png')
        plt.savefig(f'png\\{self.name}.png',dpi = 200,bbox_inches='tight')
        plt.clf()
    
    def __repr__(self):
        return f"ws name:{self.name}"


# Store worksheets in a dictionary instead of using eval
WORKSHEETS: dict[str, c_ws] = {}

def register_worksheet(name: str, ws: c_ws) -> None:
    """Register a worksheet in the global dictionary."""
    WORKSHEETS[name] = ws

def refresh_all_worksheets(upload: bool = False) -> None:
    """Refresh all registered worksheets."""
    for name, ws in WORKSHEETS.items():
        logger.info(f"Refreshing {name}...")
        ws.ref(upload=upload)



# Initializing global instances
china=c_ws('China_macro')
china.tickers=["CNH Curncy","CNH+12M Curncy",".SCSBA Index","CNRR007 Index","HI1 Index","FCCNYFIX Index","CNYMUSD Index",".CHGOLD Index"]
china.dec=[4,4,0,2,0,4,4,4,4,2]

chinaetf = c_ws("china_Cross_border_etf")
chinaetf.tickers=["513880 CH Equity","513520 CH Equity","513000 CH Equity","159866 CH Equity", "513850 CH Equity","159632 CH Equity","513300 CH Equity","159501 CH Equity","513870 CH Equity","159659 CH Equity", "159850 CH Equity","513180 CH Equity"]

chinant=c_ws('chinanat_team')
chinant.tickers=["510300 CH Equity","510310 CH Equity","510330 CH Equity","515300 CH Equity","510050 CH Equity","159919 CH Equity"]
chinant.fields=[["DS192"],["CUR_MKT_CAP"],["FUND_FLOW"],["FUND_FLOW_1_MONTH"],["FUND_FLOW_YTD"],["PX_VOLUME"],["VOLUME_AVG_5D"],["VOLUME_AVG_10D"],['VOLUME_AVG_20D']]

robot=c_ws('robotics stocks')
robot.tickers=["689009 CH Equity","002747 CH Equity","002338 CH Equity","601689 CH Equity","688001 CH Equity","300747 CH Equity","300161 CH Equity","688088 CH Equity","300115 CH Equity","688017 CH Equity","603728 CH Equity","002230 CH Equity"]
robot.fields=[["DS192"],["PR005"],["PX_VOLUME"],["VOLUME_AVG_5D"],["HT017"],['HT003']]

twlifer=c_ws('Taiwan lifer')
twlifer.tickers=["2867 TT Equity","2881 TT Equity","2882 TT Equity","2883 TT Equity","2888 TT Equity","2891 TT Equity"]
twlifer.fields=[["DS192"],["PX_LAST"],["CUR_MKT_CAP"],["PX_VOLUME"],["VOLUME_AVG_5D"],["VOLUME_AVG_10D"]]

sheet2 = c_ws()
sheet2.tickers = ["EFBF3M Index", "HKDI3M Index", "HIHD03M Index", "HDDR1T Curncy", "HKD+3M FMD Curncy", "HKD+6M FMD Curncy", "HKD+12M FMD Curncy", "HKTURN Index"]
sheet2.dec = [4]*len(sheet2.tickers)
sheet2.decdict = dict(zip(sheet2.tickers, sheet2.dec))
sheet2.name = "hks"
sheet2.fields = [["close"], ["EMA", 10], ["SMA", 22], ["SMA", 100], ["SMA", 252], ['mtdsum'], ['ytdsum']]

# Register all globally defined worksheets
register_worksheet('china', china)
register_worksheet('chinaetf', chinaetf)
register_worksheet('chinant', chinant)
register_worksheet('robot', robot)
register_worksheet('twlifer', twlifer)
register_worksheet('sheet2', sheet2)

if __name__ == "__main__":
    # --- Execute Worksheets ---
    china.ref()
    china.res()
    china.png()

    chinaetf.ressheet = bw.bdp(chinaetf.tickers, ["DS192", "FD018"])
    chinaetf.ressheet["FD018"] = chinaetf.ressheet["FD018"].map(("{:,.2f}").format)
    chinaetf.png()

    chinant.ref(days=100)
    chinant.res()
    chinant.png()

    robot.ref(days=100)
    robot.res()
    robot.png()

    twlifer.ref(days=10)
    twlifer.res()
    twlifer.png()

    sheet2.ref()
    sheet2.res()
    sheet2.png()

    sh_us = c_ws()
    sh_us.tickers = ["FFU5FFZ5 COMB Comdty", "FFU5FFH6 COMB Comdty", "FFZ5FFM6 COMB Comdty", "SFRZ6Z7 COMB Comdty", "S0490FS 3Y1Y BLC Curncy", ".USS25 Index", ".USS510 Index", ".US25 Index", "SD0490FS 3Y2Y BLC Curncy", "SD0490FS 5Y5Y BLC Curncy", "GDGCAFJP Index", "GDGCAKRA Index"]
    sh_us.dec = [2]*len(sh_us.tickers)
    sh_us.decdict = dict(zip(sh_us.tickers, sh_us.dec))
    sh_us.name = "USA"
    sh_us.fields = [["close"], [['EMA', 10], ['EMA', 20]]]
    sh_us.ref()
    sh_us.res()
    sh_us.png()
    register_worksheet('usa', sh_us)

    bond_fut = c_ws()
    bond_fut.name = "bond_futures"
    bond_fut.tickers = ["TFS1 Comdty", "TFC1 Comdty", "TFT1 Comdty", "TU1 Comdty", "FV1 Comdty", "TY1 Comdty", "UXY1 Comdty", "WN1 Comdty", "RX1 Comdty"]
    bond_fut.dec = [2]*len(bond_fut.tickers)
    bond_fut.fields = [["close"], ["FUT_IMPLIED_REPO_RT"], ["FUT_CTD_NET_BASIS"], ["CTD_FORWARD_YTM_LAST"]]
    bond_fut.ref(days=10)
    bond_fut.res()
    bond_fut.png()
    register_worksheet('bond_futures', bond_fut)

    onvol = c_ws()
    onvol.name = "onvol"
    onvol.tickers = ["EURUSDVON Curncy", "GBPUSDVON Curncy", "USDJPYVON Curncy", "USDCHFVON Curncy", "AUDUSDVON Curncy", "NZDUSDVON Curncy", "USDCNHVON Curncy", "USDKRWVON Curncy", "USDSGDVON Curncy", "USDINRVON Curncy", "XAUUSDVON Curncy"]
    onvol.dec = [2]*len(onvol.tickers)
    onvol.fields = [["close"]]
    onvol.ref(upload=True)
    onvol.res()
    onvol.ressheet["imp_move"] = onvol.ressheet["close"].astype(builtins.float)/24
    onvol.ressheet["imp_move"] = onvol.ressheet["imp_move"].map(("{:,.2f}").format)
    # Correcting potential shadowing in existing code
    loffx = onvol.ressheet.index.to_series().apply(lambda x: x[0:6] + x[-7:]).values
    fx_rates = bw.bdp(list(loffx), 'px_last').T[list(loffx)].T
    onvol.ressheet['fx1'] = (fx_rates.iloc[:, 0].to_list()*((onvol.ressheet["imp_move"].astype(builtins.float)/-200)+1)).map(("{:,.4f}").format)
    onvol.ressheet['fx2'] = (fx_rates.iloc[:, 0].to_list()*(1+onvol.ressheet["imp_move"].astype(builtins.float)/200)).map(("{:,.4f}").format)
    onvol.png()
    register_worksheet('onvol', onvol)

    last6 = c_ws()
    last6.name = 'cpi_last6'
    last6.tickers = []
    last6.addtic('PCE CMOM Index')
    last6.addtic(['ECCPEMUM Index', 'GRCP2HMM Index', 'UKRPCJMR Index', 'TDMIMOM Index', 'KOCPIMOM Index', 'SICPIMOM Index', 'CMCPCORE Index', 'CPUPXCHG Index'])
    last6.fields = [["DS002"], ['close']]
    last6.dec = [4]
    last6.ref()
    last6.sheet['last6A'] = last6.sheet['close'].apply(lambda x: 100*(np.power(np.prod(x.df_raw.iloc[-6:]/100+1), 2)-1))
    last6.res()
    last6.png()
    register_worksheet('cpi_last6', last6)

    # SOFR and Bond Futures Implied Movement Tracker
    fut_vol = c_ws('fut_vol')
    fut_vol.tickers = ["TY1 Comdty", "FV1 Comdty", "TU1 Comdty", "SFR1 Comdty", "SFR2 Comdty", "SFR3 Comdty", "SFR4 Comdty"]
    fut_vol.dec = [4]*len(fut_vol.tickers)
    fut_vol.fields = [["close"], ["IVOL_MID"]] 
    fut_vol.ref(upload=False)
    fut_vol.res()
    
    # Implied Vol and Move calculation proxy
    move_idx_df = bw.bdp("MOVE Index", "px_last")
    move_idx = move_idx_df.iloc[0,0] if not move_idx_df.empty else 90.0
    
    def calc_imp_move(row):
        # Use IVOL if available, otherwise MOVE index
        try:
            ivol = builtins.float(row["IVOL_MID"]) if not pd.isna(row["IVOL_MID"]) else move_idx
            price = builtins.float(row["close"])
            return (price * (ivol/10000.0) / 15.87)
        except Exception:
            return np.nan

    fut_vol.ressheet["implied_vol"] = fut_vol.ressheet["IVOL_MID"].fillna(move_idx)
    fut_vol.ressheet["imp_move_1d"] = fut_vol.ressheet.apply(calc_imp_move, axis=1)
    fut_vol.ressheet["imp_move_1d"] = fut_vol.ressheet["imp_move_1d"].map(("{:,.4f}").format)
    fut_vol.png()
    register_worksheet('fut_vol', fut_vol)