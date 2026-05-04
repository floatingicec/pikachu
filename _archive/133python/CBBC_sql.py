# -*- coding: utf-8 -*-%tim
"""
Spyder Editor

This is a temporary script file.
"""
#import blpapi
#from optparse import OptionParser
import datetime as dt
import time as tm
import numpy as np
import os
import requests as req
import urllib
import pandas as pd
import sqlalchemy as sql
import matplotlib.pyplot as plt
import email.encoders
from cfg_base import sql_string
import api_bloomberg as bw
from c_vari import c_vari
from cfg_base import sql_string, sql_maria

my_sql_string = sql_maria+'Cbbc'
my_sql_string1 = sql_string+'Cbbc'
#this function first capture the new list from hkex
#merge with existing database
#create a DF with 2 days of data
def distance(v):
    if v < 100:
        return "near"
    elif v < 200:
        return "far"
    return "vfar"

def make_pretty(styler):
    styler.set_caption("Hedge table")
    styler.format(distance)
    #styler.format_index(lambda v: v.strftime("%A"))
    styler.background_gradient(axis=None, vmin=1, vmax=5, cmap="YlGnBu")
    return styler


os.chdir('S:\\python')
#downlaod the file to the current working directory
link = "https://www.hkex.com.hk/eng/cbbc/search/cbbcFullList.csv"
filedata = urllib.request.urlopen(link)
datatowrite = filedata.read()

tic = tm.time()
with open(os.getcwd()+'\csv\cbbcFullList.csv', 'wb') as f:
    f.write(datatowrite)
toc = tm.time()
print ('time used csv update:  '+str(round((toc-tic),2))+'s')

df = pd.read_csv("csv\cbbcFullList.csv", header = 1 , sep = '\t' , index_col=False , encoding = "utf_16" ,thousands =',', engine = 'python')
dbname = 'HKEX_CSV_RAW'
engineR = sql.create_engine(sql_string+dbname)
td = str(dt.date.today())
df.to_sql(td,engineR,if_exists ='replace')

dfnew = df[df["UL"] == "HSI"]
dfnew= dfnew.drop(dfnew.columns[14:] ,axis=1)
#casting
dfnew[dfnew.columns[9:13]] = dfnew[dfnew.columns[9:13]].astype(np.int32)
dfnew[dfnew.columns[13]] = pd.to_numeric(dfnew[dfnew.columns[13]], errors='coerce')
dfnew = dfnew[dfnew[dfnew.columns[13]] > 1]

dfnew['Hedge']=(dfnew[dfnew.columns[12]]/dfnew[dfnew.columns[11]]*dfnew[dfnew.columns[13]]//5000).astype(float)

dfnew = dfnew.sort_values([df.columns[2],df.columns[10]], ascending =True)
dfnew["updated"]= np.datetime64(dt.date.today())

print('csv updated...reading from sql')
#sql
#engine = sql.create_engine('mysql+mysqldb://Cbbc:Admin!23456@nassgcy.synology.me:9000/Cbbc')
engine = sql.create_engine(my_sql_string1)
connection = engine.connect()

tic = tm.time()
dfold= pd.read_sql_table("CBBC",connection, index_col='index')
toc = tm.time()
print ('CBBC_sql - time used maria(read):  '+str(round((toc-tic),2))+'s')
#print(engine.table_names())

list_of_dates = list(dfold['updated'].unique())
list_of_dates.sort()
size_trim = len(list_of_dates) if len(list_of_dates) < 252 else 252
dfold=dfold[dfold['updated'].isin(list_of_dates[-size_trim:])]
dfcomb=pd.DataFrame(np.concatenate([dfold,dfnew]),columns=dfold.columns)

tic = tm.time()
dfcomb.drop_duplicates(inplace=True)
if (not dfcomb.equals(dfold)) and len(dfnew)>0:   #if new df 0, that probably is holiday
    print('database need updating')
    dfcomb.to_sql("CBBC",connection,if_exists='replace')
    toc = tm.time()
    print ('time used maria(write): '+str(round((toc-tic),2))+'s')
connection.close()
engine.dispose()


print('database operation ended')
#
#
import yfinance as yf
#from yahoo_finance import Share

y_hsi = yf.Ticker('^HSI')
#hsi = round(y_hsi.info['regularMarketPrice'])
hsi = round(y_hsi.history(period="1d").iloc[-1,3])

#hsi = bw.bdp("HIA Index","PX_LAST",[]).values.item(0,0)
#histogram
dfcomb['agglevel50'] = dfcomb['Call Level'].apply(lambda x: x//50*50)
table_bar : pd.DataFrame = dfcomb.pivot_table(values= ['Hedge'], index = ['agglevel50','updated'], aggfunc = np.sum, fill_value=0)

table_bar.reset_index(level=['updated'],drop=False,inplace=True)
table_bar = table_bar[(table_bar.index > hsi-1500) & (table_bar.index < hsi+1500)]
update_ins = list(table_bar.updated.unique())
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
5
dfp.plot.barh(width=1,figsize=(8,16)).get_figure().savefig('png/CBBC_sql.png',dpi=200)
#dfpt.plot.barh(y=['t-1','t'],width=40,figsize=(8,16),align='center').get_figure().savefig('png/CBBC_sql.png',dpi=200)
#to update mariadb.. cbbc/hedge_table
engine = sql.create_engine(my_sql_string1)
dfo_sql= pd.read_sql_table("hedge_table",engine, index_col='index')
dfn_sql = dfcomb.pivot_table(values=["Hedge"],index=["Call Level","updated"],aggfunc=np.sum,fill_value = 0)
dfn_sql = dfn_sql.reset_index()
dfn_sqlc = pd.concat([dfo_sql,dfn_sql])
dfn_sqlc.drop_duplicates(inplace=True)
dfn_sqlc.to_sql('hedge_table',engine, if_exists='replace')

#plot png of latest hedge table

table_near = dfcomb[(dfcomb["Call Level"] > hsi-2300) & (dfcomb["Call Level"] < hsi+2300) & (dfcomb.updated == update_ins[0])]
table_n_piv = table_near.pivot_table(values=["Hedge"],index=["Call Level"],aggfunc=np.sum, fill_value=0)
#table_n_piv.style.background_gradient(subset='Hedge')
def color_red(v, color='red'):
    return f"color: {color};"
#table_n_piv.style.applymap('color:red', subset=['index'])
table_n_piv.style.applymap(color_red, subset=['Hedge'])


ax = plt.subplot(111,frame_on=True)
ax.xaxis.set_visible(False)
ax.yaxis.set_visible(False)
plt.gcf().set_size_inches(4,4)

pd.plotting.table(ax,table_n_piv)
plt.savefig('png\CBBC_sql_S.png',facecolor=plt.gcf().get_facecolor(),edgecolor='none',dpi = 100,bbox_inches='tight')

#number of hsi futures equiv getting killed

from s_sql import sql_tbl

hsi = c_vari("HSI Index",days1=10)
htable = sql_tbl(read_=True,dbname_="Cbbc",tbname_='hedge_table')

dfm = pd.merge(htable,hsi.df_raw,how='outer',left_on='updated',right_on='datetime')
qstr = "(`Call Level` < `high_price`) and (`Call Level` > `low_price`)"
p=dfm.query(qstr)
res = pd.pivot_table(p,values='Hedge',index='updated',aggfunc='sum')
