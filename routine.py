# -*- coding: utf-8 -*-
"""
Created on Wed Jun 10 23:32:18 2020

@author: carso
"""
import os
import api_gmail
import Vol_curve_structure
import Vol_heatmap
#import Vol_carryc
os.chdir('U:/pythonN')

exec(open('Multi_dm.py').read())
exec(open('CBBC_plt1.py').read())
exec(open('CBBC_sql.py').read())
#FX Vol
exec(open('FX_vol.py').read())
Vol_curve_structure.vol_curve_structure()
Vol_heatmap.vol_heatmap()
#Vol_carryc.vol_carry()
exec(open('Vol_carry.py').read())  # merge the tables into 1 email without formatting color.
exec(open('c_ws.py',encoding='utf-8').read())
exec(open('c_core.py',encoding='utf-8').read())

# Demark Indicators
exec(open('demark_runner.py').read())

#bloomberg read
#exec(open('bbg_data_bdbars_t.py').read())
#exec(open('bbg_data_bdh.py').read())


#create intraplot png
#import intra_plot
#intra_plot.intra_plot(sep_vol_chart=True)

api_gmail.send_gmail(1)



#intra_plot.intra_plot(f_input='csv/EUR.csv',f_output='png/EUR.png',sep_vol_chart=True)
