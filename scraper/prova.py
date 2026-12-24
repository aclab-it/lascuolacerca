import sys,json,random,re,collections,datetime as dt,time,csv
import concurrent.futures as cf
from urllib.parse import urljoin,urlparse
import scan, pulizia
D=scan.DATA
albi=json.load(open(D/'albi.json')); av=json.load(open(D/'avvisi.json'))
scan.ALBI_NOTI.update({k:v.get('albi',[]) for k,v in albi.items()})
cop=json.load(open(D/'copertura.json'))['scuole']
pub=[x for x in cop if x['e'] in('ok','home') and re.match(r'^[A-Z]{2}(IC|IS|PS|PC|TD|TF|EE|MM|RH|RI|TN|PM|TL|SD|SL|VC)\d{5}\w$',x['c']) and x['c'] in albi]
print('@popolazione',len(pub))
random.seed(2412); camp=random.sample(pub,60)
RAT=re.compile(r'amministrazione[\s_-]*trasparente|trasparenza',re.I)
RSEZ=re.compile(r'bandi[\s_-]*(di)?[\s_-]*concors|consulen|collaborator|bandi[\s_-]*(di)?[\s_-]*gar|selezion|incarichi|espert|avvisi',re.I)
NOSEZ=re.compile(r'conferiti|autorizzati|dirigen|politic|cessati|titolari',re.I)
def prova(x):
    ist=albi[x['c']]; t0=time.time(); o={'c':x['c'],'sito':ist['sito'],'piatt':None,'sez':[],'nl':0,'at':[],'base':[],'base_url':set(),'err':None}
    try:
        b,err,info=scan.scansiona(ist); o['err']=err; o['base']=b; o['base_url']=set(info.get('albi')or[])
        res,_=scan.apri_home(ist)
        if not res: o['stato']='home no'; return o
        hu,home=res; at=None
        c=[(a.get_text(' ',strip=True)+' '+(a.get('title')or'')+' '+' '.join(i.get('alt')or'' for i in a.find_all('img')),urljoin(hu,a['href'])) for a in home.find_all('a',href=True)]
        cand=[u for t,u in c if RAT.search(t) and u.startswith('http')] or [u for t,u in c if RAT.search(u) and u.startswith('http')]
        if not cand: o['stato']='nessun link AT'; return o
        r=None
        for u in list(dict.fromkeys(cand))[:2]:
            o['piatt']=urlparse(u).hostname; r=scan.scarica_sottopagina(u)
            if r: break
        if not r: o['stato']='AT illeggibile '+str(getattr(scan._ultima_risposta,'stato',None))+' '+cand[0]; return o
        o['piatt']=urlparse(r[0]).hostname
        pag=[r]; visti={r[0],hu}; coda=[r]
        for liv in(1,2):
            nuova=[]
            for pu,s in coda:
                n=0
                for a in s.find_all('a',href=True):
                    t=a.get_text(' ',strip=True); u=urljoin(pu,a['href']).split('#')[0]
                    if u in visti or not u.startswith('http') or len(t)>90 or not RSEZ.search(t) or NOSEZ.search(t) or re.search(r'\.(pdf|docx?|zip|p7m)$',u,re.I): continue
                    if n>=7 or len(pag)>=16: break
                    visti.add(u); n+=1; q=scan.scarica_sottopagina(u); time.sleep(.4)
                    if q: pag.append(q); nuova.append(q); o['sez'].append((t[:50],q[0],len([1 for z in q[1].find_all('a',href=True) if not scan.in_menu(z)])))
            coda=nuova
        o['nl']=sum(z[2] for z in o['sez'])
        o['at'],_=scan.estrai(pag,ist)
        # titoli che parlano di selezioni/esperti ma scartati
        o['scart']=[]
        for pu,s in pag:
            for a in s.find_all('a',href=True):
                if scan.in_menu(a): continue
                t=scan.testo_link(a)
                if any(rx.search(t) for _,_,rx in scan.CATEGORIE) and scan.RE_SELEZIONE.search(t) and scan.recente(t+' '+urljoin(pu,a['href'])) and not scan.classifica(t+' '+urljoin(pu,a['href'])): o['scart'].append(t[:130])
        o['stato']='ok'
    except Exception as e: o['stato']='errore '+repr(e)[:120]
    return o
with cf.ThreadPoolExecutor(12) as ex: R=list(ex.map(prova,camp))
oggi=dt.date.today()
def pul(l):
    l=[{**a,'trovato_il':oggi.isoformat(),'visto_il':oggi.isoformat()} for a in {a['id']:a for a in l}.values()]
    return pulizia.pulisci(l,oggi,scan.classifica)[0]
print('@stati',collections.Counter(o.get('stato','?').split(' http')[0] for o in R))
print('@piattaforme AT',collections.Counter(re.sub(r'^www\.','',o['piatt'] or '-') if not (o['piatt']or'').endswith('edu.it') else 'sito scuola' for o in R).most_common(20))
tot=0;tb=0
for o in R:
    b=pul(o['base']); a=pul(o['at']); noti={z['link'].split('?')[0] for z in b}|{z['link'].split('?')[0] for z in av if z['codice']==o['c']}
    tit={re.sub(r'\W+','',z['titolo'].lower())[:60] for z in b}|{re.sub(r'\W+','',z['titolo'].lower())[:60] for z in av if z['codice']==o['c']}
    n=[z for z in a if z['link'].split('?')[0] not in noti and re.sub(r'\W+','',z['titolo'].lower())[:60] not in tit]
    tot+=len(n);tb+=len(b)
    print('@',o['c'],o.get('stato'),'|',o['piatt'],'| sezioni',len(o['sez']),'link',o['nl'],'| oggi',len(b),'AT',len(a),'NUOVI',len(n),'scartati',len(o.get('scart',[])))
    for z in n: print('    +',z['data_atto'],z['categoria'],z['titolo'][:150],z['link'][:170])
    for s in o['sez'][:16]: print('    s',s[2],s[0],s[1][:120])
    for s in list(dict.fromkeys(o.get('scart',[])))[:4]: print('    x',s)
print('@TOT base',tb,'nuovi AT',tot)
