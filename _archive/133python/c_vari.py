# -*- coding: utf-8 -*-
"""
Created on Sun May  9 20:30:22 2021

@author: carso
"""
import pandas as pd
import datetime as dt
import numpy as np

import api_bloomberg as bw
import talib as ta
from talib import abstract
import re

from s_data_load import s_data_load as sdl
from s_data_prep import s_data_prep as sdp
from s_data_plot import s_data_plot as sdplot
from s_sql import update_daily,update_minute

from cfg_base import (bbg_dict,wind_dict,default_csv_path,feat_dict,ta_dict,ta_input_dict)
import statsmodels.api as sm
import scipy.stats as stats
import copy
class c_vari:
    def __init__(self,v=None,index1="X",code1=None,factor1="close_price",market1="HK_share",source1=None,period='D',p=None,fld=None,days1=0):
        self.index=index1
        self.code=code1
        self.factor=[factor1]
        self.market=market1
        self.source=source1
        self.members=[""]
        self.days=days1
        if not p is None: #p is a customed period []
            self.period = p
        else: 
            self.period=period
        self.time_end = dt.datetime.now()
        if days1==0:
            self.time_start = self.time_end - dt.timedelta(days=7300)
        else:
            self.time_start = self.time_end - dt.timedelta(days=days1)
        self.feat_des=""
        self.df_raw=pd.DataFrame()
        self.df_feat=pd.DataFrame()
     
        try:
            if not (v is None):
                if type(v) == c_vari: 
                    self.df_raw=v.df_raw
                    self.code=v.code
                    self.des=v.feat_des
                    self.feat('close')
                elif isinstance(v,pd.DataFrame):
                    self.df_raw=v
                    self.des=""
                elif isinstance(v,str):
                    self.des=""
                    if fld is None:
                        self.load(code=v)
                    else:
                        self.load(code=v,fld=fld)
                else:
                    self.df_raw=pd.DataFrame()
                    self.des=""
                
        except Exception as e:
            print("c_vari initiation error : input not instance of c_vari")
            print(e)
        
 
  
        
      
    def load(self,code,sql=True,update=False,useDT=None,fld=None): #dt is another c vari .. extract dt of it... flds here if load wont be using bdp.
        if hasattr(code,'split'):
            code_list = re.split('\s+|\.',code)  #whitespace or .
            cp=0
    
            try:
                if code_list[-1] in bbg_dict["class"]:
                    if sql and (fld is None): #with special field wont be stored in sql
                        cp=1
                        df_sql = sdl.load_sql(code, self.time_start, self.time_end,self.period)
                        if not df_sql is None:
                            self.df_raw = df_sql.drop('INST',axis=1)
                            self.source = "SQL"
                            self.des="| SQL:"+code+"" if fld is None else fld
                            print("sql data loaded - " + code)
                        else:#cannot find in sql
                            cp=2
                            if useDT is None: #use another c_vari's datetime
                                self.df_raw=sdl.load_bbg(code,self.time_start,self.time_end,self.period,fld=fld)
                            else:
                                self.df_raw=sdl.load_bbg(code,useDT.df_raw.index[0],useDT.df_raw.index[-1],self.period,fld=fld)
                            self.source = "B"
                            self.des="| BBG:"+code+ "" if fld is None else fld
                            if self.period=='m':
                                self.df_raw.index=self.df_raw.index.tz_localize(tz=None)
                            print("bbg data loaded - " + code)
                    else: #force no sql
                        cp=2
                        if useDT is None:
                            self.df_raw=sdl.load_bbg(code,self.time_start,self.time_end,self.period,fld=fld)
                        else:
                            self.df_raw=sdl.load_bbg(code,useDT.df_raw.index[0],useDT.df_raw.index[-1],self.period,fld=fld)
                        self.source = "B"
                        self.des="| BBG:"+code+ "" if fld is None else fld
                        if self.period=='m':
                            self.df_raw.index=self.df_raw.index.tz_localize(tz=None)
                        print("bbg data loaded - " + code)
                elif code_list[-1] in wind_dict["class"]:
                    cp=3
                    self.df_raw=sdl.load_wind(code,self.time_start,self.time_end,self.period)
                    self.source = "W"
                    self.des="| Wind:"+code
                    print("wind data loaded - " + code)
                else:
                    cp=4
                    self.df_raw = sdl.load_csv(code_list[-1])
                    self.source = "CSV"
                    self.des="| CSV:"+code_list[-1]
                  
            except Exception as e:
                print(f"c_vari.load : cp{cp} load error")
                print(e)
            try:
                assert not self.df_raw.empty   
                self.code=code
                self.feat('pct_chg')
            except Exception as e:
                print("c_vari.load : empty df")
            if update:
                if self.period=='D':
                    update_daily(code_=code,dfin_=self.df_raw,mode_='i')
                else:
                    self.df_raw.index=self.df_raw.index.tz_localize(tz=None)
                    update_minute(code_=code,dfin_=self.df_raw,mode_='i')
                
        return self
    
    def load_csv(self,fn,csv_path=default_csv_path):
        self.df_raw = sdl.load_csv(fn)
        self.source = "CSV"
        self.code=fn
        self.des="| CSV: "+fn
        print("csv loaded - " + self.code)
        return self
        
    def ref0(self,update=False,upload=False,force=False):
        if self.source == "B":
            self.df_raw=sdl.load_bbg(self.code,self.time_start,dt.datetime.now(),self.period)
            if self.period=='m':
                self.df_raw.index=self.df_raw.index.tz_localize(tz=None)
            print("ref1:bbg data loaded - " + self.code)
            if upload:
                if sdl.sql_need_upd(code_=self.code,period_=self.period):
                    upd_df = sdl.load_bbg(self.code,self.df_raw.index[-1].to_pydatetime(),dt.datetime.now(),self.period)
                    # print(upd_df)
                    if not upd_df is None:
                        upd_df.rename(columns={'volumee':'volume'},inplace=True)    
                        if self.period=='D':
                            update_daily(code_=self.code,dfin_=self.df_raw,mode_='i')
                        else:
                            upd_df.index=upd_df.index.tz_localize(tz=None)
                            if update:
                                upd_df = self.df_raw.combine_first(upd_df)
                            update_minute(code_=self.code,dfin_=upd_df,mode_='i')
                        self.df_raw = self.df_raw.combine_first(upd_df)
        elif self.source == "W":
            self.df_raw=sdl.load_wind(self.code,self.time_start,self.time_end,self.period)
            print("wind data loaded - " + self.code)
        elif self.source == "CSV":  #save c for custom
            self.load_csv(self.code)  #CSV case var code contains filename
            print("CSV data loaded - " + self.code)
        else:
            #self.df_raw=sdl.load_sql(self.code,self.time_start,self.time_end,self.period).drop(['INST'],axis=1)
            if update:
                if sdl.sql_need_upd(self.code,period_=self.period):
                    print(f"ref2: sql need updating - {self.code}")
                    upd_df = sdl.load_bbg(self.code,self.df_raw.index[-1],dt.datetime.now(),self.period)
                    if upd_df is None:
                        return
                    else:
                        upd_df.rename(columns={'volumee':'volume'},inplace=True)
                        upd_df.index=upd_df.index.tz_localize(tz=None)    
                        self.df_raw = self.df_raw.combine_first(upd_df)
                        print(f"ref3: sql data updated - {self.code}")
                        if upload: #update and #upload
                            if self.period=='D':
                                update_daily(code_=self.code,dfin_=upd_df,mode_='i')
                            else:
                                upd_df.index=upd_df.index.tz_localize(tz=None)
                                upd_df.iloc[0:10,:]
                                update_minute(code_=self.code,dfin_=upd_df,mode_='i')
                            print(f"ref4: sql data uploaded - {self.code}")
                        
            elif upload: #upload only. no update
                if self.period=='D':
                    update_daily(code_=self.code,dfin_=self.df_raw,mode_='i')
                else:
                    update_minute(code_=self.code,dfin_=self.df_raw,mode_='i')
                print(f"ref5: sql data end - {self.code}")
            
            
                return
            else:
                self.df_raw=sdl.load_sql(self.code,self.time_start,self.time_end,self.period).drop(['INST'],axis=1)
     
        return
    
    
    def ref(self,update=False):
        src=self.source
        per=self.period
        
        if src == 'B':
            dfi = sdl.load_bbg(self.code,self.time_start,dt.datetime.now(),per)
            if per=='m':
                dfi.index=dfi.index.tz_localize(tz=None)
            self.df_raw=dfi
            
            print(f"ref1: bloomberg reloaded - {self.code}")
        elif src =='SQL':
            if update:
                if sdl.sql_need_upd(self.code,period_=per):
                    print(f"ref2: sql need updating - {self.code}")
                    dfi = sdl.load_bbg(self.code,self.df_raw.index[-1],dt.datetime.now(),per)
                    if dfi is None:
                        print(f"ref3: bbg query returned None - {self.code} .. return")
                        return
                    if per =='m':
                        dfi.index=dfi.index.tz_localize(tz=None)
                    self.df_raw=self.df_raw.combine_first(dfi)
                    print(f"ref4: sql combined with bbg - {self.code}")
            else: #not update but sql   
                 self.df_raw = sdl.load_sql(self.code,self.time_start,self.time_end,self.period).drop(['INST'],axis=1)
                 print(f"ref5: reloaded from sql - {self.code}")
        elif src == "CSV":  #save c for custom
            self.load_csv(self.code)  #CSV case var code contains filename
            print(f"ref6: CSV data loaded - {self.code} ")
        
        else:
            print(f"ref7: empty variable..return")
        self.feat('diff')
        return
    
    
    def upload(self,mode_1='i'):
        per=self.period
        cod= self.code
        if sdl.sql_need_upd(cod,period_=per):
            if per == 'D':
                update_daily(code_=cod,dfin_=self.df_raw,mode_=mode_1)
            elif per =='m':
                update_minute(code_=cod,dfin_=self.df_raw,mode_=mode_1)
        print(f"upload1: return")
        return
    
    def create(self,*args):  #1 df, #2 name
        arg_list=[]
        for x in args:
            arg_list.append(x)
        #print(len(arg_list))
        #print(type(arg_list[0]))
        try:
            assert type(arg_list[0]) == pd.Series
            p=c_vari()
            p.df_raw=pd.DataFrame(arg_list[0],columns=['close_price'])
            p.feat('close')
            p.source = "C"
            if len(arg_list)>1:
                p.code=arg_list[1]
            else: p.code = "New"
            return p
        except Exception as e:
            print('c_vari.create : error')
            print(e)
            return None
        
    def feat(self,fs,*args):
        #on call, save a new column on the local df_feat
        #return the called column
        #if column doens't exist return None
        
        try:
            assert not self.df_raw.empty
        except Exception as ae:
            print(ae)
            return
        arg_list=[]
        for x in args:
            arg_list.append(x)
        self.df_feat=pd.DataFrame(None)
        #if fs in self.df_feat.columns:
         #   return self.df_feat.loc[:,[fs]]
        #disabled this cuz if EMA(5), then EMA(15) wont work
        if not self.df_feat.empty:
            if list(self.df_raw.index) != list(self.df_feat.index):
                self.df_feat = pd.DataFrame(None)
        if fs == 'pct_chg':
            self.df_feat[fs]=self.df_raw.loc[:,'close_price'].pct_change().round(4)
            c = self.df_feat.columns
            self.df_feat=self.df_feat.drop(columns=c[0:len(c)-1])
            self.feat_des=" | " +fs+str(arg_list)+self.code if not(self.code is None) else ""
            op_names=[fs]
