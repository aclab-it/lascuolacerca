import json,random,re,collections,datetime as dt,gzip,base64,urllib3
from urllib.parse import urljoin,urlparse
from concurrent.futures import ThreadPoolExecutor
from bs4 import BeautifulSoup
import requests,scadenze as S
urllib3.disable_warnings()
s=requests.Session(); s.headers['User-Agent']='LaScuolaCercaBot/1.0 (+https://lascuolacerca.it/)'
A=[x for x in json.load(open('../data/avvisi.json')) if not x.get('scadenza')]
sp=[x for x in A if 'web.spaggiari.eu/' in (x['link'] or '')]; print('@totale senza',len(A),'spaggiari',len(sp),'senza link',sum(not x['link'] for x in A))
A=[x for x in A if x['link'] and x not in sp]
random.seed(3012); C=random.sample(A,160)
def f(x):
    o={'t':x['titolo'][:160],'u':x['link'],'d':x.get('data_atto'),'tr':x['trovato_il'],'c':x['codice']}
    try:
        st,fin,tipo,dati=S._scarica(s,x['link']); o['st']=st;o['tipo']=tipo[:40];o['n']=len(dati);o['fin']=fin
        if st<400 and not('pdf' in tipo or dati[:5]==b'%PDF-'):
            o['magic']=dati[:8].hex() if 'html' not in tipo else ''
            sp=BeautifulSoup(dati,'html.parser')
            for z in sp(['script','style','nav','header','footer','aside','form']): z.decompose()
            co=sp.find('article') or sp.find('main') or sp.body or sp
            o['link']=[(a.get_text(' ',strip=True)[:70],urljoin(fin,a['href'])[:170]) for a in co.find_all('a',href=True)][:25]
        t=S.leggi_documento(s,x['link']); o['len']=len(t); o['testo']=t[:14000]
        o['s']=S.scadenza_avviso(t,x.get('data_atto') if x.get('data_atto') and x['data_atto']<=dt.date.today().isoformat() else x['trovato_il'])
    except Exception as e: o['err']=repr(e)[:150]
    return o
with ThreadPoolExecutor(8) as ex: R=list(ex.map(f,C))
b=base64.b64encode(gzip.compress(json.dumps(R,ensure_ascii=False).encode(),9)).decode()
print('@DIM',len(b))
for i in range(0,len(b),4000): print('@B',b[i:i+4000])
