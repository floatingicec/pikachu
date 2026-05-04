"""
base dictionary
"""
from datetime import datetime, timedelta
import pandas as pd
#import trading_calendars as tc
import exchange_calendars as tc
import talib as ta
from talib import abstract
from s_data_prep import s_data_prep as sdp
cme_calendar = tc.get_calendar('XSHG')

default_csv_path="S:\\python/csv/"
##sys.path.append('S:/python')
#sql_daily_col= ['open_price', 'high_price', 'low_price', 'close_price', 'INST']
# commented cuz col might include others like open_int
#sql_minute_col = ['open_price', 'high_price', 'low_price', 'close_price', 'INST']
#sql_string = "mysql+mysqldb://Dbuser:Dbpw!23456@nas-cy.tail0aaed.ts.net:3307/"
#sql_string = "mysql+mysqldb://Dbuser:Dbpw!23456@192.168.8.113:3307/"
#sql_maria = 'mariadb+mariadbconnector://Dbuser:Dbpw!23456@192.168.8.113:3307/'
sql_fast = "mysql+pymysql://Dbuser:Dbpw!23456@100.96.182.94:3307/"
sql_string_e = "mysql+mysqldb://Dbuser:Dbpw!23456@nas-cy.tail0aaed.ts.net:3307/"
sql_maria = 'mariadb+mariadbconnector://Dbuser:Dbpw!23456@100.96.182.94:3307/'
sql_maria_e = 'mariadb+mysqldb://Dbuser:Dbpw!23456@nas-cy.tail0aaed.ts.net:3307/'

sql_string = 'mysql+mysqlconnector://Dbuser:Dbpw!23456@nas-cy.tail0aaed.ts.net:3307/'
sql_flag = True
SQL_REM_STR = "DELETE E FROM `{tbname}` as E INNER JOIN (SELECT *, RANK() OVER(PARTITION BY `datetime`,`open_price`, `high_price` ORDER BY `datetime`) as rank FROM `{tbname}`) AS T ON E.`datetime`=T.`datetime` WHERE rank >1"

bbg_fx_dict = {'CNH': 'CNH Curncy', 'KRW': 'KRW Curncy', 'NTN+1M': 'NTN+1M Curncy', 'SGD': 'SGD Curncy', 'THB': 'THB Curncy', 'PPN+1M': 'PPN+1M Curncy', 'JPY': 'JPY Curncy', 'AUDJPY': 'AUDJPY Curncy', 'EURJPY': 'EURJPY Curncy', 'EUR': 'EUR Curncy', 'GBP': 'GBP Curncy', 'AUD': 'AUD Curncy', 'NZD': 'NZD Curncy', 'LACI': 'LACI Index', 'ILS': 'ILS Curncy', 'BBDXY': 'BBDXY Index', 'ASIADOLR': 'ASIADOLR Index', 'EURGBP': 'EURGBP Curncy', 'USSW10': 'USSW10 Curncy', 'KWN+1M': 'KWN+1M Curncy', 'XAU': 'XAU Curncy', 'XAG': 'XAG Curncy', 'NTN': 'NTN+1M Curncy', 'KWN': 'KWN+1M Curncy', 'DXY': 'DXY Curncy'}
bbg_eq_dict = {'XLE': 'XLE US Equity', 'TWSE': 'TWSE Index', 'HI1': 'HI1 Index', 'HC1': 'HC1 Index', 'XU1': 'XU1 Index', 'KOSPI': 'KOSPI Index', 'NQA': 'NQA Index', 'ES1': 'ES1 Index', 'NQ1':'NQ1 Index', 'SB': '.SCSBA Index','NB':'SCNBA Index'}
bbg_fi_dict = {'CCSWNI5': 'CCSWNI5 Curncy', 'GCNY5YR': 'GCNY5YR Index', 'USGGBE10': 'USGGBE10 Index', 'SDSOA2': 'SDSOA2 Curncy','USOSFR2': 'USOSFR2 Curncy','USOSFR5': 'USOSFR5 Curncy', 'USOSFR10': 'USOSFR10 Curncy', 'USGG2YR': 'USGG2YR Curncy', 'USGG5YR': 'USGG5Y Curncy', 'USGG10YR': 'USGG10YR Curncy', 'USGGBE2': 'USGGBE2 Index', 'USGGBE5': 'USGGBE5 Index', 'SDSOA5': 'SDSOA5 Curncy',"FFZ5Z6":"FFZ5FFZ6 Comdty","FFM5Z5":"FFM5FFZ5 Comdty","ESTRZ5Z6":"KTRZ5Z5 Comdty","ESTRZ5M6":"KTRZ5M6 Comdty","TY1":"TY1 Comdty"}
bbg_cm_dict = {'XAU': 'XAU Curncy', 'GC1': 'GC1 Comdty', 'XAG': 'XAG Curncy', 'HGA': 'HGA Comdty', 'LA1': 'LA1 Comdty', 'CO2': 'CO2 Comdty', 'XBTUSD': 'XBTUSD Curncy', 'XETUSD': 'XETUSD Curncy'}
# pd.set_option('display.max_rows', None)
bbg_code_dict= {**bbg_fx_dict,**bbg_eq_dict,**bbg_fi_dict,**bbg_cm_dict}
bbg_flds = {"Govt":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST'],
            "Corp":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','LAST_YLD'],
            "Mtge":["PX_LAST"],
            "M-Mkt":["PX_LAST"],
            "Pfd":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','YLD_YTM_MID'],
            "Equity":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME'],
            "Index":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME','OPEN_INT'],
            "Comdty":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST','PX_VOLUME','OPEN_INT'],
            "Curncy":['PX_OPEN','PX_HIGH','PX_LOW','PX_LAST']}

