# -*- coding: utf-8 -*-%tim
"""
Spyder Editor

This is a temporary script file.
"""
#import blpapi
#from optparse import OptionParser
import datetime as dt
import time as tm
import logging
import numpy as np
import os
import requests as req
import urllib
import pandas as pd
import sqlalchemy as sql
import matplotlib.pyplot as plt
import email.encoders

logger = logging.getLogger(__name__)
from src.pricing.ql_opt import ql_opt as qo

#this function first capture the new list from hkex
#merge with existing database
#create a DF with 2 days of data


#downlaod the file to the current working directory
link = "https://www.hkex.com.hk/eng/dwrc/search/dwFullList.csv"
filedata = urllib.request.urlopen(link)
datatowrite = filedata.read()

tic = tm.time()
with open(os.getcwd()+r'\csv\dwFullList.csv', 'wb') as f:
    f.write(datatowrite)
toc = tm.time()
logger.info(f'time used csv update:  {str(round((toc-tic),2))}s')

df = pd.read_csv(r"csv\dwFullList.csv", header = 1 , sep = '\t' , index_col=False , encoding = "utf_16" ,thousands =',', engine = 'python')
dfnew = df[df["UL"] == "HSI"]
dfnew= dfnew.drop(dfnew.columns[14:] ,axis=1)

dfnew= dfnew.drop(dfnew.columns[[4,7]] ,axis=1)
dfnew['gamma']=dfnew.apply(lambda x : qo.van_opt(25000,x['Strike'],x['Maturity'],dt.datetime.today(),x['Call/Put'],0.0008,x['IV. (%)']/100).gamma(),axis=1)


#casting
dfnew[dfnew.columns[6:9]] = dfnew[dfnew.columns[6:9]].astype(np.int32)
dfnew[dfnew.columns[11]] = pd.to_numeric(dfnew[dfnew.columns[11]], errors='coerce')
dfnew[dfnew.columns[9]] = pd.to_numeric(dfnew[dfnew.columns[9]], errors='coerce')
dfnew = dfnew[dfnew[dfnew.columns[9]] > 1]



dfnew = dfnew.sort_values([df.columns[2],df.columns[10]], ascending =True)
dfnew["updated"]= np.datetime64(dt.date.today())

logger.info('csv updated...reading from sql')
#sql
cbbc_user = os.getenv("CBBC_USER", "")
cbbc_password = os.getenv("CBBC_PASSWORD", "")
cbbc_host = os.getenv("CBBC_HOST", "localhost")
cbbc_port = os.getenv("CBBC_PORT", "9000")
engine = sql.create_engine(f"mysql+mysqldb://{cbbc_user}:{cbbc_password}@{cbbc_host}:{cbbc_port}/DW")
connection = engine.connect()

tic = tm.time()
dfold= pd.read_sql_table("dw",connection, index_col='index')
toc = tm.time()
logger.info(f'warrant_sql - time used maria(read):  {str(round((toc-tic),2))}s')
#print(engine.table_names())

list_of_dates = dfold['updated'].unique()
list_of_dates.sort()
size_trim = len(list_of_dates) if len(list_of_dates) < 252 else 252
dfold=dfold[dfold['updated'].isin(list_of_dates[-size_trim:])]
dfcomb=dfold.append(dfnew)

tic = tm.time()
dfcomb.drop_duplicates(inplace=True)
if (not dfcomb.equals(dfold)) and len(dfnew)>0:
        logger.info('database need updating')
        dfcomb.to_sql("DW",connection,if_exists='replace')
        toc = tm.time()
        logger.info(f'time used maria(write): {str(round((toc-tic),2))}s')
connection.close()
engine.dispose()


logger.info('database operation ended')
#

from src.data import dao, unified_dao
hsi = bw.bdp("HSI Index","PX_LAST",[]).values.item(0,0)
#histogram
dfcomb['agglevel50'] = dfcomb['Call Level'].apply(lambda x: x//50*50)
table_bar : pd.DataFrame = dfcomb.pivot_table(values= ['Hedge'], index = ['agglevel50','updated'], aggfunc = np.sum, fill_value=0)

table_bar.reset_index(level=['updated'],drop=False,inplace=True)
table_bar = table_bar[(table_bar.index > hsi-1500) & (table_bar.index < hsi+1500)]
update_ins = table_bar.updated.unique()
update_ins.sort()
update_ins=update_ins[::-1]

#fill n the index holes
ind = table_bar.index.values
re_ind = np.arange(ind.min(),ind.max(),50)
nulldf= pd.DataFrame(data={},index=re_ind)
nulldf.index.rename('agglevel50',inplace=True)
#table_bar=pd.merge(table_bar,nulldf, on="agglevel50")


#pypplot
cur_t = 0
cur_tbl = []
#np.arange(len(update_ins))
for ct in np.arange(0,len(update_ins)-1 if len(update_ins)-1 <3 else 3): #only show 2
    cur_t=update_ins[ct]
    cur_tbl.append(table_bar[table_bar['updated']==cur_t])
    cur_tbl[ct]=pd.merge(cur_tbl[ct],nulldf,on='agglevel50',how='outer').drop(['updated'],axis=1).sort_index()
    

# =============================================================================
# plt.style.use('default')
# plt.figure(figsize=(8,14)).suptitle("CBBC Barrier_SQL " + dt.date.today().strftime("%B-%d"))
# plt.grid(True, linestyle='--', which='major',color='grey', alpha=.30)
# re_ind = np.arange(cur_tbl[0].index.min(),cur_tbl[0].index.max(),50)
# 
# for i in np.arange(len(cur_tbl)):
#     plt.barh(np.arange(len(cur_tbl[i].index)),cur_tbl[i]['Hedge'])
# #fig1 = plt.barh(cur_table1.index.astype(str),cur_table1['Hedge'],color='teal')
# plt.yticks(np.arange(len(cur_tbl[0].index)),cur_tbl[0].index,fontsize=12)
# plt.ylabel("Call level",fontsize=10)
# plt.xlabel("#HSI future contracts",fontsize=10)
# plt.gcf().savefig("png/CBBC_sql.png", dpi = 200)
# 
# =============================================================================
if cur_tbl ==[]:
    dfp=table_bar.iloc[:,1]
else:
    dfp=pd.concat(cur_tbl,axis=1)
    dfp.columns= np.arange(len(cur_tbl)).astype(str)

dfp.plot.barh(width=1,figsize=(8,16)).get_figure().savefig('png/CBBC_sql.png',dpi=200)
#dfpt.plot.barh(y=['t-1','t'],width=40,figsize=(8,16),align='center').get_figure().savefig('png/CBBC_sql.png',dpi=200)

table_near = dfcomb[(dfcomb["Call Level"] > hsi-1100) & (dfcomb["Call Level"] < hsi+1000) & (dfcomb.updated == update_ins[0])]
table_n_piv = table_near.pivot_table(values=["Hedge"],index=["Call Level"],aggfunc=np.sum, fill_value=0)
ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
plt.gcf().set_size_inches(4,4)
pd.plotting.table(ax,table_n_piv)
plt.savefig(r'png\CBBC_sql_S.png',dpi = 100,bbox_inches='tight')

