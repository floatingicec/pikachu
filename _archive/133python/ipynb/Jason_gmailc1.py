# -*- coding: utf-8 -*-
"""
Created on Tue Dec  8 16:15:37 2020

@author: Jason
"""


from smtplib import SMTP
from smtplib import SMTP_SSL
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart


def send_mail(body,subject):#body is a list of dataframe

    message = MIMEMultipart('alternative')
    message['Subject'] = subject
    message['From'] = 'carson.python@gmail.com'
    message['To'] = 'carson.python@gmail.com,carson.yiu@southernridgescapital.com'
    html_glued=""
    for body_content in body:
        html_glued+= body_content.to_html()+"<br><br> "
    message.attach(MIMEText(html_glued, "html"))
    msg_body = message.as_string()
    
    server = SMTP('smtp.gmail.com',port=587,timeout=60)
    server.starttls()
    #server.login(message['From'], 'Python#456')
    server.login(message['From'], 'ompmmtvwjwqdwrsx')
    
   # if type(message['To']) is list:
    #    message['To'] = ", ".join((message['To'])
    server.sendmail(message['From'], message['To'].split(","), msg_body)
    server.quit()
    
