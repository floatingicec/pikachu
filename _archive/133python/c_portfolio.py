import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import seaborn as sns
sns.set()
from datetime import datetime
from c_ana import c_core
from cfg_base import last_month_trading_day_df
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)

def maxdrawdown(return_list):
    """最大回撤率计算函数"""
    maxac=np.zeros(len(return_list))
    b=return_list[0]
    for i in range(0,len(return_list)): #遍历数组，当其后一项大于前一项时，赋值给b
        if return_list[i]>b:
            b=return_list[i]
        maxac[i]=b
    i=np.argmax((maxac-return_list)/maxac) #结束位置
    if i == 0:
        return 0
    j = np.argmax(return_list[:i])  # 开始位置
    return (return_list[j] - return_list[i]) / (return_list[j])


#通过脚本获取数据
# core = c_core()  # 实例化该类  Update_method="Incremental_Updates"
# analysis_set, source = core.data_collect()

REITS = pd.read_csv('REITs.csv')
bond = pd.read_csv('LBUSTRUU.csv')
analysis_set = pd.merge(REITS, bond, on='datetime', how='inner')

analysis_set.columns = ["datetime", "sp500", "bond_index"]
analysis_set['datetime'] = pd.to_datetime(analysis_set['datetime'], format="%Y-%m-%d %H:%M:%S")
last_month_trading_day_df.columns = ['datetime']
last_month_trading_day_df['risk_parity'] = 1

#构建40/60
analysis_set.iloc[:, 1:] = analysis_set.iloc[:, 1:].pct_change() + 1
analysis_set = analysis_set.dropna()
analysis_set ['40/60'] = 0.4 * analysis_set['sp500'] + 0.6 * analysis_set['bond_index']

#每个季度轮动
val_bond = analysis_set['bond_index'].rolling(240).std()
val_sp = analysis_set['sp500'].rolling(240).std()
analysis_set['weight_bond'] = (1/val_bond)/((1/val_bond)+(1/val_sp))
analysis_set['weight_sp'] = (1/val_sp)/((1/val_bond)+(1/val_sp))
analysis_set = analysis_set.dropna()
analysis_set = pd.merge(analysis_set, last_month_trading_day_df, on='datetime', how='left')
analysis_set.iloc[0, -1] = 1
analysis_set['weight_bond'] = analysis_set['weight_bond'] * analysis_set['risk_parity']
analysis_set['weight_sp'] = analysis_set['weight_sp'] * analysis_set['risk_parity']


#
analysis_set_sub = analysis_set.loc[:, ['datetime', 'weight_bond', 'weight_sp', 'risk_parity']].dropna()
analysis_set_sub['weight_bond'] = (1/3) * analysis_set_sub['weight_bond'] + (
        1/3) * analysis_set_sub['weight_bond'].shift(1) + (1/6) * analysis_set_sub['weight_bond'].shift(2) + (
        1/6) * analysis_set_sub['weight_bond'].shift(3)
analysis_set_sub['weight_sp'] = (1/3) * analysis_set_sub['weight_sp'] + (
        1/3) * analysis_set_sub['weight_sp'].shift(1) + (1/6) * analysis_set_sub['weight_sp'].shift(2) + (
        1/6) * analysis_set_sub['weight_sp'].shift(3)
analysis_set['weight_bond_mva'] = analysis_set_sub['weight_bond']
analysis_set['weight_sp_mva'] = analysis_set_sub['weight_sp']

analysis_set = analysis_set.fillna(method='pad')
analysis_set['risk_parity'] = analysis_set['weight_bond'] * analysis_set['bond_index'] + analysis_set['weight_sp'] * analysis_set['sp500']
analysis_set['risk_parity_mva'] = analysis_set['weight_bond_mva'] * analysis_set['bond_index'] + analysis_set['weight_sp_mva'] * analysis_set['sp500']
analysis_set = analysis_set.dropna()
#计算累乘并绘图
plt_set = analysis_set.loc[:, ['datetime', 'bond_index', 'sp500', '40/60', 'risk_parity', 'risk_parity_mva']]
plt_set = plt_set.set_index('datetime')
std_year = plt_set.std() * (250 ** (1/2))
corr = plt_set.corr()
plt_set = plt_set.cumprod()


plt_set.loc[:, ['risk_parity', 'risk_parity_mva']].plot()
# 计算指标
return_year = ((plt_set.iloc[-1, :]) ** (1/len(plt_set))) ** 240 - 1
sharp_ratio = return_year / std_year
max_draw = pd.Series()
for asset in plt_set.columns:
    max_draw[asset] = maxdrawdown(plt_set[asset])
calmar_ratio = return_year/max_draw

plt_set.columns = ["bond_index", "RITEs", "40/60", "risk_parity", "risk_parity_mva"]
plt_set.plot()