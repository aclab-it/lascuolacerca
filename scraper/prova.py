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
random.seed(77); C=random.sample(A,350)
oggi=dt.date.today().isoformat()
def f(x):
    o={'t':x['titolo'][:140],'u':x['link'],'d':x.get('data_atto'),'tr':x['trovato_il']}
    rif=x['data_atto'] if x.get('data_atto') and x['data_atto']<=oggi else x['trovato_il']
    try:
        st=S._scarica(s,x['link'])[0]; o['st']=st
        if st>=400: return o
        v=S.leggi_documento(s,x['link']); o['v']=S.scadenza_avviso(v,rif)
        t=S.leggi_documento(s,x['link'],14,3,lambda z:S.scadenza_avviso(z,rif)); o['s']=S.scadenza_avviso(t,rif); o['lv']=len(v); o['l']=len(t)
        o['anni']=dict(collections.Counter(re.findall(r'20[12]\d',t)).most_common(4)); o['vec']=S.documento_vecchio(t,oggi,f"{x['titolo']} {x['link']} {x.get('data_atto')}")
        if o['s']:
            for m in S.RE_SCAD_AVVISO.finditer(t):
                if S.scadenza_avviso(t[max(0,m.start()-180):m.end()+80],rif)==o['s']: o['ctx']=t[max(0,m.start()-90):m.end()+30]; break
        else:
            P=[]
            for m in re.finditer(r'(?i)(pervenire|presentare|presentazione|inviat[ae]|inoltr|trasmett|consegn|far pervenir|entro|non oltre|scaden|termine|giorni)',t):
                w=t[max(0,m.start()-60):m.start()+190]
                if re.search(r'(?i)domand|candidatur|istanz|offert|curricul|busta',w) and re.search(r'(?i)entro|oltre|scaden|giorni|termine|ore',w) and re.search(r'\d',w) and (not P or m.start()-P[-1][0]>200): P.append((m.start(),w))
            o['P']=[w for _,w in P[:4]]
    except Exception as e: o['err']=repr(e)[:150]
    return o
with ThreadPoolExecutor(10) as ex: R=list(ex.map(f,C))
b=base64.b64encode(gzip.compress(json.dumps(R,ensure_ascii=False).encode(),9)).decode()
for i in range(0,len(b),4000): print('@B',b[i:i+4000])
