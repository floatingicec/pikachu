
import os
import logging

logger = logging.getLogger(__name__)

def send_gmail(data,to_email="carson.python@gmail.com"):
    import pandas as pd
    import smtplib
    import ssl
    import sys
    
    #MIME Multipurpose Internet Mail Extensions 
    from email.mime.text import MIMEText
    from email.mime.application import MIMEApplication
    from email.mime.multipart import MIMEMultipart
    from email.mime.base import MIMEBase
    import email.encoders as encoders
    import datetime as dt
    
    my_email = "carson.python@gmail.com"
    #to_email = "zilyau@gmail.com"
    port=465
    password=os.getenv("GMAIL_PASSWORD", "")
    body=""
    context = ssl.create_default_context()
    attachment=['png/CBBC.png','png/multi_dm.png']
    try:
        msg = MIMEMultipart()
        msg['Subject'] = "HSI CBBC strikes "+ dt.datetime.now().strftime("%y/%m/%d , %H:%M:%S")
        msg['From'] = my_email
        msg['To'] = to_email
        #attachment
        with open('png/CBBC.png', 'rb') as f:
    # set attachment mime and file name, the image type is png
            mime = MIMEBase('image', 'png', filename='CBBC.png')
    # add required header data:
            mime.add_header('Content-Disposition', 'attachment', filename='CBBC.png')
            mime.add_header('X-Attachment-Id', '0')
            mime.add_header('Content-ID', '<0>')
    # read attachment file content into the MIMEBase object
            mime.set_payload(f.read())
    # encode with base64
            encoders.encode_base64(mime)
    # add MIMEBase object to MIMEMultipart object
            msg.attach(mime)
        
        if (type(data)==pd.core.frame.DataFrame):
            data_x=data.to_html()
        elif(type(data)==str):
            data_x=data
        else:
            data_x = '<p><img src="cid:0"></p>'
        html = """\
<html>
  <head></head>
  <body>
    {0}
  </body>
</html>
""".format(data_x)

        part1= MIMEText(html,'html')
        msg.attach(part1)
        with smtplib.SMTP_SSL("smtp.gmail.com",port,context=context) as server:
            server.login(my_email,password)
            server.sendmail(msg['From'],msg['To'],msg.as_string())
            server.quit()
    except Exception as e:
        logger.error(e)

