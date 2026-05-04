# -*- coding: utf-8 -*-
"""
Created on Mon Nov  1 21:45:58 2021

@author: carso
"""
import win32com.client
import time
xlapp = win32com.client.DispatchEx("Excel.Application")


xlapp.Workbooks.Open('C:\\blp\\API\\Office Tools\\BloombergUI.xla')
xlapp.RegisterXLL('C:/blp/API/Office Tools/bofaddin.dll')
#xlapp.Visible = False

wb_addin = ('C:/blp/API/Office Tools/bofaddin.dll')
wb = xlapp.workbooks.open('S:/python/Tonyynov2l.xlsx')

time.sleep(12)

wsbbg=wb.Worksheets('bbg')
#wb.RefreshALL()
wsbbg.RefreshALL()
wsval=wb.Worksheets('value')

wsbbg.Copy(Before=wb.Worksheets('value'))

wb.Close(SaveChanges=True)
wb.Save()
xlapp.Quit()

import smtplib,ssl
from email.mime.multipart import MIMEMultipart
from email.mime.base import MIMEBase
from email.mime.text import MIMEText
from email.utils import formatdate
from email import encoders

msg = MIMEMultipart()
msg['From'] = 'carson.python@gmail.com'
msg['To'] = 'tyang@gm-concepts.com'
#msg['To'] = 'carsonycy@gmail.com'
msg['Date'] = formatdate(localtime = True)
msg['Subject'] = 'BBG FX VOL'
#msg.attach(MIMEText(text))

part = MIMEBase('application', "octet-stream")
part.set_payload(open("S:/python/tonyynov2l.xlsx", "rb").read())
encoders.encode_base64(part)
part.add_header('Content-Disposition', 'attachment; filename="tonyy.xlsx"')
msg.attach(part)

#context = ssl.SSLContext(ssl.PROTOCOL_SSLv3)
#SSL connection only working on Python 3+
smtp = smtplib.SMTP('smtp.gmail.com', 587)
smtp.starttls()
smtp.login('carson.python@gmail.com','Python#456')
#smtp.sendmail(msg['From'], msg['To'], msg.as_string())
smtp.quit()