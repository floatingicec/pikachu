# -*- coding: utf-8 -*-
"""
Created on Sun Oct 22 00:34:39 2023

@author: carso
"""
import win32com.client

if __name__ == '__main__':
    xl= win32com.client.Dispatch("Excel.Application")
    
    
    wb = xl.Workbooks.Open("S:\\python/Excel/XPBC.xlsm")


#run macro

#XPBC.xlsm!shChart.cmdRefresh_Click

#XPBC.xlsm!shList.cmdRefresh_Click
#extract the charts



#close the workbook