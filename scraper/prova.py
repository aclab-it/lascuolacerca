import json,collections,pathlib,datetime as dt,gzip,base64
import scan,scadenze as S,pulizia
D=scan.DATA; oggi=dt.date.today().isoformat(); A=json.load(open(D/'avvisi.json')); n0=len(A)
L=[dict(x) for x in A]; aveva={x['id'] for x in A if x.get('scadenza')}
S.completa(L,scan.SESSION,D,oggi,nome_cache='scadenze_avvisi.json',massimo=1500,avvisi=True)
C=collections.Counter
via=[x for x in L if x.get('vecchio') or (x.get('scadenza') and x['scadenza']<oggi)]; ok=[x for x in L if x not in via]
print('@prima',n0,'con',len(aveva),'| tolti',len(via),'di cui documento sparito/vecchio',sum(bool(x.get('vecchio')) for x in via),'| restano',len(ok),'con scadenza',sum(bool(x.get('scadenza')) for x in ok))
print('@mesi',sorted(C((x.get('scadenza')or'-')[:7] for x in L).items())); print('@cat',C(x['categoria'] for x in ok).most_common(),'psic con',sum(x['categoria']=='psicologo' and bool(x.get('scadenza')) for x in ok))
c=(D/'scadenze_avvisi.json').read_bytes(); b=base64.b64encode(gzip.compress(c,9)).decode()
for i in range(0,len(b),4000): print('@B',b[i:i+4000])