bbg_column_dict = {"PX_OPEN":"open_price","PX_LAST": "close_price", "PX_OPEN": "open_price",
                  "PX_HIGH": "high_price", "PX_LOW": "low_price", "PX_VOLUME": "volume",
                  "OPEN_INT":"open_interest","index": "datetime","date":"datetime",
                  "time":"datetime","open":"open_price","high":"high_price","low":"low_price","close":"close_price","LAST_YLD":"close_yield","numEvents":"volumee"}

bbg_rev_col_dict={'open_price': 'PX_OPEN', 'close_price': 'PX_LAST', 'high_price': 'PX_HIGH', 'low_price': 'PX_LOW', 'volume': 'PX_VOLUME', 'open_interest': 'OPEN_INT','close_yield': 'LAST_YLD'}


bbg_dict= {"class":["Govt","Corp","Mtge","M-Mkt","Muni","Pfd","Equity","Index","Comdty","Curncy","curncy"],
           "flds" : bbg_flds,
           "column_dict" : bbg_column_dict,
           "elms" : [('periodicitySelection','DAILY')],
           "df_sd" : datetime.now()-timedelta(days=365),
           "df_ed" : datetime.now()}

BBG_COUNTRY = {'AFG': 'Afghanistan', 'ALB': 'Albania', 'DZA': 'Algeria', 'AND': 'Andorra', 'AGO': 'Angola', 'ATG': 'Antigua and Barbuda', 'ARG': 'Argentina', 'ARM': 'Armenia', 'ARU': 'Aruba', 'AUS': 'Australia', 'AUT': 'Austria', 'AZE': 'Azerbaijan', 'BHS': 'Bahamas', 'BHR': 'Bahrain', 'BGD': 'Bangladesh', 'BRB': 'Barbados', 'BLR': 'Belarus', 'BEL': 'Belgium', 'BLZ': 'Belize', 'BEN': 'Benin', 'BTN': 'Bhutan', 'BOL': 'Bolivia', 'BIH': 'Bosnia & Herzegovina', 'BWA': 'Botswana', 'BRA': 'Brazil', 'BGR': 'Bulgaria', 'BFA': 'Burkina Faso', 'MMR': 'Burma', 'BDI': 'Burundi', 'KHM': 'Cambodia', 'CMR': 'Cameroon', 'CAN': 'Canada', 'CPV': 'Cape Verde', 'CAF': 'Central African Republic', 'TCD': 'Chad', 'CHL': 'Chile', 'CHN': 'China', 'COL': 'Colombia', 'COM': 'Comoros', 'COD': 'DR Congo', 'COG': 'Congo', 'CRI': 'Costa Rica', 'CIV': "Cote d'Ivoire", 'HRV': 'Croatia', 'CUB': 'Cuba', 'CYP': 'Cyprus', 'CZE': 'Czech Republic', 'DNK': 'Denmark', 'DJI': 'Djibouti', 'DMA': 'Dominica', 'DOM': 'Dominican Republic', 'ECU': 'Ecuador', 'EGY': 'Egypt', 'SLV': 'El Salvador', 'GNQ': 'Equatorial Guinea', 'ERI': 'Eritrea', 'EST': 'Estonia', 'ETH': 'Ethiopia', 'FJI': 'Fiji', 'FIN': 'Finland', 'FRA': 'France', 'GAB': 'Gabon', 'GMB': 'Gambia, The', 'GEO': 'Georgia', 'DEU': 'Germany', 'GHA': 'Ghana', 'GRC': 'Greece', 'GRD': 'Grenada', 'GTM': 'Guatemala', 'GIN': 'Guinea', 'GNB': 'Guinea-Bissau', 'GUY': 'Guyana', 'HTI': 'Haiti', 'HND': 'Honduras', 'HON': 'Hong Kong', 'HUN': 'Hungary', 'ISL': 'Iceland', 'IND': 'India', 'IDN': 'Indonesia', 'IRN': 'Iran', 'IRQ': 'Iraq', 'IRL': 'Ireland', 'ISR': 'Israel', 'ITA': 'Italy', 'JAM': 'Jamaica', 'JPN': 'Japan', 'JOR': 'Jordan', 'KAZ': 'Kazakhstan', 'KEN': 'Kenya', 'KIR': 'Kiribati', 'PRK': 'Korea, North', 'KOR': 'South Korea', 'KWT': 'Kuwait', 'KGZ': 'Kyrgyzstan', 'LAO': 'Laos', 'LVA': 'Latvia', 'LBN': 'Lebanon', 'LSO': 'Lesotho', 'LBR': 'Liberia', 'LBY': 'Libya', 'LIE': 'Liechtenstein', 'LTU': 'Lithuania', 'LUX': 'Luxembourg', 'MKD': 'Macedonia', 'MDG': 'Madagascar', 'MWI': 'Malawi', 'MYS': 'Malaysia', 'MDV': 'Maldives', 'MLI': 'Mali', 'MLT': 'Malta', 'MHL': 'Marshall Islands', 'MRT': 'Mauritania', 'MUS': 'Mauritius', 'MEX': 'Mexico', 'FSM': 'Micronesia, Federated States of', 'MDA': 'Moldova', 'MCO': 'Monaco', 'MNG': 'Mongolia', 'CG': 'Montenegro', 'MAR': 'Morocco', 'MOZ': 'Mozambique', 'MYA': 'Myanmar', 'NAM': 'Namibia', 'NRU': 'Nauru', 'NPL': 'Nepal', 'NLD': 'Netherlands', 'NZL': 'New Zealand', 'NIC': 'Nicaragua', 'NER': 'Niger', 'NGA': 'Nigeria', 'NOR': 'Norway', 'OMN': 'Oman', 'PAK': 'Pakistan', 'PLW': 'Palau', 'PAN': 'Panama', 'PNG': 'Papua New Guinea', 'PRY': 'Paraguay', 'PER': 'Peru', 'PHL': 'Philippines', 'POL': 'Poland', 'PRT': 'Portugal', 'PUE': 'Puerto Rico', 'QAT': 'Qatar', 'ROM': 'Romania', 'RUS': 'Russia', 'RWA': 'Rwanda', 'LCA': 'Saint Lucia', 'WSM': 'Samoa', 'SAU': 'Saudi Arabia', 'SEN': 'Senegal', 'SR': 'Serbia', 'SYC': 'Seychelles', 'SLE': 'Sierra Leone', 'SGP': 'Singapore', 'SVK': 'Slovakia', 'SVN': 'Slovenia', 'SLB': 'Solomon Islands', 'SOM': 'Somalia', 'ZAF': 'South Africa', 'ESP': 'Spain', 'LKA': 'Sri Lanka', 'SDN': 'Sudan', 'SUR': 'Suriname', 'SWZ': 'Swaziland', 'SWE': 'Sweden', 'CHE': 'Switzerland', 'SYR': 'Syria', 'TAI': 'Taiwan', 'TJK': 'Tajikistan', 'TZA': 'Tanzania', 'THA': 'Thailand', 'TMP': 'Timor-Leste', 'TGO': 'Togo', 'TON': 'Tonga', 'TTO': 'Trinidad & Tobago', 'TUN': 'Tunisia', 'TUR': 'Turkey', 'TKM': 'Turkmenistan', 'TUV': 'Tuvalu', 'UGA': 'Uganda', 'UKR': 'Ukraine', 'ARE': 'United Arab Emirates', 'GBR': 'United Kingdom', 'USA': 'United States', 'URY': 'Uruguay', 'UZB': 'Uzbekistan', 'VUT': 'Vanuatu', 'VEN': 'Venezuela', 'VNM': 'Vietnam', 'ESH': 'Western Sahara', 'YEM': 'Yemen', 'EU': 'European Union', 'EUZ': 'Eurozone', 'ZWB': 'Zambia', 'ZWE': 'Zimbabwe'}
BBG_ASIA = ["Australia", "Azerbaijan", "Bangladesh", "Cambodia", "China", "Fiji", "Hong Kong", "India", "Indonesia", "Japan", "Kazakhstan", "Kyrgyzstan", "Malaysia", "Myanmar", "Nepal", "New Zealand", "Pakistan", "Philippines", "Singapore", "South Korea", "Sri Lanka", "Taiwan", "Thailand", "Vietnam"]
BBG_WORLD= ["Algeria", "Angola", "Argentina", "Armenia", "Australia", "Austria", "Azerbaijan", "Bahamas", "Bahrain", "Bangladesh", "Barbados", "Belarus", "Belgium", "Belize", "Bolivia", "Bosnia & Herzegovina", "Botswana", "Brazil", "Bulgaria", "Cambodia", "Canada", "Cape Verde", "Chile", "China", "Colombia", "Costa Rica", "Croatia", "Cyprus", "Czech Republic", "Denmark", "Dominican Republic", "Ecuador", "Egypt", "El Salvador", "Estonia", "European Union", "Eurozone", "Fiji", "Finland", "France", "Georgia", "Germany", "Ghana", "Greece", "Guatemala", "Honduras", "Hong Kong", "Hungary", "Iceland", "India", "Indonesia", "Iran", "Iraq", "Ireland", "Israel", "Italy", "Jamaica", "Japan", "Jordan", "Kazakhstan", "Kenya", "Kuwait", "Kyrgyzstan", "Latvia", "Lebanon", "Lithuania", "Luxembourg", "Macedonia", "Malaysia", "Malta", "Mauritius", "Mexico", "Moldova", "Morocco", "Myanmar", "Namibia", "Nepal", "Netherlands", "New Zealand", "Nicaragua", "Nigeria", "Norway", "Oman", "Pakistan", "Panama", "Paraguay", "Peru", "Philippines", "Poland", "Portugal", "Qatar", "Romania", "Russia", "Saudi Arabia", "Serbia", "Singapore", "Slovakia", "Slovenia", "South Africa", "South Korea", "Spain", "Sri Lanka", "Sweden", "Switzerland", "Taiwan", "Tanzania", "Thailand", "Trinidad & Tobago", "Tunisia", "Turkey", "United Kingdom", "Uganda", "Ukraine", "United Arab Emirates", "United States", "Uruguay", "Venezuela", "Vietnam", "Zambia", "Zimbabwe"]
BBG_G20 = ["Argentina", "Australia", "Brazil", "Canada", "China", "France", "Germany", "India", "Indonesia", "Italy", "Japan", "Mexico", "Russia", "Saudi Arabia", "South Africa", "South Korea", "Turkey", "United Kingdom", "United States", "Eurozone"]
BBG_EU = ["Austria", "Belgium", "Bulgaria", "Croatia", "Cyprus", "Czech Republic", "Denmark", "Estonia", "Finland", "France", "Germany", "Greece", "Hungary", "Ireland", "Italy", "Latvia", "Lithuania", "Luxembourg", "Malta", "Netherlands", "Poland", "Portugal", "Romania", "Slovakia", "Slovenia", "Spain", "Sweden", "United Kingdom", "Eurozone"]
BBG_NA = ["Canada", "United States", "Mexico"]
BBG_LATAM = ["Argentina", "Bahamas", "Barbados", "Belize", "Bolivia", "Brazil", "Chile", "Colombia", "Costa Rica", "Dominican Republic", "Ecuador", "El Salvador", "Guatemala", "Honduras", "Jamaica", "Mexico", "Nicaragua", "Panama", "Paraguay", "Peru", "Trinidad & Tobago", "Uruguay", "Venezuela"]
BBG_CEEMEA = ["Algeria", "Angola", "Bahrain", "Botswana", "Cape Verde", "Egypt", "Ghana", "Iran", "Iraq", "Israel", "Jordan", "Kenya", "Kuwait", "Lebanon", "Mauritius", "Morocco", "Namibia", "Nigeria", "Oman", "Qatar", "Saudi Arabia", "South Africa", "Tanzania", "Tunisia", "Uganda", "United Arab Emirates", "Zambia", "Zimbabwe"]