#        elif fs == 'STDDEV'
        elif fs == 'close':
            #self.df_feat[fs]=self.df_raw.loc[:,'close_price']
            self.df_feat=self.df_raw.loc[:,['close_price']]
            self.df_feat.columns=[fs]
            self.feat_des=" | " +fs+str(arg_list)+self.code if not(self.code is None) else ""
            op_names=[fs]
        elif fs == 'diff':
            if len(arg_list)>0:
                p = arg_list[0]
            else:
                p = 1
            self.df_feat=self.df_raw.loc[:,['close_price']].diff(p).round(4)
            self.df_feat.columns=[fs]
            self.feat_des=" | " +fs+str(arg_list)+self.code if not(self.code is None) else ""
            op_names=[fs]
        elif fs=='ytdsum':
            self.df_feat = sdp.ytdsum(self.df_raw.loc[:,['close_price']])
            self.df_feat.rename(columns={'close_price':'ytd'},inplace=True)
            self.feat_des=" | " +fs+str(arg_list)+self.code if not(self.code is None) else ""
        elif fs=='mtdsum':
            self.df_feat = sdp.mtdsum(self.df_raw.loc[:,['close_price']])
            self.df_feat.rename(columns={'close_price':'mtd'},inplace=True)
            # self.feat_des=" | " +fs+str(arg_list)+self.code                                                                             
            self.feat_des=" | " +fs+str(arg_list)+self.code if not(self.code is None) else ""
        elif fs.endswith("Z") or fs.endswith("z"):  #safe cuz talib has no func ending with z
            match = re.search(r'\d+', fs)
            try:
                number = int(match.group())
                mean=self.df_raw.loc[:,['close_price']].rolling(number).mean()
                std = self.df_raw.loc[:,['close_price']].rolling(number).std()
                
                self.df_feat = ((self.df_raw.loc[:,['close_price']]-mean)/std).round(4)
                self.feat_des=" | " +fs+str(arg_list)+self.code if not(self.code is None) else ""
            except Exception as e:
                print('c_vari.feat : Z score reading number fail')
                print(e)
                
                return None
        # elif fs=="fld":
            
        #     if len(arg_list)>0:
        #         p=arg_list[0]
        #     else:
        #         p="PX_LAST"
            
        #     self.df_feat=sdl.load_bbg(self.code,self.time_start,self.time_end,fld=p)
            
        elif fs in ta.get_functions(): #talib funciton by abstract
            try:
                # orig method need to use feat_dict
                # col_list = [self.df_raw[a] for a in feat_dict[fs]]
                # col_list.extend(arg_list)
                # self.df_feat=pd.DataFrame(getattr(ta,fs)(*col_list),columns=[fs])
                #using abstract can read df
                
                #check if nan
                number_nan = self.df_raw.isnull().values.sum()
                if number_nan>0:
                    print(f"backfilling {number_nan} Nans for {self.code}")
                    self.df_raw=self.df_raw.bfill()
                tmp_raw = self.df_raw.rename(columns=ta_dict).astype('float64') #must - save time assigning columns. switch back to ohlc
                
                #in this format need to reassign the param, saving time to assign columns
                param = getattr(abstract,'Function')(fs).parameters #ordered dict [timeperiod,30]
                op_names = getattr(abstract,'Function')(fs).output_names #
                input_array_keys= abstract.Function(fs).get_input_arrays().keys() #return dict_key. olhcv
                for x in np.arange(len(arg_list)):
                    param[list(param.keys())[x]]=arg_list[x]
                #key=list(ta.abstract.Function(fs).input_names.keys())[0]
                #** is to put in dict like param unpacking
                #self.df_feat=pd.DataFrame(getattr(abstract,'Function')(fs)(tmp_raw,**param,**ta_input_dict[fs]),columns=op_names)
                self.df_feat=pd.DataFrame(getattr(abstract,'Function')(fs)(tmp_raw,**param),columns=op_names)
                #rename column 0 as feat name
                op_names = list(op_names)
                op_names[0]=fs
                
                
                self.df_feat.columns=op_names
            except Exception as e:
                print('c_vari.feat : error on TAlib function input')
                print(e)
                return None  #if any exception return null
            self.feat_des=" | " +fs+str(arg_list)
        else: #special field
            try:
                self.df_feat=sdl.load_bbg(self.code,self.time_start,self.time_end,self.period,fld=fs)
                self.feat_des=" | " +fs+str(arg_list)
                return self
            except Exception as e:
                print("c_vari:feat : load_bbg393 failed. try bdp")
                pass
            
            try:
                self.df_feat=sdl.load_bbg(self.code,self.time_start,self.time_end,fld=fs,bdp=True)
                
            except Exception as e1:
                print('c_vari.feat : unrecognized feat or feat param error')
                print(e)
                return None  #if any exception return null

            return self    
            
        # return self.df_feat.loc[:,op_names].round(4) #can return object itself so X.feat(sma).feat(EMA)
        return copy.deepcopy(self)
    def corr(self,target,window=0):
        if self.period != target.period:
            print(f"period mismatch. return")
            return
        if window == 0:
            output = self.df_feat.corrwith(target.df_feat,axis=0)
        else:
            output=self.df_feat.iloc[-30000:-1,[0]].rolling(window).corr(target.df_feat)
        return output
    def tran(self,period_):  #e.g. '5min'
        try:
            self.df_raw=sdp.tran_period(self.df_raw, period_)
            self.feat('pct_chg')
            self.df_feat= self.df_feat.dropna()
        except Exception as e:
            print(e)
    
    
    def lf(self):  #last feat
        return self.df_feat.dropna().iloc[-1,-1] if len(self.df_feat.dropna()) > 0 else None
    
    def lfwd(self):  #last feat with date
        df =self.df_feat.dropna().iloc[[-1],-1]
        return str(df.index[-1].date())+" | "+str(df.values[-1]) if len(self.df_feat.dropna()) > 0 else None
    
    def ols(self,target):
        
        df = pd.concat([self.df_feat,target.df_feat],axis=1)
        df.columns=[self.des,target.des]
        df=df.dropna()
        model = sm.OLS(df[self.des],df[target.des]).fit()
        
        return model.summary()
    
    
    
    def __sub__(self,target):
        o_raw= self.df_raw - target.df_raw
        o_feat = self.df_feat - target.df_feat
        v = c_vari()
        v.df_raw = o_raw
        v.df_feat = o_feat
        v.des = self.des + '-' + target.des
        v.code ='sub'
        return v
    
    def __add__(self,o):
        v = c_vari(self)
        v.df_raw= self.df_raw+o.df_raw
        v.feat('close')
        v.des = self.des + '+' + o.des
        v.code ='add'
        return v
    
    def __mul__(self,i):
        if isinstance(i,float) or isinstance(i,int):
            v = c_vari(self)
            v.df_raw= self.df_raw*i
            v.feat('close')
            v.des = self.des + ' * ' + str(i)
        elif isinstance(i,c_vari):
            v = c_vari(self)
            v.df_raw=self.df_raw*i.df_raw
            v.feat('close')
            v.des = self.des + ' * ' + i.des
        return v
    

    
    def __truediv__(self,i):
     if isinstance(i,float) or isinstance(i,int):
         v = c_vari(self)
         v.df_raw= self.df_raw/i
         v.feat('close')
         v.des = self.des + ' / ' + str(i)
     elif isinstance(i,c_vari):
         v = c_vari(self)
         #v.df_raw=self.df_raw.div(i.df_raw)
         v.df_raw=self.df_raw/i.df_raw
         v.feat('close')
         v.des = self.des + ' / ' + i.des
     return v
    
    # def __div__(self,i : float):
    #     v = c_vari(self)
    #     v.df_raw= self.df_raw / i
    #     v.feat('close')
    #     print('d')
    #     return v
    
    def __repr__(self):
        return f"c_vari(code={self.code},source={self.source},des={self.des},feat_des={self.feat_des},period={self.period},#row,last={[len(self.df_raw),self.df_raw.index[-1]] if len(self.df_raw)>0 else 0})"
    
    
    def ls(self):
        print([ m for m in dir(self) if not m.startswith('__')])
        return
    
    def rh(self,n=5):
        return self.df_raw.head(n)
    
    def rt(self,n=5):
        return self.df_raw.tail(n)
    
    def fh(self,n=5):
        return self.df_feat.head(n)
    
    def ft(self,n=5):
        return self.df_feat.tail(n)
    
    def plot(self):
        df_summary = self.df_feat.describe()
        ax.table(cellText=df_summary.values,
                 colWidths=[0,3]*len(df.columns),
                 rowLabels=df_summary.index,
                 colLabels=df_summary.columns,
                 loc='top')
        return
    def pvplot(self,i=5000):
        if i<self.df_raw.shape[0]:
            if self.df_raw.shape[1]>4:
                sdplot.ps0(self.df_raw.iloc[-i:-1,[3,4]])
            else:
                 sdplot.ps0(self.df_raw.iloc[-i:-1,[3]])
        return
    def pvplot1(self,i=5000):
        if i<self.df_raw.shape[0]:
            if self.df_raw.shape[1]>4:
                sdplot.ps1(self.df_raw.iloc[-i:-1,0:])
            else:
                sdplot.ps1(self.df_raw.iloc[-i:-1,0:4])
        
        return
if __name__ == "__main__":
    x = c_vari()
    x.load_csv("CNH_bdh")
    z= c_vari(v=x)
    y=sdp.period_performance(x.df_raw, 'D')