
import pandas as pd
from datetime import datetime
import os
from sqlalchemy import create_engine, VARCHAR, TIMESTAMP
import pandas as pd
import warnings
warnings.filterwarnings('ignore')
import pandas as pd
import numpy as np
from statsmodels.formula.api import ols
from statsmodels.stats.anova import anova_lm
from datetime import datetime, timedelta
import math
import matplotlib.dates as mdates
import matplotlib.ticker as mticker
from matplotlib.ticker import FuncFormatter, MultipleLocator
from src.core.cfg_base import global_index, sql_string
import scipy.stats as sci
from scipy import stats
import seaborn as sns
import math
np.set_printoptions(threshold=np.inf)
import logging

logger = logging.getLogger(__name__)


#import dash
#import dash_html_components as html
#import dash_core_components as dcc
import plotly.graph_objects as go
import plotly.express as px
#from dash.dependencies import Input, Output  


from plotly.offline import plot



def to_percent(temp, position):
  return '%1.0f'%(100*temp) + '%'  #设定绘制格式

def to_int(temp, position):
  return '%1d'%(temp)   #设定绘制格式




def pearson(x, y):
    """
    1.2:linear_analysis 函数线性回归系数
    """
    return stats.pearsonr(x, y)

class s_data_plot:

    def __init__(self):
        """
        中层板块3：绘图板块
        """
    @staticmethod
    def multi_lineplt(show_df, title, duration):
        """
        多线段图
        """
        if show_df is None:
            pass
        else:
            show_df = show_df -1
            sns.boxplot(data=show_df.T) #绘图函数  x='index', y='Cumulative Return',
            plt.title(title[0])
            plt.xlabel(title[1])  #X轴坐标
            plt.ylabel(title[2])  #Y轴坐标
            plt.gca().xaxis.set_major_formatter(FuncFormatter(to_int))  #将X轴变为整数形式
            plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))  #将X轴变为整数形式
            plt.show()

    @staticmethod
    def joinplt(analysis_set, X, X_number, Y, Y_number):
        """
        线性回归图
        """
        g = sns.jointplot(X["name"][X_number] + "_" + X["factor"][X_number]+"_"+X["index"][0], Y["name"][Y_number] + "_" + Y["factor"][Y_number]+"_"+Y["index"][0], data=analysis_set, kind='reg')
        g.annotate(pearson, template='slope: {val:.2f}\np: {p:.3f}')
        plt.xlabel('%s Linear regression with %s days ago %s_%s' % (Y["name"][Y_number], X["delay_time"][X_number], X["name"][X_number], X["factor"][X_number]))
        if Y["factor"][Y_number] == "factor":
            plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        if X["factor"][X_number] == "factor":
            plt.gca().xaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.ylabel(Y["name"][Y_number] + "_" + Y["factor"][Y_number])
        plt.show()


    @staticmethod
    def pairplot(analysis_set_sub):
        """
        lead_lag分析图
        """
        analysis_set_plt = analysis_set_sub.set_index('time')
        # plt.title('lead_lag_analysis_%s_delay_%s' % (Y["name"][Y_number], X["name"][X_number]))  #绘图标题
        ax = sns.pairplot(data=analysis_set_plt, kind="reg")
        plt.show()

    @staticmethod
    def lineplt(analysis_set_plt):
        """
        多线段图
        """
        ax = sns.lineplot(data=analysis_set_plt)
        plt.xlabel('Time')
        plt.ylabel('Cumulative Return')
        plt.legend()
        plt.show()

    @staticmethod
    def intra_plot(f_input: str = 'csv/CNH_bdbar.csv', f_output='png/CNH.png', freq: int = 4, sep_vol_chart=False, tighten=True):
        """
        Ported from intra_plot.py
        Intraday plot of price and volume.
        """
        data = pd.read_csv(f_input)
        time_ = data['datetime']
        close_ = data['close_price']
        volume_ = data['volumee']
        dt_time_ = pd.to_datetime(time_)
        dt_timespan = dt_time_.max() - dt_time_.min()
        dt_ts_day = dt_timespan / timedelta(days=1)
        dt_ts_4h = dt_timespan / timedelta(hours=freq)
        fig = plt.figure(figsize=(10, 5))
        
        nrow = int(len(dt_time_) * 3 / dt_ts_day)
        data = data.iloc[-nrow+1:-1, :]
        dt_time_ = pd.to_datetime(data['datetime'])
        close_ = data['close_price']
        volume_ = data['volumee']

        if sep_vol_chart:
            fig.suptitle('Intraday charts (time by default 5 minutes)')
            it_ = enumerate(dt_time_)
            lb_all = [y for y, val in enumerate(dt_time_) if val.minute == 0 and val.hour % freq == 0]
            lb_total = [l for l in dt_time_ if l.hour % freq == 0 and l.minute == 0]
            
            axv = plt.subplot2grid((5, 3), (3, 0), rowspan=2, colspan=3)
            axv.bar(np.arange(len(dt_time_)), volume_.values)
            axv.set_xlabel("Time (label : " + str(freq) + " hours)")
            axv.set_ylabel("Turnover")
            axv.tick_params(axis='both', length=3, labelsize=10)
            axv.set_xticks(lb_all)
            axv.set_xticklabels([l.strftime('%b-%d %Hh') for l in lb_total], rotation=90)
            
            axt = plt.subplot2grid((5, 3), (0, 0), rowspan=3, colspan=3)
            axt.plot(dt_time_, close_)
            axt.get_xaxis().set_visible(False)
            axt.set_ylabel('Price')
            axt.get_yaxis().set_major_formatter(mticker.StrMethodFormatter("{x:.4f}"))
            axt.grid(True)
        else:
            fig.suptitle('Intraday price and volume plot')
            ax = plt.subplot2grid((1, 1), (0, 0), rowspan=1, colspan=1)
            ax.plot(dt_time_.values, close_.values, color='teal', linewidth=2.5)
            plt.xlabel("Time (Default label : " + str(freq) + " hours)")
            plt.ylabel("Price")
            ax.get_yaxis().set_major_formatter(mticker.StrMethodFormatter("{x:.4f}"))
            axv = ax.twinx()
            axv.fill_between(dt_time_.values, 0, volume_.values, alpha=0.5)
            if dt_ts_4h >= 7:
                ax.get_xaxis().set_major_locator(mdates.HourLocator(interval=max(1, int(dt_ts_4h / 20 * freq))))
            else:
                ax.get_xaxis().set_major_locator(mdates.HourLocator(interval=freq))
            ax.get_xaxis().set_major_formatter(mdates.DateFormatter('%b-%d %Hh'))
            ax.tick_params(axis='x', labelrotation=90)
            plt.ylim(0, volume_.max() * 1.2)
            plt.ylabel("Turnover")
            axv.grid(False)

        plt.style.use('seaborn')
        if tighten: plt.gcf().tight_layout()
        if f_output: plt.gcf().savefig(f_output, dpi=200)
        plt.show()

    @staticmethod
    def session_cum_return(result_df, periods_count):
        (result_df.iloc[:, 0:periods_count] + 1).cumprod().plot()
        plt.title('Cumulative Returns by Session')
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.show()

    @staticmethod
    def session_income_source(result_df, periods_count):
        for i in range(periods_count, 0, -1):
            plt.bar(result_df.index, height=result_df.iloc[:, i-1], label=result_df.columns[i-1])
        plt.title('Daily Session Income Source')
        plt.gca().xaxis.set_major_locator(MultipleLocator(max(1, len(result_df)//10)))
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.legend()
        plt.show()

    @staticmethod
    def session_violin(result_df, periods_count):
        vio_plt = pd.DataFrame(result_df.iloc[:, :periods_count].stack())
        vio_plt.columns = ["value"]
        vio_plt['Status'] = np.where(vio_plt['value'] >= 0, "Win", "Lose")
        vio_plt = vio_plt.reset_index()
        sns.catplot(x="level_1", y="value", hue="Status", kind="violin", split=True, data=vio_plt)
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.title('Win/Lose Expectations & Volatility')
        plt.show()

    @staticmethod
    def session_win_rate(win_rates):
        plt.bar(win_rates.index, win_rates.values)
        plt.gca().yaxis.set_major_formatter(FuncFormatter(to_percent))
        plt.title('Session Win Rates')
        plt.show()
        
    def p0(df):
        import plotly.express as px
        from plotly.offline import plot, iplot
        
        fig = px.line(df)
        plot(fig)
        
    def pl1(ls_df):
        #plot all column 0 of a list of df
        import plotly.express as px
        from plotly.offline import plot, iplot
        import plotly.graph_objects as go
        
        fig = go.Figure()
        
        #sliced_df1 = [x.iloc[:,0] for x in ls_df]
        #pd.concat(sliced_df1,axis=1)
        
        for df in ls_df:
            fig.add_trace(
                go.Scatter(x=df.index,
                   y=df[df.columns[0]],
                   name=df.columns[0],
                   )
                )
            
        plot(fig)
            
    def pl2(ls_df):
        import plotly.express as px
        from plotly.offline import plot, iplot
        import plotly.graph_objects as go
        
        fig = go.Figure()
        
        #sliced_df1 = [x.iloc[:,0] for x in ls_df]
        #pd.concat(sliced_df1,axis=1)
        
        for df in ls_df:
            fig.add_trace(
                go.Scatter(x=df.index,
                   y=df[df.columns[0]],
                   name=df.columns[0],
                   )
                )
            
        plot(fig)
        return fig
        
    def ps0(df):
        #plot column 0 , 1 on sepearate y axis
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
        from plotly.offline import plot, iplot
        
        fig = make_subplots(specs=[[{"secondary_y":True}]])
        fig.add_trace(
            go.Scatter(x=df.index,y=df[df.columns[0]],name=df.columns[0]
                       ),secondary_y=False
            )
        fig.add_trace(
            go.Scatter(x=df.index,y=df[df.columns[1]],name=df.columns[1]
                       ),secondary_y=True
            )
        plot(fig)
        return fig #or plot
    
    def ps1(df):
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
        
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, 
               vertical_spacing=0.03, subplot_titles=('OHLC', 'Volume'), 
               row_width=[0.4, 0.6])
        
        fig.add_trace(go.Candlestick(x=df.index, open=df["open_price"], high=df["high_price"],
                low=df["low_price"], close=df["close_price"], name="OHLC"), 
                row=1, col=1
                )
        # Bar trace for volumes on 2nd row without legend
        fig.add_trace(go.Bar(x=df.index, y=df['volume'], showlegend=False,name='volume'), row=2, col=1)
        # Do not show OHLC's rangeslider plot 
        #fig.update(layout_xaxis_rangeslider_visible=False)
        plot(fig)
        return fig
    
    def ps2(df):
        import plotly.graph_objects as go
        from plotly.subplots import make_subplots
        
        fig = make_subplots(rows=2, cols=1, shared_xaxes=True, 
               vertical_spacing=0.03, subplot_titles=('OHLC', 'Volume'), 
               row_width=[0.2, 0.7])
        
        fig.add_trace(go.Candlestick(x=df.index, open=df["open_price"], high=df["high_price"],
                low=df["low_price"], close=df["close_price"], name="OHLC"), 
                row=1, col=1
                )
        # Bar trace for volumes on 2nd row without legend
        fig.add_trace(go.Bar(x=df.index, y=df['volume'], showlegend=False), row=2, col=1)
        # Do not show OHLC's rangeslider plot 
        #fig.update(layout_xaxis_rangeslider_visible=False)
        plot(fig)
        return fig
            
    def graph_update(dropdown_value):
        logger.debug(dropdown_value)
        fig = go.Figure([go.Scatter(x = df['date'], y = df['{}'.format(dropdown_value)],\
                         line = dict(color = 'firebrick', width = 4))
                         ])
        
        fig.update_layout(title = 'Stock prices over time',
                          xaxis_title = 'Dates',
                          yaxis_title = 'Prices'
                          )
        return fig  
        
#    app = dash.Dash()   #initialising dash app
    # df = px.data.stocks() #reading stock price dataset 
    
    
    # app.layout = html.Div(id = 'parent', children = [
    #     html.H1(id = 'H1', children = 'Styling using html components', style = {'textAlign':'center',\
    #                                             'marginTop':40,'marginBottom':40}),
    
    #         dcc.Dropdown( id = 'dropdown',
    #         options = [
    #             {'label':'Google', 'value':'GOOG' },
    #             {'label': 'Apple', 'value':'AAPL'},
    #             {'label': 'Amazon', 'value':'AMZN'},
    #             ],
    #         value = 'GOOG'),
    #         dcc.Graph(id = 'bar_plot')
    #     ])
                     
    
        
    # @app.callback(Output(component_id='bar_plot', component_property= 'figure'),
    #               Input(component_id='dropdown', component_property= 'value'))
# if __name__ == "__main__":
#         app.run_server(host='localhost',debug=True)    