bfix={0: 'F110 Curncy', 1: 'F120 Curncy', 2: 'F130 Curncy', 3: 'F140 Curncy', 4: 'F150 Curncy', 5: 'F160 Curncy', 6: 'F170 Curncy', 7: 'F180 Curncy',7.5: 'F183 Curncy', 8: 'F190 Curncy', 9: 'F200 Curncy', 10: 'F210 Curncy', 11: 'F220 Curncy', 12: 'F230 Curncy',13: 'F000 Curncy',
 14: 'F010 Curncy', 15: 'F020 Curncy', 16: 'F030 Curncy', 16.5: 'F033 Curncy',17: 'F040 Curncy', 18: 'F050 Curncy', 19: 'F060 Curncy', 20: 'F070 Curncy', 21: 'F080 Curncy', 22: 'F090 Curncy', 23: 'F100 Curncy'}

wind_column_dict = {"CLOSE": "close_price", "OPEN": "open_price",
                                                      "HIGH": "high_price", "LOW": "low_price", "VOLUME": "volume",
                                                      "index": "datetime"}
wind_dict= {"class":["HK","CN","FX","HI","SZ","SH","CME"],
            "column_dict":wind_column_dict}

############

agg_dict= {'open_price':'first','high_price':'max','low_price':'min','close_price':'last','volume':'sum'}
ta_dict= {'open_price':'open','high_price':'high','low_price':'low','close_price':'close','volume':'volume'}
bt_dict= {'open_price':'Open','high_price':'High','low_price':'Low','close_price':'Close','volume':'Volume'}
feat_dict= {'SMA':['close_price'],'TRANGE':['high_price','low_price','close_price'],'STDDEV':['close_price']}


