# -*- coding: utf-8 -*-
"""
Created on Tue Dec  8 16:15:37 2020

@author: Jason
"""


from smtplib import SMTP
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


def send_mail(body,subject):

    message = MIMEMultipart('alternative')
    message['Subject'] = subject
    message['From'] = 'Carson.Jason.Coding@gmail.com'
    message['To'] = '498894740@qq.com' #Carson.yiu@southernridgescapital.com
    for body_content in body:
        message.attach(MIMEText(body_content, "html"))
    msg_body = message.as_string()
    
    server = SMTP('smtp.gmail.com', 587)
    server.starttls()
    server.login(message['From'], 'tradingforPNL!')
    server.sendmail(message['From'], message['To'].split(","), msg_body)
    server.quit()
    
