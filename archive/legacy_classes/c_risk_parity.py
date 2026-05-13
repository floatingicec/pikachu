import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import seaborn as sns
sns.set()
from p_risk_parity import risk_parity, c_core, maxdrawdown
pd.set_option('display.max_rows', None)
pd.set_option('display.max_columns', None)

#通过脚本获取数据
core = c_core()  # 实例化该类  Update_method="Incremental_Updates"
analysis_set, source = core.data_collect() #获取数据，无论X 或者 Y
analysis_set.iloc[:, 1:] = analysis_set.iloc[:, 1:].pct_change() + 1
analysis_set = analysis_set.dropna()
analysis_set['datetime'] = pd.to_datetime(analysis_set['datetime'])
analysis_set = analysis_set.set_index('datetime')
#
# #三资产风险平价，每个季度换仓
RP = risk_parity(analysis_set, False)
analysis_set['risk_parity'] = RP['risk_parity']
analysis_set = analysis_set.dropna()
# #计算指标
result_plt_set = analysis_set
result = dict()
result['std_year'] = result_plt_set.std() * (250 ** (1/2))
result['corr'] = result_plt_set.corr()
result_plt_set = result_plt_set.cumprod()
result['return_year'] = ((result_plt_set.iloc[-1, :]) ** (1/len(result_plt_set))) ** 240 - 1
result['sharp_ratio'] = result['return_year'] / result['std_year']
max_draw = pd.Series()
for asset in result_plt_set.columns:
    max_draw[asset] = maxdrawdown(result_plt_set[asset])
result['max_draw'] = max_draw
result['calmar_ratio'] = result['return_year']/result['max_draw']
#绘图
result_plt_set.plot()