#ta_input_dict= {n:list(ta.abstract.Function(n).input_names.values())[0] for n in ta.get_functions()}
ta_input_dict= {n:(ta.abstract.Function(n).input_names) for n in ta.get_functions()}

mode_dict= {"A":"as is","C":"cumulative","M":"mean","MAX":"max","MIN":"min","Re":"Range","CRe":"Cumulative Range","Rn":"Return","CRn":"cumulative Return","SD":"stddev","SR":"Sharpe"}



#ta_output_dict= {n:list(ta.abstract.Function(n).output_names for n in ta.get_functions()}
#ta_param_dict= {n:list(ta.abstract.Function(n).parameters.values())[0] for n in ta.get_functions()}

"下载数据需要的指标"
#全球重要指数的代码
global_index=["DJI.GI", "000001.SH", "399001.SZ", "TWII.TW", "IBOVESPA.GI","FTSE.GI","FCHI.GI","GDAXI.GI","N225.GI","KS11.GI","SENSEX.GI","AS51.GI","IXIC.GI","SPX.GI","HSI.HI","RTS.GI"]
#指数期货的代码
future_index=["HHIF00.HK", "HTIF00.HK", "HHNF00.HK", "HHTF00.HK", "HSIF00.HK","CN00.SG","CH00.SG"]

