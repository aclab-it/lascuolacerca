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
random.seed(77); camp=random.sample(pub,300)+[z for z in pub if z['c']=='PVIC835004']
RAT=re.compile(r'amministrazione[\s_-]*trasparente|trasparenza',re.I)
RSEZ=re.compile(r'bandi[\s_-]*(di)?[\s_-]*concors|consulen|collaborator|bandi[\s_-]*(di)?[\s_-]*gar|selezion|incarichi|espert|avvisi',re.I)
NOSEZ=re.compile(r'conferiti|autorizzati|dirigen|politic|cessati|titolari',re.I)
import threading
LOC=threading.local(); _estrai=scan.estrai
def estrai2(pagine,ist,**k):
    LOC.p=list(pagine); return _estrai(pagine,ist,**k)
scan.estrai=estrai2
NEU=re.compile(r"(?i)\b(per|finalizzat\w+|volt\w+|rivolt\w+)\s+(a|al|alla|all['’]|l['’]|la|il|lo)?\s*(eventuale\s+|successiv\w+\s+)?(individuazione|affidamento)|tempo determinato|(mediante|con|di|stipula\w*( di)?|tramite)\s+contratt\w+( di| d['’])?|determina\w* a contrarre")
INI=re.compile(r"(?i)^\W*((visualizza|scarica|clicca)[^-]{0,60}-\s*|[\w./-]*\d[\w./-]*\s+|\W+)*(avvis|band|selezion|manifestazion|procedura|reperiment|ricerca|reclutament)")
def largo(tit,t):
    # stessa regola di oggi, ma 'per l'individuazione/affidamento...' non esclude se il titolo comincia come un avviso
    if scan.classifica(t) or not INI.search(tit): return None
    import interpelli
    if interpelli.RE_INTERPELLO.search(tit): return None
    return scan.classifica(NEU.sub(' ',t))
def larghi(pagine,ist):
    out={}
    for pu,s in pagine:
        for a in s.find_all('a',href=True):
            if scan.in_menu(a): continue
            u=urljoin(pu,a['href']); tit=scan.titolo_pulito(a); t=scan.testo_link(a)+' '+u
            if len(tit)<12: continue
            c=largo(tit,t)
            if c: out[u]={'id':u,'titolo':tit,'link':u,'pagina_albo':pu,'data_atto':scan.data_piu_recente(t)[0],'categoria':c[0],'categoria_label':c[1],'codice':ist['codice'],'scuola':ist['nome']}
    return list(out.values())
scan.RE_DATA_ISO=re.compile(r"(?<!\d)(20\d\d)[-_](\d{2})[-_](\d{2})(?!\d)")
def prova(x):
    ist=albi[x['c']]; LOC.p=[]
    try:
        b,err,info=scan.scansiona(ist); P=LOC.p; k=[]
        for pu,q in P:
            for a in q.find_all('a',href=True):
                t=scan.testo_link(a)+' '+urljoin(pu,a['href'])
                if not scan.in_menu(a) and scan.RE_SELEZIONE.search(t) and any(rx.search(t) for _,_,rx in scan.CATEGORIE) and not scan.classifica(t):
                    m=scan.RE_ESCLUDI.search(t); k.append((m.group(0).lower() if m else ('vecchio' if not scan.recente(t) else 'altro'),scan.recente(t),scan.titolo_pulito(a)[:200]))
        with open('/tmp/k.jsonl','a') as f:
            for z in dict.fromkeys(k): f.write(json.dumps([ist['codice'],*z],ensure_ascii=False)+'\n')
        return ist,err,b,larghi(P,ist)
    except Exception as e: return ist,repr(e)[:80],[],[]
with cf.ThreadPoolExecutor(12) as ex: R=list(ex.map(prova,camp))
oggi=dt.date.today().isoformat()
def pul(l):
    l=[{**a,'trovato_il':oggi,'visto_il':oggi} for a in {a['id']:a for a in l}.values()]
    return pulizia.pulisci(l,oggi,None)[0] if l else []
print('@errori',collections.Counter(str(r[1]) for r in R))
B=[pul(r[2]) for r in R]; L=[pul(r[3]) for r in R]
print('@oggi',sum(map(len,B)),'in piu',sum(map(len,L)),'scuole',sum(1 for l in L if l))
for r,l in zip(R,L):
    for z in l: print('@+',z['codice'],z['data_atto'],z['categoria'],'|',z['titolo'][:230],'|',z['link'][:90])

print('@prima della pulizia',sum(len(r[3]) for r in R)); 
for r in R:
    for z in r[3]: print('@pre',z['codice'],z['data_atto'],z['titolo'][:160])
K=[json.loads(x) for x in open('/tmp/k.jsonl')]
print('@motivi (tutti)',collections.Counter(k[1] for k in K).most_common(25))
print('@motivi (recenti)',collections.Counter(k[1] for k in K if k[2]).most_common(25))
for k in K:
    if k[2] and re.match(r'indiv|affid|contratt|determin|altro|commission|dichiaraz',k[1]): print('@k',k[0],k[1],'|',k[3])
