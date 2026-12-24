import json,random,re,collections,datetime as dt,threading
import concurrent.futures as cf
from urllib.parse import urljoin
import scan,scan_old,pulizia
D=scan.DATA; albi=json.load(open(D/'albi.json')); scan.ALBI_NOTI.update({k:v.get('albi',[]) for k,v in albi.items()})
cop=json.load(open(D/'copertura.json'))['scuole']
pub=[x for x in cop if x['e'] in('ok','home') and re.match(r'^[A-Z]{2}(IC|IS|PS|PC|TD|TF|EE|MM|RH|RI|TN|PM|TL|SD|SL|VC)\d{5}\w$',x['c']) and x['c'] in albi]
random.seed(2026); fissi={'PVIC835004','GRIS00900X','TRIS011005','AVIS008001'}
camp=random.sample([z for z in pub if z['c'] not in fissi],450)+[z for z in pub if z['c'] in fissi]
L=threading.local(); E=scan.estrai
def e2(p,i,**k): L.p=list(p); return E(p,i,**k)
scan.estrai=e2
def f(x):
    ist=albi[x['c']]; L.p=[]; 
    try: b,err,_=scan.scansiona(ist)
    except Exception as e: return ist,repr(e)[:60],[],[]
    P=L.p; new=b; c=scan.classifica; 
    scan_v=[]
    for pu,s in P:
        for a in s.find_all('a',href=True):
            if scan.in_menu(a): continue
            u=urljoin(pu,a['href']); t=scan.testo_link(a)+' '+u
            if scan_old.classifica(t): scan_v.append(u)
    return ist,err,new,scan_v
with cf.ThreadPoolExecutor(14) as ex: R=list(ex.map(f,camp))
oggi=dt.date.today().isoformat()
pul=lambda l: pulizia.pulisci([{**a,'trovato_il':oggi} for a in {a['id']:a for a in l}.values()],oggi,scan.classifica)[0] if l else []
print('@errori',collections.Counter(str(r[1]) for r in R)); piu=0;tot=0;meno=0
for ist,err,b,v in R:
    p=pul(b); tot+=len(p); v=set(v); nl={a['link'] for a in b}
    for a in p:
        if a['link'] not in v: piu+=1; print('@+',a['codice'],a['data_atto'],a['titolo'][:200],'|',a['link'][:80])
    for u in v-nl: meno+=1; print('@-',ist['codice'],u[:200])
print('@TOT con la nuova',tot,'in piu',piu,'in meno (grezzi)',meno)
