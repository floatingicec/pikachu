# -*- coding: utf-8 -*-
"""
Created on Sun Oct 22 00:34:39 2023

@author: carso
"""
import win32com.client
from pathlib import Path

# Define project root (src/core/xlMacro.py is 2 levels below root)
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent

if __name__ == '__main__':
    xl= win32com.client.Dispatch("Excel.Application")
    
    # Path to the Excel macro file
    macro_path = PROJECT_ROOT / "data" / "market" / "XPBC.xlsm"
    wb = xl.Workbooks.Open(str(macro_path))


#run macro

#XPBC.xlsm!shChart.cmdRefresh_Click

#XPBC.xlsm!shList.cmdRefresh_Click
#extract the charts



#close the workbook