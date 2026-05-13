### -*- coding: utf-8 -*-
"""
Created on Sun Dec 15 21:39:15 2019

@author: carso
"""

import requests
from bs4 import BeautifulSoup
import execjs
import jsbeautifier

url = 'http://www.pbc.gov.cn/diaochatongjisi/116219/116319/index.html'
rep = requests.get(url, allow_redirects=False)
rep.encoding = 'UTF-8'

with open('pboc2.js', 'w', encoding ='utf-8') as f:
    f.write(rep.text)
f.close()

cookies = ["%s=%s" % (c.name, c.value) for c in rep.cookies]

soup = BeautifulSoup(rep.text, 'html.parser')
soup.encode("utf-8")
js_tpl = """
function func(){
    var window = {innerWidth: 1280, innerHeight: 800, screenX: 0, screenY: 0, screen: {width: 1280, height: 800}};
    var document = (function(){
        var cookies = [];
        return {
            get cookie() {
                return cookies;
            }
            set cookie(c) {
                cookies.push(c);
            }
        }
    })();
    
    return document.cookie;
}
"""

js_a = """
  eval(function(p,a,c,k,e,r){e=function(c){return c.toString(a)};if(!''.replace(/^/,String)){while(c--)r[e(c)]=k[c]||e(c);k=[function(e){return r[e]}];e=function(){return'\\w+'};c=1};while(c--)if(k[c])p=p.replace(new RegExp('\\b'+e(c)+'\\b','g'),k[c]);return p}('0 1="2";0 3="4";0 5="6";0 7="8";0 9="a";',11,11,'var|dynamicurl|/WZWSREL2RpYW9jaGF0b25namlzaS8xMTYyMTkvMTE2MzE5L2luZGV4Lmh0bWw=|wzwsquestion|pUo97Wt!*ja,#<.v{ls|wzwsfactor|7714|wzwsmethod|WZWS_METHOD|wzwsparams|WZWS_PARAMS'.split('|'),0,{}));
"""
jss = soup.find('script').text
st = jss.split("var encode_version = 'sojson.v5'")
st[1] = "var encode_version = 'sojson.v5'" + st[1]
js_a= jsbeautifier.beautify(st[0])
js_b = jsbeautifier.beautify(st[1])

#cookies2 = [h.split('; ')[0] for h in ctx.call('func')]

cookies = cookies + cookies2

headers = {
    'Cookie': '; '.join(cookies)
}

rep2 = requests.get(url, headers=headers, allow_redirects=False)

ccpassport = rep2.cookies['ccpassport']

headers2 = {
    'Cookie': 'ccpassport=' + ccpassport
}

rep3 = requests.get(url, headers=headers2, allow_redirects=False)
rep3.encoding = 'UTF-8'

print('content:', rep3.text)
print('ccpassport:', ccpassport)