"特殊时间点"
#1.A股所有交易日
dates = pd.DataFrame(cme_calendar.sessions_in_range(datetime(2010, 1, 1).date(), datetime.today().date()).date)
dates.columns = ['datetime']
#2.两会时间点
Two_meeting_date = pd.DataFrame([datetime(2010, 3, 13), datetime(2011, 3, 13), datetime(
    2012, 3, 13), datetime(2013, 3, 12), datetime(2014, 3, 12), datetime(2015,3, 13), datetime(
        2016, 3, 13), datetime(2017, 3, 13), datetime(2018, 3, 15), datetime(2019, 3, 15), datetime(
            2020, 5, 22),datetime(2021,3,11)])
Two_meeting_date.columns = ['datetime']
#3.春节时间点
Spring_Festival = pd.DataFrame([datetime(2010, 2, 12), datetime(2011, 2, 1), datetime(
    2012, 1, 20), datetime(2013, 2, 8), datetime(2014, 1, 30), datetime(2015, 2, 17), datetime(
        2016, 2, 5), datetime(2017, 1, 26), datetime(2018, 2, 14), datetime(2019, 2, 1), datetime(
            2020, 1, 23), datetime(2021, 2, 10),datetime(2022,2,1)])
Spring_Festival.columns = ['datetime']

#4.每月月末最后一个交易日集合
last_month_trading_day_df = sdp.last_trading_day(cme_calendar)
last_month_trading_day_df.columns = ['datetime']


timezone = ['US/Eastern','Asia/Singapore','Europe/London']

#其他没有完成的
#美联储开会
#期权期货到期
#改进：1绘图 2拆分功能 3策略研究：日历（月度转换）（3 6 9 月周月第三个礼拜三（期货）IMM date （股票）是礼拜五）（美联储开会时间） 4检查格式函数
