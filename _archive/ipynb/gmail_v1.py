#v1 can send multiple png
def send_gmail(data,to_email="carson.python@gmail.com,carson.yiu@southernridgescapital.com"):
    import pandas as pd
    import smtplib
    import ssl
    import sys
    import os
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
    password="ompmmtvwjwqdwrsx"
    body=""
    context = ssl.create_default_context()
    fn=[]
    for root, dir, files in os.walk("png"):
          for f in files:
              if 'png' in f:
                  fn.append(os.path.join(root,f))
    
    attachment = fn
    #attachment=['png/CBBC.png','png/CBBC_sql.png','png/CBBC_sql_S.png','png/multi_dm.png','png/Fx_vol.png','png/chinaws.png','png/bond_fut.png]
    data_x=''
    try:
        msg = MIMEMultipart()
        msg['Subject'] = "HSI CBBC strikes "+ dt.datetime.now().strftime("%y/%m/%d , %H:%M:%S")
        msg['From'] = my_email
        msg['To'] = to_email
        #attachment
        for x in range(len(attachment)):
            with open(attachment[x], 'rb') as f:
        # set attachment mime and file name, the image type is png
                mime = MIMEBase('image', 'png', filename=attachment[x])
        # add required header data:
                mime.add_header('Content-Disposition', 'attachment', filename=attachment[x])
                mime.add_header('X-Attachment-Id', str(x))
                mime.add_header('Content-ID', '<'+str(x)+'>')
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
            for i in range(len(attachment)):
                data_x = data_x + '<p><img src="cid:'+str(i)+'"></p> '
        html = """\
<html>
  <head></head>
  <body>
    {0}
  </body>
</html>
""".format(data_x)
        #print(html)
        part1= MIMEText(html,'html')
        msg.attach(part1)
        with smtplib.SMTP_SSL("smtp.gmail.com",port,context=context) as server:
            server.login(my_email,password)
            server.sendmail(msg['From'],msg['To'].split(","),msg.as_string())
            server.quit()
    except Exception as e:
        print(e)

