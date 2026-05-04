import pandas as pd
pd.set_option('display.max_rows', None)
import numpy as np
import seaborn as sns
sns.set()
from datetime import datetime
from c_ana import c_core
import matplotlib.pyplot as plt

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

def calculate_cov_matrix(df):
    """计算协方差矩阵"""
    df = df/df.iloc[0]*100 # 统一缩放到100为基点
    returns_df = (df-df.shift(1))/df.shift(1) # 简单收益率
    # returns_df = np.log(df/df.shift(1)) # 对数收益率
    returns_df.dropna(axis='index', inplace=True) # 删除空数据
    one_cov_matrix = returns_df.cov()*240
    return np.matrix(one_cov_matrix)

def get_train_set(change_time,df):
    """返回训练样本数据"""
# change_time: 调仓时间
    df = df.loc[df.index<change_time]
    df = df.iloc[-240:] #每个调仓前240个交易日
    return df

# 标准风险平价下的风险贡献
def calculate_risk_contribution(weight,one_cov_matrix):
    weight=np.matrix(weight)
    sigma=np.sqrt(weight*one_cov_matrix*weight.T)
    # 边际风险贡献 Marginal Risk Contribution (MRC)
    MRC=one_cov_matrix*weight.T/sigma
    # 风险贡献 Risk Contribution (RC)
    RC=np.multiply(MRC,weight.T)
    return RC

import scipy.optimize as sco
import scipy.interpolate as sci

# 定义优化问题的目标函数，即最小化资产之间的风险贡献差
def naive_risk_parity(weight,parameters):
    # weight: 待求解的资产权重,
    # parameters: 参数列表
    # parameters[0]: 协方差矩阵
    # parameters[1]: 风险平价下的目标风险贡献度向量

    one_cov_matrix=parameters[0]
    RC_target_ratio=parameters[1]
    # RC_target为风险平价下的目标风险贡献，一旦参数传递以后，RC_target就是一个常数，不随迭代而改变
    sigma_portfolio=np.sqrt(weight*one_cov_matrix*np.matrix(weight).T) # 组合波动率
    RC_target=np.asmatrix(np.multiply(sigma_portfolio,RC_target_ratio))    # 目标风险贡献
    # RC_real是 每次迭代以后最新的真实风险贡献，随迭代而改变
    RC_real=calculate_risk_contribution(weight,one_cov_matrix)
    sum_squared_error= sum(np.square(RC_real-RC_target.T))[0,0]
    return sum_squared_error


# 根据资产预期目标风险贡献度来计算各资产的权重
def calculate_portfolio_weight(one_cov_matrix,risk_budget_objective,num):
    '''
    约束条件的类型只有'eq'和'ineq'两种
    eq表示约束方程的返回结果为0
    ineq表示约束方程的返回结果为非负数
    '''
    x0 = np.array([1.0 / num for _ in range(num)]) # 初始资产权重
    bounds = tuple((0, 1) for _ in range(num))     # 取值范围(0,1)

    cons_1 = ({'type': 'eq', 'fun': lambda x: sum(x) - 1},)   #权重和为1
    RC_set_ratio = np.array([1.0 / num for _ in range(num)])   #风险平价下每个资产的目标风险贡献度相等
    optv = sco.minimize(risk_budget_objective, x0, args=[one_cov_matrix,RC_set_ratio], method='SLSQP', bounds=bounds, constraints=cons_1)
    return optv.x

def calculate_half_cov_matrix(train_set):
#计算半衰协方差矩阵
    train_subset = train_set.iloc[0:60]
    cov_matrix = calculate_cov_matrix(train_subset)*(1/6)
    for i in range(1,4):
        train_subset = train_set.iloc[i*60:(i+1)*60]
        sub_cov_matrix = calculate_cov_matrix(train_subset)
        if i==1:
            sub_cov_matrix = sub_cov_matrix*(1/6)
        if i==2:
            sub_cov_matrix = sub_cov_matrix*(1/3)
        else:
            sub_cov_matrix = sub_cov_matrix*(1/3)
        cov_matrix = cov_matrix+sub_cov_matrix
    return cov_matrix


# 基于主成分分析的风险平价下的风险贡献
def calculate_risk_contribution_pca(weight,one_cov_matrix):
    weight=np.matrix(weight)
    sigma=np.sqrt(weight*one_cov_matrix*weight.T)
    # 奇异值分解，其中uv=I ,u,v是特征向量矩阵，是正交阵，d是对角矩阵，对角元素是特征值，tr(d)=tr(one_cov_matrix)
    u,d,v = np.linalg.svd(one_cov_matrix)
    a = v*weight.T
    b=v*(one_cov_matrix*weight.T)
    # 风险贡献 Risk Contribution (RC)
    RC=np.multiply(a,b)
    RC=RC/sigma
    return RC

