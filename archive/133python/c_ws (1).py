# -*- coding: utf-8 -*-
"""
Created on Mon Aug 28 23:50:36 2023

@author: carso
"""

import pandas as pd
import numpy as np
import re
import gc
from s_data_prep import s_data_prep as sdp
from c_vari import c_vari
from s_data_analysis import s_data_analysis as sda
from s_data_load import s_data_load as sdl
from s_data_plot import s_data_plot as sdplot
import copy
import matplotlib.pyplot as plt
import api_bloomberg as bw

class c_ws: 
    
    def __init__(self):

        self.tickers=["CNH Curncy",".SCNBA Index",".SCSBA Index","CNRR007 Index","HIA Index"]
        self.dec=[4,0,0,2,0]
        self.fields=[["close"],["EMA",10],["EMA",22],["EMA",252],['mtdsum'],['ytdsum']]
        
        self.strfields = ["".join(map(str,x)) for x in self.fields]
        self.decdict= dict(zip(self.tickers,self.dec))
        self.name="chinaws"
        self.fieldalias={"".join(map(str,x)):x for x in self.fields}
        self.sheet=pd.DataFrame(columns=self.strfields) #df for holding the data
        self.ressheet=pd.DataFrame() #df for the display/results
        
    def ref(self,upload=False,days=0):  #days limit the number of days to retrieve
        self.strfields = ["".join(map(str,x)) for x in self.fields]
        if len(self.dec)<len(self.tickers):
            self.dec.extend(self.dec[-1:]*(len(self.tickers)-len(self.dec)))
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
            
    
        
        
            
            
    def res(self):
        self.ressheet = self.sheet.applymap(lambda x: float(x.lf()) if isinstance(x,c_vari) else float(x), na_action="ignore")
        #format the decimals
        for r in self.tickers:
            self.ressheet.loc[r]=self.ressheet.loc[r].map(("{:,."+str(self.decdict[r])+"f}").format)
        
        return self.ressheet
    
    def reswd(self):
        self.ressheet= self.sheet.applymap(lambda x: x.lfwd() if instance(x,c_vari) else x ,na_action="ignore")
        #format the decimals
        for r in self.tickers:
            self.ressheet.loc[r]=self.ressheet.loc[r].map(("{:,."+str(self.decdict[r])+"f}").format)
        
        return self.ressheet
    
    
    def addtic(self,add):
        
        if type(add)==list:
            self.tickers.extend(add)
            self.tickers=list(set(self.tickers))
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
        plt.savefig(f'png\{self.name}.png',dpi = 200,bbox_inches='tight')
    
    def __repr__(self):
        return f"ws name:{self.name}"


china=c_ws()
china.tickers=["CNH Curncy",".SCNBA Index",".SCSBA Index","CNRR007 Index","HIA Index","FCCNYFIX Index","CNYMUSD Index"]
china.dec=[4,0,0,2,0,4,4]
china.ref()
china.res()
china.png()

sheet2 = c_ws()

sheet2.tickers = ["EFBF3M Index","HIHD03M Index"]
sheet2.dec=[2]*len(sheet2.tickers)
sheet2.decdict= dict(zip(sheet2.tickers,sheet2.dec))
sheet2.name = "hks"
sheet2.fields=[]
sheet2.addfld(['close'])
sheet2.ref()
sheet2.res()
sheet2.png()



sh_us=  c_ws()
sh_us.tickers=["FFM4FFM5 COMB Comdty","FFM4FFZ4 COMB Comdty","FFZ4FFM5 COMB Comdty",".US25 Index","SD0490FS 3Y2Y BLC Curncy","SD0490FS 5Y5Y BLC Curncy","GDGCAFJP Index","GDGCAKRA Index"]
sh_us.dec=[2,2,2,2,2,2,2,2]
sh_us.decdict= dict(zip(sh_us.tickers,sh_us.dec))
sh_us.name="USA"
sh_us.fields=[]
sh_us.addfld(['close'])
sh_us.ref()
sh_us.res()
sh_us.png()


bond_fut= c_ws()
bond_fut.name="bond_futures"
bond_fut.tickers=["TFS1 Comdty","TFC1 Comdty","TFT1 Comdty","TU1 Comdty","FV1 Comdty","TY1 Comdty","UXY1 Comdty","WN1 Comdty","RX1 Comdty"]
bond_fut.dec= [2,2,2,2,2,2,2,2,2]
bond_fut.fields=[["close"],["FUT_IMPLIED_REPO_RT"],["FUT_CTD_NET_BASIS"],["CTD_FORWARD_YTM_LAST"]]
bond_fut.ref(days=5)
bond_fut.res()
bond_fut.png()


onvol= c_ws()
onvol.name = "onvol"
onvol.tickers=["EURUSDVON Curncy","GBPUSDVON Curncy","USDJPYVON Curncy","USDCHFVON Curncy","AUDUSDVON Curncy","NZDUSDVON Curncy","USDCNHVON Curncy","USDKRWVON Curncy","USDSGDVON Curncy","USDINRVON Curncy","XAUUSDVON Curncy"]
onvol.dec= [2,2,2,2,2,2,2,2,2,2]
onvol.fields = [["close"]]
onvol.ref(upload=True)
onvol.res()
onvol.ressheet["imp_move"] = onvol.ressheet["close"].astype(float)/24
onvol.ressheet["imp_move"]= onvol.ressheet["imp_move"].map(("{:,.2f}").format)
loffx = onvol.ressheet.index.to_series().apply(lambda x: x[0:6]+ x[-7:]).values
fx_rates = bw.bdp(list(loffx),'px_last').T[list(loffx)].T

onvol.ressheet['fx1'] = (fx_rates.iloc[:,0].to_list()*((onvol.ressheet["imp_move"].astype(float)/-200)+1)).map(("{:,.4f}").format)
onvol.ressheet['fx2'] = (fx_rates.iloc[:,0].to_list()*(1+onvol.ressheet["imp_move"].astype(float)/200)).map(("{:,.4f}").format)
onvol.png()


last6 = c_ws()
last6.name='cpi_last6'
last6.tickers=[]
last6.addtic('PCE CMOM Index')
last6.addtic(['ECCPEMUM Index','GRCP2HMM Index','UKRPCJMR Index','TDMIMOM Index','KOCPIMOM Index','SICPIMOM Index'])
last6.fields=[['close']]
last6.dec=[4]
last6.ref()
last6.sheet['last6A'] = last6.sheet['close'].apply(lambda x: 100*(np.power(np.prod(x.df_raw.iloc[-6:]/100+1),2)-1))
last6.res()
last6.png()