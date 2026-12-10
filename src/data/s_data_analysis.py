import ast
import operator
import pandas as pd
from datetime import datetime
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import warnings
warnings.filterwarnings('ignore')
import numpy as np
import math
from .s_data_prep import s_data_prep as sdp
from .s_data_plot import s_data_plot
import re
import scipy.stats as stats
from scipy.stats import f_oneway
import logging
logger = logging.getLogger(__name__)


_ALLOWED_CMP_OPS = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}

_ALLOWED_UNARY_OPS = {
    ast.Not: operator.not_,
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def _eval_ast_node(node: ast.AST, context: dict):
    """Evaluate a strictly whitelisted filter AST node without dynamic evaluation."""
    if isinstance(node, ast.Expression):
        return _eval_ast_node(node.body, context)
    if isinstance(node, ast.Constant):
        if isinstance(node.value, (int, float, str, bool)) or node.value is None:
            return node.value
        raise ValueError(f"Disallowed literal type: {type(node.value).__name__}")
    if isinstance(node, ast.Name):
        if node.id not in context:
            raise ValueError(f"Unknown or disallowed identifier: {node.id!r}")
        return context[node.id]
    if isinstance(node, ast.Subscript):
        if not isinstance(node.value, ast.Name) or node.value.id != "df" or "df" not in context:
            raise ValueError("Subscript access is only permitted on 'df'")
        key = _eval_ast_node(node.slice, context)
        if not isinstance(key, str):
            raise ValueError("DataFrame subscript key must be a string column name")
        return context["df"][key]
    if isinstance(node, ast.UnaryOp):
        op_fn = _ALLOWED_UNARY_OPS.get(type(node.op))
        if op_fn is None:
            raise ValueError(f"Disallowed unary operator: {type(node.op).__name__}")
        return op_fn(_eval_ast_node(node.operand, context))
    if isinstance(node, ast.BoolOp):
        if isinstance(node.op, ast.And):
            val = True
            for item in node.values:
                val = _eval_ast_node(item, context)
                if not bool(val):
                    return False
            return bool(val)
        if isinstance(node.op, ast.Or):
            for item in node.values:
                val = _eval_ast_node(item, context)
                if bool(val):
                    return True
            return False
        raise ValueError(f"Disallowed boolean operator: {type(node.op).__name__}")
    if isinstance(node, ast.Compare):
        left = _eval_ast_node(node.left, context)
        for op, comparator in zip(node.ops, node.comparators):
            op_fn = _ALLOWED_CMP_OPS.get(type(op))
            if op_fn is None:
                raise ValueError(f"Disallowed comparison operator: {type(op).__name__}")
            right = _eval_ast_node(comparator, context)
            if not op_fn(left, right):
                return False
            left = right
        return True
    raise ValueError(f"Disallowed AST node in filter expression: {type(node).__name__}")


def safe_eval_filter(expression: str, context: dict):
    """Parse and evaluate a comparison/boolean filter expression using an AST whitelist.

    Allows only comparison ops, boolean ops (and/or/not), numeric/string literals,
    and whitelisted context names (e.g. scalar ``y`` or ``df['col']``). Strictly
    rejects function calls, attribute chains, lambdas, and comprehensions.
    """
    if not isinstance(expression, str) or not expression.strip():
        raise ValueError("Filter expression must be a non-empty string")
    tree = ast.parse(expression, mode="eval")
    return _eval_ast_node(tree, context)


def _close_frame_via_dao(symbol: str) -> pd.DataFrame:
    """Return the daily close series for ``symbol`` from the unified DAO.

    Replaces the legacy ``c_vari(...).df_raw`` construction, which referenced an
    unimported name (a latent ``NameError``) and depended on the deleted
    ``src.data.s_data_load`` loader.
    """
    from datetime import date, timedelta

    from src.data import dao as unified_dao
    from src.data.access.types import DataAccessError

    try:
        result = unified_dao.market.history(
            symbols=(symbol,), start=date.today() - timedelta(days=730), end=date.today(),
            fields=("close_price",),
        )
        frame = result.require_usable()
    except DataAccessError as exc:
        logger.warning("_close_frame_via_dao(%s): %s", symbol, exc)
        return pd.DataFrame()
    except Exception:
        logger.exception("_close_frame_via_dao(%s): unexpected DAO failure", symbol)
        return pd.DataFrame()

    frame = pd.DataFrame(frame).copy()
    if "close_price" in frame.columns:
        values = pd.to_numeric(frame["close_price"], errors="coerce")
        index = pd.to_datetime(frame.get("trade_date", frame.index), errors="coerce")
        return pd.Series(values.to_numpy(), index=index, name=symbol).dropna().to_frame()
    return frame


class s_data_analysis:

    def __init__(self):
        """
        中层板块1：model_analysis.py 数据分析模块
        """
    
    @staticmethod
    def to_percent(temp, position):
        return '%0.01f'%(100*temp) + '%'

    @staticmethod
    def df_eval(df_in, sim_str):
        """
        Input: df_in : dataframe   sim_str : string
        Output result : series/dataframe, index=dates, data = boolean
        """
        if not isinstance(sim_str, str):
            return None
        p = re.compile(r"\s*[!<>=]+\s*\-?\d+\.?\d*\s*")
        token = p.findall(sim_str)   # >5 , <-4.8 , ==5
        boo = p.split(sim_str)   # ''  ' and' 'or' ''
        if not token or len(boo) != len(token) + 1 or boo[0].strip() not in ("", "(", "not", "not ("):
            logger.error("Invalid filter expression: %r", sim_str)
            return None
        reconstruct = boo[0]
        for i in range(len(token)):
            reconstruct = reconstruct + " y" + token[i] + " " + boo[i + 1] + " "
        reconstruct = reconstruct.strip()
        try:
            # Pre-validate AST once before applying row-wise
            tree = ast.parse(reconstruct, mode="eval")
            series = df_in[df_in.columns[0]]
            return series.apply(lambda y: bool(_eval_ast_node(tree, {"y": y})))
        except Exception as e:
            logger.error("Safe filter evaluation rejected expression %r: %s", sim_str, e)
            return None
    

    
    @classmethod #class method so he can access df_eval
    def df_filt(cls,df_ind,fil_str):
        """
        input: clean dataframe, args = ">5,<3,<-2.2" , [>5|<4,]
        output: dataframe index= eventlist values = df_in
        build a basic for integers/float only.cannot do everything e.g. > 200dma. need
        """
        
        #parse string
        #method a, go through n rows, slice 3 rows each. and each 3 rows loop into df_eval
        #method b, by list of filter, first pass to dataframe get bool. 2nd to dataframe shift(-1), 3nd to dataframe shift(-2)
        #b is faster, vectorized
        ls_row_string = re.split(r'\,',fil_str)
        crit_count = len(ls_row_string)
        df_in = df_ind.copy()
        df_in['signal']=False
        ls_df_sh = []
        # for c in range(crit_count):
        #     ls_df_sh.append(cls.df_eval(df_in.shift(-c),ls_row_string[c]))
        # df_in['signal'] = np.logical_and.reduce(ls_df_sh,axis=0)
        for c in range(crit_count-1,-1,-1):
            ls_df_sh.append(cls.df_eval(df_in.shift((crit_count-1-c)),ls_row_string[c]))
        df_in['signal'] = np.logical_and.reduce(ls_df_sh,axis=0)
        return df_in.loc[df_in['signal'],[df_in.columns[0]]]
        
    @classmethod
    
    #calculate period return
    def rtn(cls,s):
        if not isinstance(s, (pd.Series, pd.DataFrame, np.array)):
            raise TypeError()
        return s.iloc[-1]/s.iloc[0]
        #print(df_in)
    
    @classmethod
    
    #calculate period return
    def diff(cls,s):
        if not isinstance(s, (pd.Series, pd.DataFrame, np.array)):
            raise TypeError()
        return s.iloc[-1]-s.iloc[0]
    @classmethod
    def rgn(cls,s):
        if not isinstance(s, (pd.Series, pd.DataFrame, np.array)):
            raise TypeError()
        return s.max()-s.min()
        
    
    @classmethod
    #agg  last,sda.rgn,sda.diff,sda.rtn
    def seag(cls,df_in,agg='mean',val='close_price',ind='year',col='month'):
        #takes in daily data. ind to indicate if month day or year month
        #default agg = mean, method = dif/diff
        dfsub = df_in.reset_index()
        l_dfsub = len(dfsub)
        
        dfsub['datetime'] = pd.to_datetime(dfsub['datetime'])
        dfsub['year']=dfsub['datetime'].dt.year
        uniq_y=sorted(dfsub['year'].unique())
        dfsub['month']=dfsub['datetime'].dt.month
        uniq_m=sorted(dfsub['month'].unique())
        dfsub['day']=dfsub['datetime'].dt.day
        uniq_d=sorted(dfsub['day'].unique())
        dfsub['doy']=dfsub['datetime'].dt.dayofyear
        uniq_doy=sorted(dfsub['doy'].unique())
        dfsub['woy']=dfsub['datetime'].dt.isocalendar().week 
        uniq_woy=sorted(dfsub['woy'].unique())
        dfsub['cod']=dfsub['close_price'].pct_change()
        dfsub['dif']=dfsub['close_price'].diff()  #save it for one day change the class method might not work
        #table = pd.pivot_table(dfsub,values='close_price',index='year',columns='month',aggfunc=cls.rtn)
        #table = pd.pivot_table(dfsub,values='close_price',index='year',columns='month',aggfunc=cls.rgn)
        #not using above cuz it calculate month start #1 - #30.. not mom
        dfsub1=pd.DataFrame()
        if ind=='year':
            freq = 'ME' if pd.__version__ >= '2.2.0' else 'M'
            if agg=='mean':
                dfsub1=dfsub.resample(freq,on='datetime').last()
                dfsub1['res']=dfsub1['close_price'].diff()
            elif agg=='range':
                dfsub1=dfsub.resample(freq,on='datetime').last()
                dfsub1['res']=dfsub.resample(freq,on='datetime')['high_price'].max()-dfsub.resample(freq,on='datetime')['low_price'].min()
                
        else:
            ind='month'
            if col==ind:
                col='day'
            dfsub1=dfsub.resample("D",on='datetime').last()
            dfsub1['res']=dfsub1['dif']
            #dfsub1['res']=dfsub1['close_price']
        table = pd.pivot_table(dfsub1,values='res',index=ind,columns=col,aggfunc='mean')
        #table = pd.pivot_table(dfsub,values='cod',index='month',columns='day',aggfunc='mean')
        tablertn=pd.pivot_table(dfsub,values='cod',index='month',columns='day',aggfunc='sum')
        tablertgn=pd.pivot_table(dfsub,values='close_price',index='month',columns='day',aggfunc=cls.rgn)
        return table
    
 
    @classmethod
    def tod(cls,df_in,time=[0,23.99],comp=[1,5,10,30,90]):#calculate the time of date volume, averaged by 'comp' of days
        
        df=sdp.qslice(df_in,time).reset_index()
        df['datetime'] = pd.to_datetime(df['datetime'])
        df['date']=df['datetime'].dt.date
        ls_date = sorted(df['date'].unique())
        df['month']=df['datetime'].dt.month
        df['day']=df['datetime'].dt.day

        df['doy']=df['datetime'].dt.dayofyear
        df['time']=df['datetime'].dt.time
        ls_time = sorted(df['time'].unique())
        #print(ls_time)
        res=pd.DataFrame(index=ls_time)
        for t in comp:
            datett=ls_date[-t:]
            dfq=df.query("date in @datett")
            res[str(t)] = pd.pivot_table(dfq,values='cumv',index='time',aggfunc='mean')
        
        pct = round(res.dropna().iloc[[-1]]/res.dropna().iloc[-1,3],3)
        logger.info(f"Nth average as a percentage of last 30 days average")
        logger.info(pct)
        
        
        #last24
        #dattetim
        cur_t= df['datetime'].iloc[-1]
        old_t= cur_t-pd.Timedelta('24 hours')
        dfq1 = df.query('datetime>=@old_t and datetime <=@cur_t')
        vwap24=np.dot(dfq1['close_price'],dfq1['volume']) / np.sum(dfq1['volume'])
        
        
        
        return res
    @classmethod
    def vwap(cls,df_in,timeframe=['1 hour','4 hours','8 hours','24 hours','3 days']):
        df = df_in.reset_index()
        df['datetime'] = pd.to_datetime(df['datetime'])
        
        cur_t= df['datetime'].iloc[-1]
        result=[]
        for t in timeframe:
            old_t= cur_t-pd.Timedelta(t)
            dfq1 = df.query('datetime>=@old_t and datetime <=@cur_t')
            ans=np.dot(dfq1['close_price'],dfq1['volume']) / np.sum(dfq1['volume'])
            result.append(ans)
        
        res=pd.DataFrame(columns=timeframe)
        res.loc['vwap']=np.round(result,4)
        
        return res
    
    
    
    
    #momentum signal table. but data not clean... need to back fill NA
    #mode S for sum of all zscore. A for average
    #MK measure the score just normalized by vol.. not deducting mean
    #agg signal is the sum of scores (score is ref to 0)
    
    
    
    
    #res = sda.momentum(xaud.df_raw,lb=1265,zlb=252,avg="S")
    #output [0] is the dataframe. [1] is saved for aggregate signal
    #res , res1 = sda.momentum([c_vari('HSI Index').df_raw,c_vari('NKY Index').df_raw,c_vari('XIN9I Index').df_raw],lb=2500,zlb=252,avg="S")
    #res1[0]
    @classmethod
    def momentum(cls, df_in,lb=3650,zlb=252,ma=[10, 20, 40, 80, 160, 262, 524],avg='S',mode='S'):
        if type(df_in)!=list:
            df_in=[df_in]
        df_out=[]
        for dfi in df_in:
            dfi = dfi.reset_index()
            dfi['datetime'] = pd.to_datetime(dfi['datetime'])
            
            if len(dfi)>lb:
                dfi=dfi.iloc[-(lb+ma[-1]):,:]
            ws= dfi[['datetime','close_price']]
            for x in range(len(ma)-1):
                col_name = str(ma[x])+"D MAVG/"+str(ma[x+1])+ "D MAVG"
                col_nameS = str(ma[x])+"D MAVG/"+str(ma[x+1])+ "D MAVG Score"
                if avg=='S':
                    tmp=ws['close_price'].rolling(ma[x]).mean()-ws['close_price'].rolling(ma[x+1]).mean()
                else:
                    tmp=ws['close_price'].ewm(span=ma[x]).mean()-ws['close_price'].ewm(span=ma[x+1]).mean()
                
                
               
                #display the raw data
                #ws[col_name]=tmp
                
                #tmp=ws['close_price'].rolling(ma[x]).mean()-ws['close_price'].rolling(ma[x+1]).mean()
                
                # ws[col_nameS] = (tmp-tmp.rolling(zlb).mean())/tmp.rolling(zlb).std()
                #SRC
                ws[col_nameS] = (tmp)/tmp.rolling(zlb).std()
 
            ws['aggS'] = ws.iloc[:,2:].sum(axis=1)
            
            # ws['aggSZ']= (ws['AggS']-ws['AggS'].rolling(zlb).mean())/ws['AggS'].rolling(zlb).std()
                
            #SRC
            ws['aggSZ']= (ws['aggS']-0)/ws['aggS'].rolling(zlb).std()
            df_out.append(ws.set_index('datetime'))
        #cross sectional
        df_css = pd.DataFrame()
        tmp=pd.DataFrame()
        for i in range(len(df_out)):
            tmp[i]=df_out[i]['aggSZ']
        
            
    
        tmpsum=tmp.sum(axis=1)
        tmpavg=tmpsum/len(df_out)
        tmpsds=tmp.std(axis=1,ddof=1)
        
        
        #ccs contains the cross sectional score
        #df_out contains the list of DFs
        for i in range(len(df_out)):
            #how carson cals it
            # df_out[i]['csZ']=(df_out[i]['aggSZ']-df_css['avg'])/df_css['avg'].rolling(zlb).std()
            
            #src1 for momentum cross over signal and backtester
            # df_out[i]['csZ']=(df_out[i]['aggSZ']-df_css['avg'])
            
            
            #src2 for trade scoring.. normalized by cross sectional std of the scores
            df_out[i]['csZ']=(df_out[i]['aggSZ']-tmpavg)/tmpsds
            df_css['csZ_' + str(i)] = df_out[i]['csZ']
        
        
        
        return df_css.iloc[:,:],df_out
            
            
            
    
    
    @classmethod
    def tza(cls,df_in):
        
        interval = {'TOK':[6,15],'TOKLON':[15,17],'LON':[17,20],"NYLON":[20,1],"NY":[1,6],"WMR":[23,23.99]}
        ints = list(interval.keys())
        intt = list(interval.values())
        timeframe=['1 day','2 days','3 days','5 days','10 days','30 days']
        res = pd.DataFrame(columns=timeframe)
        for sess in ints:
            tl= interval[sess]
            t0=tl[0]
            t1=tl[1]    
            if t1>t0:
                #qslice will give daily Rn and diff based on its own open/close
                tmp=sdp.qslice(df_in,tl,inclusive_='left').reset_index()
            
            else:
                tmp1=sdp.qslice(df_in,[t0,23.999],inclusive_='left')
                tmp2=sdp.qslice(df_in,[0,t1],inclusive_='left')
                tmp=pd.concat([tmp1,tmp2],verify_integrity=True)
                tmp=tmp.sort_index().reset_index()
                
            #at this point the dataframe has a datetime column
        
            cur_t= tmp['datetime'].iloc[-1]
            result = []
            for tf in timeframe:
                
                old_t= cur_t - pd.Timedelta(tf)
                dfq = tmp.query('datetime > @old_t and datetime <= @cur_t')
                dfq['cum']=dfq['Rn'].cumsum()
                
                #change here for rates
                #dfq['cum']=dfq['diff'].cumsum() 
                result.append(dfq['cum'].iloc[-1])
            
            res.loc[sess+str(interval[sess])]=result
        
        #ignore the fixings
        res.loc['total(24hr)']=res.iloc[0:-1].sum()
        return res
    
    @classmethod
    def session_slice(cls, df_input, periods=[["09:15:00", "12:00:00"], ["13:00:00", "16:00:00"], ["17:00:00", "03:00:00"]]):
        """
        Ported from c_time_slic. Generates daily returns for specific time windows.
        """
        from datetime import datetime
        df = df_input.copy()
        if 'datetime' not in df.columns:
            df = df.reset_index()
        
        df["date"] = df["datetime"].apply(lambda x: str(x).split(" ")[0])
        result_df = pd.DataFrame()
        
        for i, (start, end) in enumerate(periods):
            # Use sdp.qslice if possible, but here we need grouped returns per date
            df["begin"] = df["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+start, '%Y-%m-%d %H:%M:%S'))
            # Handle overnight end times
            if datetime.strptime(end, "%H:%M:%S") < datetime.strptime(start, "%H:%M:%S"):
                 df["end"] = df["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+end, '%Y-%m-%d %H:%M:%S') + pd.Timedelta(days=1))
            else:
                 df["end"] = df["datetime"].apply(lambda x: datetime.strptime(str(x).split(" ")[0]+" "+end, '%Y-%m-%d %H:%M:%S'))
            
            mask = (df["datetime"] > df["begin"]) & (df["datetime"] <= df["end"])
            sub = df[mask]
            
            col_name = f"T{i+1}_return"
            result_df[col_name] = sub.groupby('date')['close_price'].last() / sub.groupby('date')['open_price'].first() - 1
            
        result_df["total"] = result_df.sum(axis=1)
        # Contribution of each session to total absolute movement
        for i in range(len(periods)):
            col = f"T{i+1}_return"
            result_df[f"cumT{i+1}_total"] = result_df[col] / abs(result_df.iloc[:, 0:len(periods)]).sum(axis=1)
            
        return result_df.sort_index().fillna(0)

    @classmethod
    def session_analysis(cls, result_df, periods_count=3):
        """
        Ported from c_time_slic. Generates 7 specialized charts and a statistical summary report.
        """
        import matplotlib.pyplot as plt
        
        report_df = result_df.iloc[:, 0:periods_count].describe().T
        try:
            report_df["std_ann"] = report_df['std'] * math.sqrt(len(result_df))
            # Cumulative returns
            report_df['cum_return'] = (result_df.iloc[:, 0:periods_count] + 1).cumprod().iloc[-1]
            report_df['sharpe_ratio'] = (report_df['cum_return'] - 1) / report_df['std_ann']
            report_df['contrib_pct'] = (report_df['cum_return'] - 1) / (abs(report_df['cum_return'] - 1).sum())
            report_df = report_df.T
        except Exception as e:
            logger.error(f"Session analysis failed: {e}")
            return None

        # 1. Timeline of cumulative returns
        s_data_plot.session_cum_return(result_df, periods_count)

        # 2. Daily income source analysis
        s_data_plot.session_income_source(result_df, periods_count)

        # 3. Violin Plot: Expectations vs Volatility
        s_data_plot.session_violin(result_df, periods_count)

        # 4. Win Rate Bar Chart
        up_df = result_df.iloc[:, :periods_count][result_df.iloc[:, :periods_count] > 0].describe().fillna(0)
        win_rates = result_df.iloc[:, :periods_count][result_df.iloc[:, :periods_count] > 0].count() / len(result_df)
        s_data_plot.session_win_rate(win_rates)

        # Final Report Aggregation
        up_df.loc['win_rate'] = win_rates
        down_df = result_df.iloc[:, :periods_count][result_df.iloc[:, :periods_count] < 0].describe().fillna(0)
        down_df.loc['lose_rate'] = 1 - win_rates
        
        final_report = report_df.iloc[-4:, :] # last 4 rows are our calculated metrics
        final_report = pd.concat([final_report, up_df.loc[['mean', 'std', 'win_rate']], down_df.loc[['mean', 'std', 'lose_rate']]])
        
        # ANOVA Significance
        for col_name in result_df.columns[:periods_count]:
            other_cols = [c for c in result_df.columns[:periods_count] if c != col_name]
            for other in other_cols:
                stat, p = f_oneway(result_df[col_name], result_df[other])
                if p > 0.05:
                    logger.info(f"Note: Session {col_name} is NOT significantly different from {other} (p={p:.2f})")

        return round(final_report, 4)
    
    @staticmethod
    def histr(df_tg,event_list,period=[-3,-1,0,1,3,5,10,30],mode="A"):  #mode "A" as is, "M" mean "C" cumulative
        """
        input : Dataframe: target variable, index=datetime, only 1 column or ohlc
        event_list : series of dates
        period: list [1,3,7] , [1:10], [-6:10]
        mode is on per row basis. e.g. [5] mean on [1:5]   [-5] means from -5 th day into 0. avoided the -ve sign in backward counting
        """
        dfsub = df_tg.reset_index()  #copy the df with integer indexing
        l_dfsub = len(dfsub)
        dfres = pd.DataFrame()
        try:
            assert len(event_list) > 0  #如果event_list为空则返回，历史没有这一场景        
        except AssertionError as ae:
            logger.error("(error): sda.historical.event list is empty")
            logger.error(ae)
            return
        try:
            assert '[' in str(period) and ']' in str(period) #如果event_list为空则返回，历史没有这一场景        
        except AssertionError as ae1:
            logger.error("(error): sda.historical.period not a list")
            logger.error(ae1)
            return
        #parse the list as a string. find the numbers only
        try:
            str_p = str(period)
            s = re.compile(r"\-?\d+")
            ls_notnum = s.split(str_p)
            ls_num = list(np.array(s.findall(str_p)).astype(int))
            assert len(ls_notnum)-1 == len(ls_num)
        except Exception as e:
            logger.error("(error) sda:historical parse period string error")
            logger.error(e)
            return
        for event_date in event_list: #pd.to_datetime(event_list, format='%Y-%m-%d'):
            try:
                lb=dfsub.columns[0]
                cur_i = dfsub[dfsub[lb] >= event_date].index.values[0]
                dfsub['relative'] = dfsub.index-cur_i
            except Exception:
                logger.warning(f"(prompt): target data no overlap with {event_date}")
                continue
            #each pass we get the list of forward dates  
            if ':' in str(period): #mode 1 period list otherwise mode 2 [1,2,3,4,5]
                ls_num= list(np.arange(start=ls_num[0],stop=ls_num[1]+1))
            #add closing as a percentile    
            #at this point period will be [-6,-5,-4,-3,-2,-1,0] or [-6,-4,1,4,10]
            row_res =[]
            c1lb=dfsub.columns[1] #should be the number row
            #dfsubr= dfsub.set_index('relative')
        
            for p in ls_num:
                try:                
                    assert type(p)==np.int32 or type(p)==int
                except Exception as e:
                    logger.error("(error) : sda:historical")
                    logger.error(e)
                value=np.nan
                try: #calculate the value by slicing
                    if p==0:
                        value = round(dfsub.iloc[cur_i,1],4)
                    elif p<0: #current row not counting
                        tempdf = dfsub.iloc[cur_i+p:cur_i,:] if cur_i+p >= 0 else pd.DataFrame()
                        #print(tempdf)
                        #this part can be replace by function in s data prep
                        if mode=="C":
                            value = (tempdf.cumsum().iloc[-1,1]) #cumsum returns a df
                        elif mode=="M":
                            value = round(tempdf[c1lb].mean(),4) #mean returns a series on df, a number on a series
                        elif mode== "A":
                            value = tempdf.iloc[0,1]
                        elif mode == "SD":
                            value = round(tempdf[c1lb].std(),4)
                        elif mode == "SR":
                            value = round((tempdf.cumsum().iloc[-1,1])/tempdf[c1lb].std(),4)
                        elif mode == "R":
                            value = tempdf[c1lb][0]
                        elif mode == "MAX":
                            value = tempdf[c1lb].max()
                        elif mode == "MIN":
                            value = tempdf[c1lb].min()
                        
                        #value = 
                    else:
                        tempdf = dfsub.iloc[cur_i+1:cur_i+p+1,:] if cur_i+p+1 <= l_dfsub else pd.DataFrame() 
                        if mode=="C":
                            value = tempdf.cumsum().iloc[-1,1]
                        elif mode=="M":
                            value = round(tempdf[c1lb].mean(),4)
                        elif mode== "A":
                            value = tempdf.iloc[-1,1]
                        elif mode == "SD":
                            value = round(tempdf[c1lb].std(),4)
                        elif mode == "SR": #sharpe ratio
                            value = round(tempdf.cumsum().iloc[-1,1]/tempdf[c1lb].std(),4)
                        elif mode == "R": #range
                            value = tempdf[c1lb].max()-tempdf[c1lb].min()
                        elif mode == "MAX":
                            value = tempdf[c1lb].max()
                        elif mode == "MIN":
                            value = tempdf[c1lb].min()
                except Exception as e:
                    logger.warning("(warning): sda:historical calculate sub performance error")
                    logger.warning(e)
                row_res.append(value)
            df_row=pd.DataFrame([row_res],index=[event_date],columns=ls_num) #list in will be a column. [[]] will be row
            dfres = pd.concat([dfres, df_row], axis=0)  #将每一次发生的列都concat到一起
        #win_rate = show_df.cumprod().iloc[-1, :][show_df.cumprod().iloc[-1, :] >= 1].count()/show_df.shape[1]
        return dfres#, win_rate
    
    def hist(df_tg,event_list,period=[-3,-1,0,1,3,5,10,30],mode="A"):  #mode "A" as is, "M" mean "C" cumulative
        """
        input : Dataframe: target variable, index=datetime, only 1 column(close,return) or ohlc
        event_list : series of dates
        period: list [1,3,7] , [1:10], [-6:10]
        mode is on per row basis. e.g. [5] mean on [1:5][-5] means from -5 th day into 0. avoided the -ve sign in backward counting
        """
        dfsub = df_tg.reset_index()  #copy the df with integer indexing
        l_dfsub = len(dfsub)
        dfres = pd.DataFrame()
        dfc = dfsub.columns
        ldfc = len(dfc)
        dftype = ldfc>2
        if dftype:
            dfsub['R'] = dfsub['close_price'].pct_change()
        try:
            assert len(event_list) > 0  #如果event_list为空则返回，历史没有这一场景        
        except AssertionError as ae:
            logger.error("(error): sda.historical.event list is empty")
            logger.error(ae)
            return
        try:
            assert '[' in str(period) and ']' in str(period) #如果event_list为空则返回，历史没有这一场景        
        except AssertionError as ae1:
            logger.error("(error): sda.historical.period not a list")
            logger.error(ae1)
            return
        #parse the list as a string. find the numbers only
        try:
            str_p = str(period)
            s = re.compile(r"\-?\d+")
            ls_notnum = s.split(str_p)
            ls_num = list(np.array(s.findall(str_p)).astype(int))
            assert len(ls_notnum)-1 == len(ls_num)
        except Exception as e:
            logger.error("(error) sda:historical parse period string error")
            logger.error(e)
            return
        
        for event_date in event_list: #pd.to_datetime(event_list, format='%Y-%m-%d'):
            try:
                lb=dfsub.columns[0]
                cur_i = dfsub[dfsub[lb] >= event_date].index.values[0]
            except Exception:
                logger.warning(f"(prompt): target data no overlap with {event_date}")
                continue
            #each pass we get the list of forward dates  
            if ':' in str(period): #mode 1 period list otherwise mode 2 [1,2,3,4,5]
                ls_num = list(np.arange(start=ls_num[0],stop=ls_num[1]+1))
            #at this point period will be [-6,-5,-4,-3,-2,-1,0] or [-6,-4,1,4,10]
            row_res =[]
            #c1lb=dfsub.columns[1] #should be the number row
            for p in ls_num:
                assert type(p)==np.int32 or type(p)==int
                value=np.nan
                try: #calculate the value by slicing
                    if p==0:
                        tempdf = dfsub.iloc[cur_i:cur_i+1,:]
                        if dftype:
                            value = sdp.hist_ana(tempdf,mode)
                        else:
                            value = tempdf.iloc[-1,1]
                    elif p<0: #current row not counting if data is daily return
                        #last row is p, first row is the ev item
                        tempdf = dfsub.iloc[cur_i+p:cur_i+1,:] if cur_i+p >= 0 else pd.DataFrame()
                        # if mode == "A":
                        #     tempdf=tempdf.iloc[::-1]
                        value = sdp.hist_ana(tempdf.iloc[::-1],mode)
                        #print(tempdf)
                    else:
                        #
                        
                        tempdf = dfsub.iloc[cur_i+1:cur_i+p+1,:] if cur_i+p+1 <= l_dfsub else pd.DataFrame() 
                        value = sdp.hist_ana(tempdf,mode)
                        #print(tempdf)
                except Exception as e:
                    logger.warning("(warning): sda:historical calculate sub performance error")
                    logger.warning(e)
                row_res.append(value)
            df_row=pd.DataFrame([row_res],index=[event_date],columns=ls_num) #list in will be a column. [[]] will be row
            dfres = pd.concat([dfres, df_row], axis=0)  #将每一次发生的列都concat到一起
        #win_rate = show_df.cumprod().iloc[-1, :][show_df.cumprod().iloc[-1, :] >= 1].count()/show_df.shape[1]
        return dfres#, win_rate
    
    # ============================================================================
    # NEW ENHANCED EVENT IMPACT ANALYSIS FUNCTIONS
    # Added: Statistical tests, benchmarking, grouping, filtering, visualization
    # ============================================================================
    
    @staticmethod
    def event_impact_enhanced(df_target, event_list, benchmark_df=None, 
                             period=[-3, -1, 0, 1, 3, 5, 10],
                             min_events=3):
        """
        Enhanced event impact analysis with statistical tests.
        
        IMPROVEMENTS over original hist():
        - Statistical significance testing (t-test, p-values)
        - Benchmark comparison (vs market index)
        - Event filtering options
        - Summary statistics
        
        Args:
            df_target: Target asset DataFrame with close_price
            event_list: List of event dates
            benchmark_df: Benchmark/index DataFrame for comparison (optional)
            period: Period list for analysis
            min_events: Minimum events required for valid statistics
        
        Returns:
            Dictionary with analysis results
        """
        # Use the existing hist function to get base results
        df_result = s_data_analysis.hist(df_target, event_list, period=period, mode="A")
        
        if df_result is None or len(df_result) < min_events:
            return {"error": f"Insufficient events (need {min_events}, got {len(event_list) if event_list else 0})"}
        
        # Calculate statistics for each period
        stats_dict = {}
        
        for col in df_result.columns:
            values = df_result[col].dropna()
            
            if len(values) >= min_events:
                mean_val = values.mean()
                std_val = values.std()
                median_val = values.median()
                t_stat, p_value = stats.ttest_1samp(values, 0)  # Test vs zero
                
                # Confidence interval (95%)
                ci = stats.t.interval(0.95, len(values)-1, loc=mean_val, scale=stats.sem(values))
                
                # Win rate (positive returns)
                win_rate = (values > 0).sum() / len(values) * 100
                
                # Benchmark-adjusted (if provided)
                benchmark_adj = None
                if benchmark_df is not None:
                    bench_result = s_data_analysis.hist(benchmark_df, event_list, period=[col], mode="A")
                    if bench_result is not None and not bench_result.empty:
                        bench_vals = bench_result[col].dropna()
                        if len(bench_vals) > 0:
                            benchmark_adj = mean_val - bench_vals.mean()
                            # T-test for difference
                            t_stat_diff, p_val_diff = stats.ttest_ind(values, bench_vals)
                            benchmark_adj_stats = {
                                'adj_return': benchmark_adj,
                                't_stat_diff': t_stat_diff,
                                'p_value_diff': p_val_diff,
                                'significant': p_val_diff < 0.05
                            }
                
                stats_dict[col] = {
                    'mean': mean_val,
                    'std': std_val,
                    'median': median_val,
                    't_stat': t_stat,
                    'p_value': p_value,
                    'significant': p_value < 0.05,
                    'ci_lower': ci[0] if not np.isnan(ci[0]) else None,
                    'ci_upper': ci[1] if not np.isnan(ci[1]) else None,
                    'win_rate': win_rate,
                    'n_events': len(values),
                    'benchmark_adj': benchmark_adj_stats if benchmark_adj_stats else None
                }
        
        return {
            'event_returns': df_result,
            'statistics': stats_dict,
            'summary': {
                'total_events': len(event_list),
                'valid_events': len(df_result),
                'periods_analyzed': list(stats_dict.keys())
            }
        }
    
    @staticmethod
    def event_group_analysis(df_target, event_list, group_by='month',
                           period=[-3, 0, 1, 3, 5], min_events=2):
        """
        Event impact analysis with grouping/categorization.
        
        IMPROVEMENTS:
        - Group events by month, year, day of week, market condition
        - Aggregate statistics per group
        - Compare performance across groups
        
        Args:
            df_target: Target asset DataFrame
            event_list: List of event dates
            group_by: 'month', 'year', 'dow' (day of week), 'quarter'
            period: Period list for analysis
            min_events: Minimum events per group
        
        Returns:
            DataFrame with grouped statistics
        """
        # Get base event returns
        df_result = s_data_analysis.hist(df_target, event_list, period=period, mode="A")
        
        if df_result is None:
            return None
        
        # Convert event dates to datetime and create groups
        event_dates = pd.to_datetime(df_result.index)
        
        group_data = {
            'month': event_dates.month,
            'year': event_dates.year,
            'dow': event_dates.dayofweek,  # 0=Monday, 4=Friday
            'quarter': event_dates.quarter
        }
        
        group_col = group_data.get(group_by, event_dates.month)
        
        # Create results DataFrame
        results = []
        
        for group_val in sorted(group_col.unique()):
            mask = group_col == group_val
            group_events = df_result[mask]
            
            if len(group_events) >= min_events:
                group_stats = {'group': str(group_val), 'n_events': len(group_events)}
                
                for col in group_events.columns:
                    vals = group_events[col].dropna()
                    if len(vals) > 0:
                        group_stats[f'{col}_mean'] = vals.mean()
                        group_stats[f'{col}_median'] = vals.median()
                        group_stats[f'{col}_std'] = vals.std()
                        group_stats[f'{col}_win_rate'] = (vals > 0).sum() / len(vals) * 100
                
                results.append(group_stats)
        
        return pd.DataFrame(results)
    
    @staticmethod
    def event_cumulative_chart(df_target, event_list, benchmark_df=None,
                               period=[-5, -3, -1, 0, 1, 3, 5, 10]):
        """
        Generate cumulative returns chart data for event analysis.
        
        IMPROVEMENTS:
        - Calculate cumulative average returns across all events
        - Generate data for visualization
        - Optional benchmark overlay
        
        Args:
            df_target: Target asset DataFrame
            event_list: List of event dates
            benchmark_df: Benchmark DataFrame (optional)
            period: Period list
        
        Returns:
            DataFrame suitable for cumulative chart plotting
        """
        # Get event returns
        df_events = s_data_analysis.hist(df_target, event_list, period=period, mode="C")
        
        if df_events is None or df_events.empty:
            return None
        
        # Calculate cumulative average return
        # First convert to returns if they are prices
        if df_events.iloc[:, 0].abs().mean() > 1:  # Likely prices, not returns
            df_returns = df_events.pct_change(axis=1).fillna(0)
        else:
            df_returns = df_events
        
        # Average cumulative return across all events
        avg_cum_return = df_returns.mean(axis=0)
        
        # Standard error for confidence bands
        sem = df_returns.sem(axis=0)
        
        result = pd.DataFrame({
            'period': df_returns.columns,
            'avg_cumulative_return': avg_cum_return.values,
            'sem': sem.values,
            'ci_upper': (avg_cum_return + 1.96 * sem).values,
            'ci_lower': (avg_cum_return - 1.96 * sem).values
        })
        
        # Add benchmark if provided
        if benchmark_df is not None:
            bench_events = s_data_analysis.hist(benchmark_df, event_list, period=period, mode="C")
            if bench_events is not None:
                if bench_events.iloc[:, 0].abs().mean() > 1:
                    bench_returns = bench_events.pct_change(axis=1).fillna(0)
                else:
                    bench_returns = bench_events
                result['benchmark_avg'] = bench_returns.mean(axis=0).values
        
        return result
    
    @staticmethod
    def event_filter(df_target, event_list, filter_criteria=None):
        """
        Filter events based on criteria.
        
        IMPROVEMENTS:
        - Filter by return threshold
        - Filter by date range
        - Filter by pre-event return
        
        Args:
            df_target: Target asset DataFrame
            event_list: List of event dates
            filter_criteria: Dict with filter rules:
                - 'pre_event_days': lookback days before event
                - 'min_pre_return': minimum pre-event return
                - 'max_pre_return': maximum pre-event return
                - 'start_date': earliest event date
                - 'end_date': latest event date
                - 'min_post_return': minimum post-event return
        
        Returns:
            Filtered list of event dates
        """
        if filter_criteria is None:
            return event_list
        
        # Get event returns
        df_events = s_data_analysis.hist(df_target, event_list, period=[-1, 0, 1], mode="A")
        
        if df_events is None:
            return event_list
        
        filtered_dates = []
        
        for event_date in event_list:
            try:
                event_dt = pd.to_datetime(event_date)
                
                # Date range filter
                if 'start_date' in filter_criteria:
                    if event_dt < pd.to_datetime(filter_criteria['start_date']):
                        continue
                if 'end_date' in filter_criteria:
                    if event_dt > pd.to_datetime(filter_criteria['end_date']):
                        continue
                
                # Pre-event return filter
                if event_date in df_events.index:
                    row = df_events.loc[event_date]
                    
                    if 'pre_event_days' in filter_criteria:
                        pre_days = filter_criteria['pre_event_days']
                        pre_period = list(range(-pre_days, 0))
                        pre_df = s_data_analysis.hist(df_target, [event_date], 
                                                     period=pre_period, mode="C")
                        if pre_df is not None and not pre_df.empty:
                            pre_ret = pre_df.iloc[:, -1].values[0]
                            
                            if 'min_pre_return' in filter_criteria:
                                if pre_ret < filter_criteria['min_pre_return']:
                                    continue
                            if 'max_pre_return' in filter_criteria:
                                if pre_ret > filter_criteria['max_pre_return']:
                                    continue
                    
                    # Post-event return filter
                    if 'min_post_return' in filter_criteria:
                        if 1 in row.index:
                            post_ret = row[1]
                            if post_ret < filter_criteria['min_post_return']:
                                continue
                
                filtered_dates.append(event_date)
                
            except Exception as e:
                continue
        
        return filtered_dates
    
    @staticmethod
    def event_summary_report(df_target, event_list, benchmark_df=None,
                           period=[-3, -1, 0, 1, 3, 5, 10]):
        """
        Generate comprehensive event impact summary report.
        
        IMPROVEMENTS:
        - All-in-one report combining multiple analyses
        - Statistical significance
        - Benchmark comparison
        - Visualization data
        
        Returns:
            Dictionary with complete analysis
        """
        # Basic event impact
        impact = s_data_analysis.event_impact_enhanced(
            df_target, event_list, benchmark_df, period
        )
        
        # Group analysis by month
        group_analysis = s_data_analysis.event_group_analysis(
            df_target, event_list, group_by='month', period=period
        )
        
        # Cumulative chart data
        chart_data = s_data_analysis.event_cumulative_chart(
            df_target, event_list, benchmark_df, period
        )
        
        # Summary statistics
        summary = {
            'impact_analysis': impact,
            'group_analysis': group_analysis,
            'chart_data': chart_data,
            'n_events': len(event_list),
            'period': period
        }
        
        return summary
    
    @staticmethod
    def event_significance_test(df_target, event_list, benchmark_df=None,
                               period=[0, 1, 3, 5], n_bootstrap=1000):
        """
        Bootstrap-based significance testing for event returns.
        
        IMPROVEMENTS:
        - Non-parametric bootstrap test
        - Compare against random event dates
        - Calculate statistical significance
        
        Args:
            df_target: Target asset DataFrame
            event_list: List of event dates
            benchmark_df: Benchmark DataFrame (optional)
            period: Period to test
            n_bootstrap: Number of bootstrap iterations
        
        Returns:
            Dictionary with test results
        """
        # Get actual event returns
        actual_returns = s_data_analysis.hist(df_target, event_list, period=period, mode="C")
        
        if actual_returns is None or actual_returns.empty:
            return None
        
        # Average return across events for each period
        actual_avg = actual_returns.mean()
        
        # Generate random event dates for bootstrap
        df_dates = df_target.index
        min_date = df_dates.min()
        max_date = df_dates.max()
        
        random_returns = []
        for _ in range(n_bootstrap):
            # Generate random dates within the range
            n_events = len(event_list)
            random_dates = np.random.choice(df_dates, size=n_events, replace=True)
            random_dates = sorted(pd.to_datetime(random_dates))
            
            rand_result = s_data_analysis.hist(df_target, random_dates, period=period, mode="C")
            if rand_result is not None and not rand_result.empty:
                random_returns.append(rand_result.mean())
        
        if not random_returns:
            return None
        
        random_df = pd.DataFrame(random_returns)
        random_mean = random_df.mean()
        random_std = random_df.std()
        
        # Calculate z-scores and p-values
        z_scores = (actual_avg - random_mean) / random_std
        p_values = 2 * (1 - stats.norm.cdf(abs(z_scores)))
        
        return {
            'actual_returns': actual_avg.to_dict(),
            'random_mean': random_mean.to_dict(),
            'random_std': random_std.to_dict(),
            'z_scores': z_scores.to_dict(),
            'p_values': p_values.to_dict(),
            'significant': {k: v < 0.05 for k, v in p_values.items()},
            'n_bootstrap': n_bootstrap,
            'interpretation': {
                k: 'Significant' if v < 0.05 else 'Not significant' 
                for k, v in p_values.items()
            }
        }
    
    
    @staticmethod
    def corr( A, B ):
        #ideally add periodity check
        C = A.merg()
        return A.corrwith(B,method='pearson')
    
    @staticmethod
    def info(A):
        logger.info('count :',A.count())
        logger.info('win rate :',int(sum(A>0)/A.count()*100))
        logger.info('median :',A.median())
        logger.info('mean :',round(A.mean(),4))
        logger.info('kurt :',round(A.kurt(),2))
        logger.info('skew :',round(A.skew(),2))
        return

    @staticmethod
    def rel_perf(tickers, reference_date=None):
        # --- 1. Assert and Handle Tickers Input ---
        # Allow string, list, or DataFrame
        assert isinstance(tickers, (str, list, pd.DataFrame)), \
            "Tickers must be a string, a list of strings, or a pandas DataFrame."
        
        if isinstance(tickers, pd.DataFrame):
            ticker_list = [tickers]
        elif isinstance(tickers, str):
            ticker_list = [_close_frame_via_dao(tickers)]
        elif isinstance(tickers[0],str):
            ticker_list = [_close_frame_via_dao(t) for t in tickers]
        else: #its a list of DF
            ticker_list=tickers
        # --- 2. Assert and Parse Dates ---
        try:
            if reference_date is None:
                ref_dt = ticker_list[0].index[0]
                ref_dt = pd.to_datetime(ref_dt)
            else:
                ref_dt=pd.to_datetime(reference_date)
        except Exception as e:
            raise AssertionError(f"Could not parse date: {e}")
    
        data= pd.concat([x['close_price'] for x in ticker_list],axis=1)
    
        # --- 4. Calculate Performance ---
        # Find the price at or immediately after the reference date
        try:
            initial_prices = data.loc[ref_dt:].iloc[0]
            current_prices = data.iloc[-1]
        except IndexError:
            return f"Error: No data found on or after {reference_date}."
    
        data1 = ((data - initial_prices) / initial_prices) * 100
        performance = current_prices/initial_prices*100
        # --- 5. Format and Show Result ---
        report = pd.DataFrame({
            'Start Price': initial_prices,
            'Current Price': current_prices,
            'Return %': performance
        }).sort_values(by='Return %', ascending=False)
        logger.info(report)
        return data1


  

    @staticmethod
    def lead_lag(analysis_set, X, X_number, Y, Y_number):
        """
        模块2的子模块2：lead_lag分析
        """
        #选取需要分析的列
        analysis_set_sub = analysis_set.loc[:,['datetime', Y["name"][Y_number]+"_"+Y["factor"][Y_number]+"_"+Y["index"][0], X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]]]  #选取需要的列
        #根据列的特征进行处理，将其转为信号
        for i in range(1, 5): #分析delay 1到5期的数据
            analysis_set_sub["delay_%s" %i] = analysis_set.loc[:, X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]].shift(i)  #shift代表将时间delay
        analysis_set_sub = analysis_set_sub.dropna().reset_index(drop=True)
        c_data_plot.pairplot(analysis_set_sub)

    @staticmethod
    def simple_testing(analysis_set, X, X_number, Y, Y_number):
        """
        模块2的子模块3:simple_testing 简单的多空回测外部调用函数
        """
        #选取需要分析的列
        analysis_set_sub = analysis_set.loc[:,['datetime', Y["name"][Y_number]+"_"+Y["factor"][Y_number]+"_"+Y["index"][0], X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]]]
        #根据列的特征进行处理，将其转为信号
        analysis_set_sub["X_signal"] = c_data_prep.to_signal(analysis_set.loc[:,X["name"][X_number]+"_"+X["factor"][X_number]+"_"+X["index"][0]])
        # 回测
        analysis_set_sub = analysis_set_sub.dropna().reset_index(drop=True)
        analysis_set_sub.loc[:, ['benchmark', 'same', 'diff']] = 1.0  #基准，同向，反向
        for i in range(len(analysis_set_sub) - 1):  #计算不同情况的净值曲线
            analysis_set_sub.loc[i + 1, 'benchmark'] = analysis_set_sub.loc[i, 'benchmark'] * math.exp(analysis_set_sub.iloc[i + 1, 1])
            analysis_set_sub.loc[i + 1, 'same'] = analysis_set_sub.loc[i, 'same'] * math.exp(
                analysis_set_sub.iloc[i + 1, 1] * analysis_set_sub.iloc[i + 1, 3])
            analysis_set_sub.loc[i + 1, 'diff'] = analysis_set_sub.loc[i, 'diff'] * math.exp(
                analysis_set_sub.iloc[i + 1, 1] * analysis_set_sub.iloc[i + 1, 3] * (-1))
        # 绘图
        analysis_set_sub = analysis_set_sub.set_index('datetime')
        analysis_set_plt = analysis_set_sub.iloc[:, 3:]  #能用于绘图的部分列
        plt.title('%s days ago %s_%s predicted today %s' % (X['delay_time'][X_number], X['name'][X_number], X['factor'][X_number], Y['name'][Y_number]))  # 添加标题
        c_data_plot.lineplt(analysis_set_plt)


    @staticmethod
    def his_plt(analysis_set, event_list, title, X, X_number, Y, Y_number, duration):
        """
        将df根据信号signal进行筛选并且绘制
        """
        if len(event_list) == 0:
            print(f"(warning): The conditions you set are too harsh, and there is no corresponding scene in history for {X['name'][X_number]}")
            return None, None
        else:
            analysis_set = c_data_analysis.feature_eng(analysis_set, X, Y, Y_number)   #根据数据类型处理股票
            show_df, win_rate = c_data_analysis.historical(analysis_set, event_list, duration, Y,
                                                           Y_number)  # 将该日期导入到该函数便可以获得该日期后self.duration天的表现收益率
            c_data_plot.multi_lineplt(show_df, title, duration)  # 将该绘图结果可视化，此为多线段图
            return show_df, win_rate

    @staticmethod
    def feature_eng(analysis_set, X, Y, Y_number):
        if Y["factor"][Y_number] == "close_price" or "high_price" or "low_price" or "open_price":
            analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]] = analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]].pct_change() + 1
        elif Y["factor"][Y_number] == "volume":
            analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]] = (analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]] / analysis_set.loc[:, Y["name"][Y_number]+"_"+ Y["factor"][Y_number] +"_"+Y["index"][0]].rolling(5).mean())
        for i in range(len(X['name'])):
            if X["factor"][i] == "close_price" or "high_price" or "low_price" or "open_price":
                analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]] = analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]].pct_change() + 1
            elif X["factor"][i] == "volume":
                analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]] = (analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]] / analysis_set.loc[:, X["name"][i]+"_"+ X["factor"][i] +"_"+X["index"][0]].rolling(5).mean())
        return analysis_set
    
    
    # ============================================================================
    # VAR (Value at Risk) Shock Prediction & Risk Scoring
    # ============================================================================
    
    @staticmethod
    def var_historical(returns, confidence_level=0.95):
        """
        Calculate Historical VAR (Value at Risk).
        
        Args:
            returns: Return series
            confidence_level: Confidence level (e.g., 0.95 for 95%)
        
        Returns:
            VAR value (positive number representing loss)
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns['close_price'].pct_change() if 'close_price' in returns.columns else returns.iloc[:, 0].pct_change()
        
        var = np.percentile(returns, (1 - confidence_level) * 100)
        return abs(var)  # Return as positive loss
    
    @staticmethod
    def var_parametric(returns, confidence_level=0.95):
        """
        Calculate Parametric (Gaussian) VAR.
        
        Args:
            returns: Return series
            confidence_level: Confidence level
        
        Returns:
            VAR value
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns['close_price'].pct_change() if 'close_price' in returns.columns else returns.iloc[:, 0].pct_change()
        
        mu = returns.mean()
        sigma = returns.std()
        z_score = stats.norm.ppf(1 - confidence_level)
        var = -(mu + z_score * sigma)
        return abs(var)
    
    @staticmethod
    def var_cornish_fisher(returns, confidence_level=0.95):
        """
        Calculate Cornish-Fisher VAR (accounts for skewness and kurtosis).
        
        Args:
            returns: Return series
            confidence_level: Confidence level
        
        Returns:
            VAR value adjusted for non-normality
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns['close_price'].pct_change() if 'close_price' in returns.columns else returns.iloc[:, 0].pct_change()
        
        mu = returns.mean()
        sigma = returns.std()
        skew = stats.skew(returns.dropna())
        kurt = stats.kurtosis(returns.dropna())
        
        # Cornish-Fisher expansion
        z = stats.norm.ppf(1 - confidence_level)
        z_cf = (z + 
                (z**2 - 1) * skew / 6 + 
                (z**3 - 3*z) * kurt / 24 - 
                (2*z**3 - 5*z) * skew**2 / 36)
        
        var = -(mu + z_cf * sigma)
        return abs(var)
    
    @staticmethod
    def var_monte_carlo(returns, confidence_level=0.95, simulations=10000):
        """
        Calculate Monte Carlo VAR.
        
        Args:
            returns: Return series
            confidence_level: Confidence level
            simulations: Number of simulations
        
        Returns:
            VAR value from Monte Carlo simulation
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns['close_price'].pct_change() if 'close_price' in returns.columns else returns.iloc[:, 0].pct_change()
        
        mu = returns.mean()
        sigma = returns.std()
        
        # Simulate returns
        simulated_returns = np.random.normal(mu, sigma, simulations)
        var = np.percentile(simulated_returns, (1 - confidence_level) * 100)
        return abs(var)
    
    @staticmethod
    def cvar(returns, confidence_level=0.95):
        """
        Calculate Conditional VAR (Expected Shortfall).
        
        Args:
            returns: Return series
            confidence_level: Confidence level
        
        Returns:
            CVAR value (expected loss beyond VAR)
        """
        if isinstance(returns, pd.DataFrame):
            returns = returns['close_price'].pct_change() if 'close_price' in returns.columns else returns.iloc[:, 0].pct_change()
        
        var = np.percentile(returns, (1 - confidence_level) * 100)
        cvar = returns[returns <= var].mean()
        return abs(cvar)
    
    @staticmethod
    def risk_scoring(df, periods=[1, 5, 10, 20], confidence=0.95):
        """
        Comprehensive risk scoring using multiple VAR measures.
        
        Args:
            df: DataFrame with close_price
            periods: List of lookback periods for VAR calculation
            confidence: Confidence level
        
        Returns:
            DataFrame with risk scores
        """
        if isinstance(df, pd.DataFrame):
            returns = df['close_price'].pct_change() if 'close_price' in df.columns else df.iloc[:, 0].pct_change()
        else:
            returns = df.pct_change()
        
        result = pd.DataFrame(index=['var_hist', 'var_param', 'var_cf', 'var_mc', 'cvar', 'risk_score'])
        
        for period in periods:
            ret = returns.iloc[-period:] if period <= len(returns) else returns
            
            var_hist = s_data_analysis.var_historical(ret, confidence)
            var_param = s_data_analysis.var_parametric(ret, confidence)
            var_cf = s_data_analysis.var_cornish_fisher(ret, confidence)
            var_mc = s_data_analysis.var_monte_carlo(ret, confidence)
            cvar = s_data_analysis.cvar(ret, confidence)
            
            # Normalized risk score (0-100)
            # Higher score = higher risk
            risk_score = ((var_hist + var_param + var_cf + var_mc + cvar) / 5) * 100
            
            result[f'{period}d'] = [var_hist, var_param, var_cf, var_mc, cvar, risk_score]
        
        return result
    
    @staticmethod
    def stress_test(df, shock_percentages=[-5, -10, -15, -20, -25]):
        """
        Stress test: calculate portfolio impact under various shock scenarios.
        
        Args:
            df: DataFrame with close_price
            shock_percentages: List of negative shock percentages
        
        Returns:
            DataFrame with stress test results
        """
        if isinstance(df, pd.DataFrame):
            current_price = df['close_price'].iloc[-1] if 'close_price' in df.columns else df.iloc[-1, 0]
        else:
            current_price = df.iloc[-1]
        
        result = pd.DataFrame({
            'shock_pct': shock_percentages,
            'price_after_shock': [current_price * (1 + s/100) for s in shock_percentages],
            'loss_amount': [current_price * (-s/100) for s in shock_percentages]
        })
        
        return result
    
    @staticmethod
    def expected_shortfall_es(returns, confidence_level=0.95):
        """
        Calculate Expected Shortfall (ES), also known as CVaR.
        
        Args:
            returns: Return series
            confidence_level: Confidence level
        
        Returns:
            ES value
        """
        return s_data_analysis.cvar(returns, confidence_level)
    
    
    # ============================================================================
    # Asset Market Bubble Detection
    # ============================================================================
    
    @staticmethod
    def bubble_indicators(df, short_ma=20, long_ma=50, period=252):
        """
        Calculate multiple bubble indicators.
        
        Args:
            df: DataFrame with close_price
            short_ma: Short moving average period
            long_ma: Long moving average period
            period: Lookback period for calculations
        
        Returns:
            DataFrame with bubble indicators
        """
        if isinstance(df, pd.DataFrame):
            price = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            price = df
        
        price = price.iloc[-period:] if period <= len(price) else price
        
        # Moving averages
        ma_short = price.rolling(short_ma).mean()
        ma_long = price.rolling(long_ma).mean()
        
        # Price relative to MA
        price_ma_ratio = price / ma_long
        
        # Momentum (rate of change)
        momentum_1m = price.pct_change(21)
        momentum_3m = price.pct_change(63)
        momentum_6m = price.pct_change(126)
        
        # Volatility
        volatility = price.pct_change().rolling(21).std() * np.sqrt(252)
        
        # Distance from trend (price vs long MA)
        distance_from_ma = (price - ma_long) / ma_long * 100
        
        return pd.DataFrame({
            'price': price,
            'ma_short': ma_short,
            'ma_long': ma_long,
            'price_ma_ratio': price_ma_ratio,
            'momentum_1m': momentum_1m,
            'momentum_3m': momentum_3m,
            'momentum_6m': momentum_6m,
            'volatility_annual': volatility,
            'distance_from_ma_pct': distance_from_ma
        })
    
    @staticmethod
    def bubble_score(df, short_ma=20, long_ma=50, period=252):
        """
        Calculate overall bubble score (0-100, higher = more bubble-like).
        
        Args:
            df: DataFrame with close_price
            short_ma: Short MA period
            long_ma: Long MA period
            period: Lookback period
        
        Returns:
            Bubble score and components
        """
        indicators = s_data_analysis.bubble_indicators(df, short_ma, long_ma, period)
        
        latest = indicators.iloc[-1]
        
        # Score components (each 0-25, total 0-100)
        
        # 1. Price vs MA ratio (above 1.2 = high bubble)
        ma_score = min(25, max(0, (latest['price_ma_ratio'] - 0.8) * 100))
        
        # 2. Momentum score (high positive = bubble)
        momentum_score = min(25, max(0, latest['momentum_3m'] * 500))
        
        # 3. Volatility score (low volatility in uptrend = potential bubble)
        vol_score = min(25, max(0, (0.5 - latest['volatility_annual']) * 50))
        
        # 4. Distance from MA score
        dist_score = min(25, max(0, latest['distance_from_ma_pct'] * 0.5))
        
        total_score = ma_score + momentum_score + vol_score + dist_score
        
        return {
            'total_score': total_score,
            'ma_score': ma_score,
            'momentum_score': momentum_score,
            'volatility_score': vol_score,
            'distance_score': dist_score,
            'interpretation': 'Extreme Bubble' if total_score > 80 else 
                             'High Bubble Risk' if total_score > 60 else
                             'Moderate Risk' if total_score > 40 else
                             'Low Risk' if total_score > 20 else 'Normal'
        }
    
    @staticmethod
    def detect_bubble_regimes(df, short_ma=20, long_ma=50, period=252):
        """
        Detect bubble regimes over time.
        
        Args:
            df: DataFrame with close_price
            short_ma: Short MA period
            long_ma: Long MA period
            period: Lookback period
        
        Returns:
            DataFrame with bubble regime labels
        """
        indicators = s_data_analysis.bubble_indicators(df, short_ma, long_ma, period)

        pmr = indicators['price_ma_ratio']
        mom = indicators['momentum_3m']
        dist = indicators['distance_from_ma_pct']
        vol = indicators['volatility_annual']

        score = (
            np.select([pmr > 1.2, pmr > 1.1, pmr > 1.0], [25, 15, 5], default=0) +
            np.select([mom > 0.3, mom > 0.2, mom > 0.1], [25, 15, 5], default=0) +
            np.select([dist > 50, dist > 30, dist > 10], [25, 15, 5], default=0) +
            np.select([vol < 0.1, vol < 0.15, vol < 0.2], [25, 15, 5], default=0)
        )

        regimes = np.select(
            [score >= 80, score >= 60, score >= 40, score >= 20],
            ['Extreme Bubble', 'Bubble Building', 'Elevated', 'Normal'],
            default='Undervalued'
        )
        regimes = np.where(pd.isna(pmr), 'N/A', regimes)

        result = indicators.copy()
        result['bubble_score'] = regimes

        return result
    
    @staticmethod
    def supertrend_bubble(df, period=20, multiplier=3):
        """
        Detect bubble using Supertrend indicator logic.
        
        Args:
            df: DataFrame with OHLC prices
            period: ATR period
            multiplier: ATR multiplier
        
        Returns:
            DataFrame with bubble signals
        """
        if isinstance(df, pd.DataFrame):
            high = df['high_price'] if 'high_price' in df.columns else df.iloc[:, 1]
            low = df['low_price'] if 'low_price' in df.columns else df.iloc[:, 2]
            close = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            return None
        
        # Calculate ATR
        tr1 = high - low
        tr2 = abs(high - close.shift(1))
        tr3 = abs(low - close.shift(1))
        tr = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)
        atr = tr.rolling(period).mean()
        
        # Supertrend lines
        upper_band = close + (multiplier * atr)
        lower_band = close - (multiplier * atr)
        
        # Trend direction
        trend = pd.Series(1, index=close.index)  # 1 = uptrend, -1 = downtrend
        
        for i in range(1, len(close)):
            if close.iloc[i] > upper_band.iloc[i-1]:
                trend.iloc[i] = 1
            elif close.iloc[i] < lower_band.iloc[i-1]:
                trend.iloc[i] = -1
            else:
                trend.iloc[i] = trend.iloc[i-1]
        
        # Bubble signal: strong uptrend with price far above lower band
        distance_from_lower = (close - lower_band) / atr
        
        return pd.DataFrame({
            'close': close,
            'atr': atr,
            'upper_band': upper_band,
            'lower_band': lower_band,
            'trend': trend,
            'distance_lower': distance_from_lower,
            'bubble_signal': (trend == 1) & (distance_from_lower > multiplier * 2)
        })
    
    @staticmethod
    def log_periodic_power_law(df, periods=[20, 40, 60, 120], verbose=False):
        """
        Log-Periodic Power Law (LPPL) inspired bubble detection.
        Simplified version that looks for accelerating price patterns.
        
        Args:
            df: DataFrame with close_price
            periods: List of periods to check for bubble patterns
            verbose: Print detailed analysis
        
        Returns:
            Dictionary with bubble detection results
        """
        if isinstance(df, pd.DataFrame):
            price = df['close_price'] if 'close_price' in df.columns else df.iloc[:, 0]
        else:
            price = df
        
        results = {}
        
        for period in periods:
            if period > len(price):
                continue
            
            p = price.iloc[-period:]
            
            # Calculate log returns
            log_returns = np.log(p / p.shift(1)).dropna()
            
            # Price acceleration (second derivative of log price)
            log_price = np.log(p)
            acceleration = log_price.diff().diff().iloc[-1]
            
            # Volatility regime
            vol = log_returns.std() * np.sqrt(252)
            
            # Trend strength
            trend = (p.iloc[-1] - p.iloc[0]) / p.iloc[0]
            
            # Bubble indicator (simplified)
            bubble_score = 0
            
            if acceleration > 0:
                bubble_score += 25
            
            if vol < 0.15:  # Low volatility in uptrend
                bubble_score += 25
            
            if trend > 0.5:  # Strong uptrend
                bubble_score += 25
            
            # Check for power law acceleration
            if len(p) >= 20:
                # Fit power law: log(p) ~ a + b * log(t)
                t = np.arange(len(p))
                log_p = np.log(p.values)
                try:
                    coef = np.polyfit(np.log(t + 1), log_p, 1)
                    power = coef[0]
                    if power > 1.5:
                        bubble_score += 25
                except Exception:
                    pass
            
            results[f'{period}d'] = {
                'bubble_score': bubble_score,
                'acceleration': acceleration,
                'volatility': vol,
                'trend': trend,
                'interpretation': 'Bubble' if bubble_score >= 75 else 
                                 'Potential Bubble' if bubble_score >= 50 else 'Normal'
            }
        
        if verbose:
            for period, res in results.items():
                print(f"\nPeriod: {period}")
                print(f"  Score: {res['bubble_score']}")
                print(f"  Interpretation: {res['interpretation']}")
        
        return results
    
    