# 定义优化问题的目标函数，即最小化资产之间的风险贡献差
def pca_risk_parity(weight,parameters):
    # weight: 待求解的资产权重,
    # parameters: 参数列表
    # parameters[0]: 协方差矩阵
    # parameters[1]: 风险平价下的目标风险贡献度向量

    one_cov_matrix=parameters[0]
    RC_target_ratio=parameters[1]
    # RC_target为风险平价下的目标风险贡献，一旦参数传递以后，RC_target就是一个常数，不随迭代而改变
    sigma_portfolio=np.sqrt(weight*one_cov_matrix*np.matrix(weight).T) # 组合波动率
    RC_target=np.asmatrix(np.multiply(sigma_portfolio,RC_target_ratio))    # 目标风险贡献
    # RC_real是 每次迭代以后最新的真实风险贡献，随迭代而改变
    RC_real=calculate_risk_contribution_pca(weight,one_cov_matrix)
    sum_squared_error= sum(np.square(RC_real-RC_target.T))[0,0]
    return sum_squared_error


# 定义优化问题的目标函数，即最小化资产之间的风险贡献差
def lasso_risk_parity(weight,parameters):
    # weight: 待求解的资产权重,
    # parameters: 参数列表
    # parameters[0]: 协方差矩阵
    # parameters[1]: 风险平价下的目标风险贡献度向量

    one_cov_matrix=parameters[0]
    RC_target_ratio=parameters[1]
    # RC_target为风险平价下的目标风险贡献，一旦参数传递以后，RC_target就是一个常数，不随迭代而改变
    sigma_portfolio=np.sqrt(weight*one_cov_matrix*np.matrix(weight).T) # 组合波动率
    RC_target=np.asmatrix(np.multiply(sigma_portfolio,RC_target_ratio))    # 目标风险贡献
    # RC_real是 每次迭代以后最新的真实风险贡献，随迭代而改变
    RC_real=calculate_risk_contribution(weight,one_cov_matrix)
    sum_squared_error= sum(np.square(RC_real-RC_target.T)+np.fabs(weight)*5)[0,0]
    return sum_squared_error

def get_weight_matrix(df, method=None, half=False):
    """返回资产权重矩阵"""
    period_type = 'Q'
    df_weight = df.resample(period_type).last()
    df_weight = df_weight[df_weight.index >= '2008-12-31']
    # df = df.loc[df.index>df_weight.index[0]]

    for i in range(4, len(df_weight.index)):
        change_time = df_weight.index[i]

        # next_change_time = df_weight.index[i+1]
        train_set = get_train_set(change_time, df)
        # 是否使用半衰协方差矩阵
        if half == True:
            one_cov_matrix = calculate_half_cov_matrix(train_set)
        else:
            one_cov_matrix = calculate_cov_matrix(train_set)
        # 是否使用主成分分析
        if method == 'pca':
            df_weight.iloc[i] = calculate_portfolio_weight(one_cov_matrix, pca_risk_parity, len(df.columns))
        elif method == 'lasso':
            df_weight.iloc[i] = calculate_portfolio_weight(one_cov_matrix, lasso_risk_parity, len(df.columns))
        else:
            df_weight.iloc[i] = calculate_portfolio_weight(one_cov_matrix, naive_risk_parity, len(df.columns))
    return df_weight.iloc[4:, :]


def risk_parity(analysis_set, MVA):
    if MVA is True:
        df_weight_rp = get_weight_matrix(analysis_set, method='pca', half=True)
    else:
        df_weight_rp = get_weight_matrix(analysis_set, method='pca')
    #plt.style.context('Solarize_Light2')
    for i in range(df_weight_rp.shape[0]):
        df_weight_rp.iloc[i] = df_weight_rp.iloc[i]/df_weight_rp.iloc[i].sum()
    labels = df_weight_rp.columns.to_list()
    fig, ax = plt.subplots(figsize=(10,5))
    plt.title("RP weight")
    plt.yticks(np.arange(0, 1, step=0.2))
    ax.stackplot(df_weight_rp.index, df_weight_rp.T,baseline='zero',labels=labels)
    ax.legend(loc='upper left')
    plt.show()
    analysis_set_mer = pd.concat([analysis_set, df_weight_rp], axis=1)
    analysis_set_mer = analysis_set_mer.fillna(method='pad').dropna()
    analysis_set['risk_parity'] = (analysis_set_mer.iloc[:, :len(analysis_set.columns)] * analysis_set_mer.iloc[:, len(analysis_set.columns):]).sum(axis = 1)
    return analysis_set
