import pandas as pd
from datetime import datetime
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
import math
from s_data_prep import s_data_prep as sdp
import s_data_plot
import matplotlib.pyplot as plt
import seaborn as sns
sns.set()
np.set_printoptions(threshold=np.inf)
import re
import scipy.stats as stats

class s_data_analysis:

    def __init__(self):
        """
        中层板块1：model_analysis.py 数据分析模块
        """
    @staticmethod
    def df_eval(df_in,sim_str):
        """
        Input: df_in : dataframe   sim_str : string
        Output result : dataframe, index=dates, data = boolean
        """
        if type(sim_str) == str:
            #tokenize
            p = re.compile(r"\s*[!<>=]+\s*\-?\d+\.?\d*\s*")
            token = p.findall(sim_str)   # >5 , <-4.8 , ==5
            boo = p.split(sim_str)   #''  ' and' 'or' ''
            reconstruct = ""
            assert len(boo) == len(token)+1
            for i in range(len(token)):
                reconstruct = reconstruct + 'y' + token[i] +' '+  boo[i+1]+' ' #add 2 space to avoid and-y
            boo = p.split(sim_str)
            try:
                result=df_in[df_in.columns[0]].apply(lambda y: eval(reconstruct))
            except Exception as e:
                print(e)
                return None
        return result
    

    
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
        ls_row_string = re.split('\,',fil_str)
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
    #agg  last,sda.rgn,sda.diff,sda,rtn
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
        dfsub['woy']=dfsub['datetime'].dt.weekofyear
        uniq_woy=sorted(dfsub['woy'].unique())
        dfsub['cod']=dfsub['close_price'].pct_change()
        dfsub['dif']=dfsub['close_price'].diff()  #save it for one day change the class method might not work
        #table = pd.pivot_table(dfsub,values='close_price',index='year',columns='month',aggfunc=cls.rtn)
        #table = pd.pivot_table(dfsub,values='close_price',index='year',columns='month',aggfunc=cls.rgn)
        #not using above cuz it calculate month start #1 - #30.. not mom
        dfsub1=pd.DataFrame()
        if ind=='year':
            if agg=='mean':
                dfsub1=dfsub.resample("M",on='datetime').last()
                dfsub1['res']=dfsub1['close_price'].diff()
            elif agg=='range':
                dfsub1['res']=dfsub.resample("M",on='datetime')['high_price'].max()-dfsub.resample("M",on='datetime')['low_price'].min()
        else:
            ind='month'
            if col==ind:
                col='day'
            dfsub1=dfsub.resample("D",on='datetime').last()
            dfsub1['res']=dfsub1['dif']
            #dfsub1['res']=dfsub1['close_price']
        table = pd.pivot_table(dfsub1,values='res',index=ind,columns=col,aggfunc='mean')
        #table = pd.pivot_table(dfsub,values='cod',index='month',columns='day',aggfunc='mean')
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
        res=pd.DataFrame()
        for t in comp:
            datett=ls_date[-t:]
            dfq=df.query("date in @datett")
            res[str(t)] = pd.pivot_table(dfq,values='cumv',index='time',aggfunc='mean')
        
        pct = round(res.dropna().iloc[[-1]]/res.dropna().iloc[-1,3],3)
        print(f"Nth average as a percentage of last 30 days average")
        print(pct)
        
        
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
            print("(error): sda.historical.event list is empty")
            print(ae)
            return
        try:
            assert '[' in str(period) and ']' in str(period) #如果event_list为空则返回，历史没有这一场景        
        except AssertionError as ae1:
            print("(error): sda.historical.period not a list")
            print(ae1)
            return
        #parse the list as a string. find the numbers only
        try:
            str_p = str(period)
            s = re.compile(r"\-?\d+")
            ls_notnum = s.split(str_p)
            ls_num = list(np.array(s.findall(str_p)).astype(int))
            assert len(ls_notnum)-1 == len(ls_num)
        except Exception as e:
            print("(error) sda:historical parse period string error")
            print(e)
            return
        for event_date in event_list: #pd.to_datetime(event_list, format='%Y-%m-%d'):
            try:
                lb=dfsub.columns[0]
                cur_i = dfsub[dfsub[lb] >= event_date].index.values[0]  #cur_i is the integer index of the current date
                #print(cur_i)
                dfsub['relative'] = dfsub.index-cur_i
            except:
                print(f"(prompt): target data no overlap with {event_date}")
                continue #continue to go to next loop, pass is to ignore
            #each pass we get the list of forward dates  
            if ':' in str(period): #mode 1 period list otherwise mode 2 [1,2,3,4,5]
                ls_num= list(np.arange(start=ls_num[0],stop=ls_num[1]+1))
            #add closing as a percentile    
            #at this point period will be [-6,-5,-4,-3,-2,-1,0] or [-6,-4,1,4,10]
            row_res =[]
            c1lb=dfsub.columns[1] #should be the number row
            for p in ls_num:
                try:                
                    assert type(p)==np.int32 or type(p)==int
                except Exception as e:
                    print("(error) : sda:historical")
                    print(e)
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
                    print("(warning): sda:historical calculate sub performance error")
                    print(e)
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
            print("(error): sda.historical.event list is empty")
            print(ae)
            return
        try:
            assert '[' in str(period) and ']' in str(period) #如果event_list为空则返回，历史没有这一场景        
        except AssertionError as ae1:
            print("(error): sda.historical.period not a list")
            print(ae1)
            return
        #parse the list as a string. find the numbers only
        try:
            str_p = str(period)
            s = re.compile(r"\-?\d+")
            ls_notnum = s.split(str_p)
            ls_num = list(np.array(s.findall(str_p)).astype(int))
            assert len(ls_notnum)-1 == len(ls_num)
        except Exception as e:
            print("(error) sda:historical parse period string error")
            print(e)
            return
        
        for event_date in event_list: #pd.to_datetime(event_list, format='%Y-%m-%d'):
            try:
                lb=dfsub.columns[0]
                cur_i = dfsub[dfsub[lb] >= event_date].index.values[0]  #cur_i is the integer index of the current date
                #print(cur_i)
                #dfsub['relative'] = dfsub.index-cur_i
            except:
                print(f"(prompt): target data no overlap with {event_date}")
                continue #continue to go to next loop, pass is to ignore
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
                    print("(warning): sda:historical calculate sub performance error")
                    print(e)
                row_res.append(value)
            df_row=pd.DataFrame([row_res],index=[event_date],columns=ls_num) #list in will be a column. [[]] will be row
            dfres = pd.concat([dfres, df_row], axis=0)  #将每一次发生的列都concat到一起
        #win_rate = show_df.cumprod().iloc[-1, :][show_df.cumprod().iloc[-1, :] >= 1].count()/show_df.shape[1]
        return dfres#, win_rate
    
    @staticmethod
    def corr( A, B ):
        #ideally add periodity check
        C = A.merg()
        return A.corrwith(B,method='pearson')
    
    @staticmethod
    def info(A):
        print('count :',A.count())
        print('win rate :',int(sum(A>0)/A.count()*100))
        print('median :',A.median())
        print('mean :',round(A.mean(),4))
        print('kurt :',round(A.kurt(),2))
        print('skew :',round(A.skew(),2))
        
        

  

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
    
    
