#!/usr/bin/env python3
"""
Scanner degli avvisi per ESPERTI ESTERNI pubblicati dalle scuole italiane.

Flusso:
 1. legge l'anagrafe scuole (CSV open data MIM) in data/scuole.csv
    e/o una lista manuale di siti in data/siti_extra.txt
 2. per ogni istituto apre la home, trova i link "albo / bandi / avvisi"
 3. in quelle pagine cerca i link il cui testo parla di selezione di
    psicologi, formatori, esperti, tutor, madrelingua, RSPP, DPO, ...
 4. salva tutto in data/avvisi.json (il sito legge questo file)
 5. (opzionale) pubblica i nuovi avvisi su un canale Telegram

Variabili d'ambiente:
  REGIONE              es. "LAZIO" oppure "LAZIO,UMBRIA" oppure "TUTTE" (default)
  MAX_ISTITUTI         limite per test (default 0 = nessun limite)
  THREADS              richieste in parallelo (default 10)
  TELEGRAM_BOT_TOKEN   opzionale
  TELEGRAM_CHAT_ID     opzionale (es. @mio_canale)
  SITO_URL             opzionale, usato nello User-Agent e nei post Telegram
"""
import csv
import collections
import concurrent.futures as cf
import datetime as dt
import hashlib
import io
import json
import os
import re
import sys
import time
import urllib.robotparser
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

from sigle import SIGLE as SIGLE_PROVINCE

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
OUT = DATA / "avvisi.json"
STATO = DATA / "stato.json"

REGIONE = os.environ.get("REGIONE", "TUTTE").upper()
MAX_ISTITUTI = int(os.environ.get("MAX_ISTITUTI", "0") or 0)
THREADS = int(os.environ.get("THREADS", "10") or 10)
SITO_URL = os.environ.get("SITO_URL", "")
GIORNI_CONSERVAZIONE = 120
TIMEOUT = 15
MAX_PAGINE_ALBO = 4

UA = "LaScuolaCercaBot/1.0 (+%s)" % (SITO_URL or "aggregatore avvisi pubblici")
SESSION = requests.Session()
SESSION.headers.update({"User-Agent": UA, "Accept-Language": "it-IT,it;q=0.9",
                        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"})
_ultima_risposta = __import__("threading").local()   # stato HTTP dell'ultima pagina scaricata (per il report)

# ---------------------------------------------------------------- regole
# link verso la sezione albo / bandi della scuola
RE_LINK_ALBO = re.compile(
    r"albo|bandi|avvisi|bacheca|amministrazione[\s_-]*trasparente|gare", re.I)

# il testo deve parlare di una selezione aperta...
RE_SELEZIONE = re.compile(
    r"avviso|selezion|reclutament|manifestazion[ei] di interesse|bando|"
    r"procedura comparativa|reperimento|ricerca di|candidature", re.I)

# ...e di una di queste figure (chiave, etichetta)
CATEGORIE = [
    ("psicologo", "Psicologo / sportello d'ascolto",
     r"psicolog|sportello\s+(d['’]\s*|di\s+)?ascolto|supporto psicologico"),
    ("madrelingua", "Esperto madrelingua", r"madre\s*lingua"),
    ("rspp", "RSPP / sicurezza", r"\br\.?s\.?p\.?p\b|prevenzione e protezione|medico competente"),
    ("dpo", "DPO / privacy", r"\bdpo\b|protezione dei dati|\brpd\b"),
    ("tutor", "Tutor", r"\btutor(?!ial)"),
    ("collaudo", "Progettista / collaudatore", r"collaudator|progettist"),
    ("asacom", "Assistente comunicazione / educatore",
     r"assistent[ei] (alla |all['’])?(comunicazione|autonomia)|asacom|educator"),
    ("mediatore", "Mediatore linguistico / culturale", r"mediator"),
    ("orientatore", "Orientatore / coach", r"orientator|\bcoach"),
    ("formatore", "Formatore / esperto", r"formator|espert[oi]"),
]
CATEGORIE = [(k, label, re.compile(rx, re.I)) for k, label, rx in CATEGORIE]

# atti che NON sono avvisi aperti: esiti, nomine, determine, contratti...
RE_ESCLUDI = re.compile(
    r"graduatori|esit[oi]\b|verbal[ei]|nomina|aggiudicazion|decret[oi]|determin|"
    r"lettera\W{0,3}(di\W{0,3})?incarico|contratt|revoca|annullament|rettifica|"
    r"elenco (ammessi|dei partecipanti|partecipanti|candidat)|convocazione|commission[ei]|individuazione|affid|"
    r"conferimento incarico (a|al|alla|prof|dott|sig)|accettazione|"
    r"proroga|liquidazion|attestazione|dichiarazion[ei]|interpell", re.I)
RE_INTERNI = re.compile(r"\binterni\b|\binterna\b|\binterno\b|\binterne\b", re.I)
RE_ESTERNI = re.compile(r"estern", re.I)
# "Avviso di selezione PER L'INDIVIDUAZIONE / PER L'AFFIDAMENTO di..." e' un avviso aperto, non un esito:
# queste parole non contano come esito se il titolo comincia come un avviso
RE_SCOPO = re.compile(r"\b(?:per|finalizzat\w+|volt[oaie])\s+(?:all['’]\s*|alla\s+|al\s+|l['’]\s*|la\s+|il\s+)?(?:eventuale\s+)?"
                      r"(?:individuazione|affidamento)", re.I)
RE_INIZIO_AVVISO = re.compile(r"\W*(?:(?:avviso|bando|selezione|procedura|manifestazione|reperimento|reclutamento)\b)", re.I)
RE_PREFISSO_FILE = re.compile(r"^\W*(?:(?:visualizza|scarica|apri|clicca per vedere il documento|allegato|annotazione|timbro|"
                              r"firmato|signed|segnatura|prot|n|\d+)\b[\W]*)+", re.I)
# testo che in realta' e' un menu del sito
RE_MENU = re.compile(r"amministrazione trasparente|albo on\W?line|registro elettronico|"
                     r"\bptof\b|privacy policy|cookie|area riservata|home\s*page", re.I)

# --- date: tiene solo avvisi recenti
MESI = {m: i for i, m in enumerate(
    "gen feb mar apr mag giu lug ago set ott nov dic".split(), 1)}
RE_DATA_NUM = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](20\d\d)\b")
RE_DATA_NUVOLA = re.compile(r"\b(20\d\d)\s+(\d{1,2})\s+(gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\b", re.I)
RE_DATA_TXT = re.compile(r"\b(\d{1,2})\s+(gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\.?\s+(20\d\d)\b", re.I)
RE_DATA_ISO = re.compile(r"(?<!\d)(20\d\d)[-_](\d{2})[-_](\d{2})(?!\d)")   # anche "annotazione_2026_12_21"
RE_DATA_WP = re.compile(r"/(20\d\d)/(0[1-9]|1[0-2])/")   # es. /wp-content/uploads/2024/09/
RE_ANNO = re.compile(r"(?<!\d)(20[12]\d)(?!\d)")
GIORNI_VALIDITA = 75


def data_piu_recente(testo):
    """Ritorna (data_iso o None, anno_max o None) dalle date citate nel testo."""
    date = []
    for g, m, a in RE_DATA_NUM.findall(testo):
        date.append((int(a), int(m), int(g)))
    for g, m, a in RE_DATA_TXT.findall(testo):
        date.append((int(a), MESI[m.lower()[:3]], int(g)))
    for a, m, g in RE_DATA_ISO.findall(testo):
        date.append((int(a), int(m), int(g)))
    for a, g, m in RE_DATA_NUVOLA.findall(testo):
        date.append((int(a), MESI[m.lower()[:3]], int(g)))
    for a, m in RE_DATA_WP.findall(testo):
        date.append((int(a), int(m), 28))
    valide = []
    for a, m, g in date:
        try:
            valide.append(dt.date(a, m, g))
        except ValueError:
            pass
    oggi = dt.date.today()
    valide = [d for d in valide if d <= oggi + dt.timedelta(days=400)]
    anni = [int(x) for x in RE_ANNO.findall(testo)]
    anno = max(anni) if anni else None
    # le scadenze stanno nel futuro: conta la data piu' recente fino a oggi + margine
    return (max(valide).isoformat() if valide else None), anno


def recente(testo):
    """False se il testo cita solo date/anni ormai vecchi."""
    data, anno = data_piu_recente(testo)
    oggi = dt.date.today()
    if data:
        return data >= (oggi - dt.timedelta(days=GIORNI_VALIDITA)).isoformat()
    if anno:
        # da settembre valgono anche gli avvisi dell'a.s. che inizia (es. 2026/27)
        return anno >= (oggi.year if oggi.month >= 9 else oggi.year - 1)
    return True  # nessuna data: nel dubbio lo tiene


def classifica(testo):
    """Ritorna (chiave, etichetta) se il testo e' un avviso per esperti, altrimenti None."""
    t = " ".join(testo.split())
    # nei nomi di file i trattini bassi attaccano le parole ("interni_esterni", "annotazione_Avviso")
    nome, http, indirizzo = t.partition(" http")
    nome = " ".join(nome.replace("_", " ").split())
    senza = RE_PREFISSO_FILE.sub("", nome)
    if RE_INIZIO_AVVISO.match(senza):
        nome = RE_SCOPO.sub("per", senza)
        indirizzo = re.sub(r"(?i)(per|l|dell|all)[-_+]+(individuazione|affidamento)", r"\1", indirizzo)
    t = nome + http + indirizzo
    if len(t) < 15 or not RE_SELEZIONE.search(t) or RE_ESCLUDI.search(t):
        return None
    if re.match(r"\s*(domanda|allegat|modell|modulistica|scheda|griglia|informativa|video)", t, re.I):
        return None
    if len(RE_MENU.findall(t)) >= 2 or re.search(r"commm|istituzione commiss", t, re.I):
        return None
    if RE_LINK_GENERICO.match(t.split(" http")[0]):
        return None
    if RE_INTERNI.search(t) and not RE_ESTERNI.search(t):
        return None
    if not recente(t):
        return None
    for chiave, label, rx in CATEGORIE:
        if rx.search(t):
            return chiave, label
    return None


# ---------------------------------------------------------------- anagrafe
def _col(row, *nomi):
    for n in nomi:
        for k, v in row.items():
            if k and k.strip().upper() == n:
                return (v or "").strip()
    return ""


SIGLE = {"Ic", "Iis", "Itis", "Itc", "Ipsia", "Ipseoa", "Isis", "Iiss", "Itt", "Ite", "Cpia",
         "Ddc", "Dd", "Smi", "Ss", "Itet", "Ipsar", "Ipssar", "Ipsc", "Ist", "Is", "Isiss"}


def titolo(nome):
    return " ".join(w.upper() if w in SIGLE or w.strip(".") in SIGLE else w
                    for w in nome.title().split())


def normalizza_url(u):
    """Ripulisce gli indirizzi dell'anagrafe, che spesso sono scritti male:
    'https//www.x.it', 'http:/x.it', 'https://https//x.it', 'wwwx.edu.it', 'www,x.it', spazi..."""
    u = re.sub(r"\s+", "", (u or "")).strip("/")
    if not u or u.upper() in ("NONDISPONIBILE", "-", "N.D.", "ND"):
        return ""
    proto = "http" if re.match(r"http:", u, re.I) and not re.match(r"https", u, re.I) else "https"
    # toglie uno o piu' prefissi di protocollo, anche storpiati (htpp, https//, http:/, ...)
    u = re.sub(r"^(?:h?t{1,2}p{1,2}s?[:;]*/*)+", "", u, flags=re.I)
    u = u.replace(",", ".").lstrip("./")
    host, _, resto = u.partition("/")
    host = host.lower().rstrip(".")
    if re.match(r"www[^.]", host) and host.count(".") >= 2 and not host.startswith("www-"):
        host = "www." + host[3:]          # 'wwwscuola.edu.it' -> 'www.scuola.edu.it'
    host = re.sub(r"\.{2,}", ".", host)
    if not host or "." not in host:
        return ""
    return f"{proto}://{host}/" + (resto.strip("/") + "/" if resto.strip("/") else "")


ANAGRAFI = [  # (dataset MIM, nome file locale)
    ("DS0400SCUANAGRAFESTAT", "scuole.csv"),
    ("DS0410SCUANAGRAFEPAR", "scuole_paritarie.csv"),
]
CATALOGO = ("https://dati.istruzione.it/opendata/opendata/catalogo/elements1/leaf/"
            "?area=Scuole&datasetId={}")


def scarica_anagrafe():
    """Se manca l'elenco scuole, prova a scaricarlo dal portale open data del MIM."""
    for dataset, nome in ANAGRAFI:
        dest = DATA / nome
        if dest.exists():
            continue
        try:
            pagina = CATALOGO.format(dataset)
            html = SESSION.get(pagina, timeout=30).text
            sigla = dataset[6:]  # es. SCUANAGRAFESTAT
            link = sorted(set(re.findall(r'href="([^"]*%s\d*\.csv)"' % sigla, html, re.I)))
            if not link:
                print(f"  [anagrafe] nessun CSV trovato per {dataset}: caricalo a mano in data/{nome}")
                continue
            url = urljoin(pagina, link[-1])  # il piu' recente
            r = SESSION.get(url, timeout=120)
            r.raise_for_status()
            dest.write_bytes(r.content)
            print(f"  [anagrafe] scaricato {url} -> data/{nome}")
        except requests.RequestException as e:
            print(f"  [anagrafe] download fallito per {dataset} ({type(e).__name__}): "
                  f"caricalo a mano in data/{nome}")


CORREZIONI = DATA / "siti_corretti.csv"


def applica_correzioni(istituti, siti_ipa):
    """Siti corretti per le scuole il cui indirizzo nell'anagrafe non funziona.
    data/siti_corretti.csv: codice;url;fonte  (fonte: IPA = Indice PA, ricerca = trovato a mano, '-' = da non usare)
    Le correzioni restano valide finche' funzionano; le nuove vengono dall'Indice PA."""
    dom = lambda u: re.sub(r"^www\.", "", re.sub(r"^https?://", "", u or "").split("/")[0].lower())
    corr = {}
    if CORREZIONI.exists():
        for riga in CORREZIONI.read_text(encoding="utf-8").splitlines()[1:]:
            p = (riga.split(";") + ["", "", ""])[:3]
            if p[0].strip():
                corr[p[0].strip().upper()] = [p[1].strip(), p[2].strip()]
    try:
        cop = json.loads((DATA / "copertura.json").read_text(encoding="utf-8")).get("scuole", [])
    except (FileNotFoundError, json.JSONDecodeError):
        cop = []
    rotti = {x["c"]: x.get("s", "") for x in cop
             if x.get("e") == "err" and re.search(r"inesistente|404|410|certificato", x.get("x", ""))}
    nuove = 0
    for cod in rotti:
        i = istituti.get(cod)
        if not i:
            continue
        if cod in corr:
            if corr[cod][1] == "IPA" and corr[cod][0] and dom(rotti[cod]) == dom(corr[cod][0]):
                # provato nell'ultimo giro anche il sito dell'Indice PA, e non va: non riprovarlo
                corr[cod] = ["", "IPA-no"]
            continue
        alt = siti_ipa.get(cod)
        if alt and dom(alt) != dom(i["sito"]):
            corr[cod] = [alt, "IPA"]
            nuove += 1
    usate = 0
    for cod, (url, fonte) in corr.items():
        url = normalizza_url(url) if url else ""
        if url and cod in istituti:
            istituti[cod]["sito_anagrafe"], istituti[cod]["sito"] = istituti[cod]["sito"], url
            usate += 1
    righe = ["codice;url;fonte"] + [f"{c};{u};{f}" for c, (u, f) in sorted(corr.items())]
    CORREZIONI.write_text("\n".join(righe) + "\n", encoding="utf-8")
    print(f"Siti corretti: {usate} in uso ({nuove} nuovi dall'Indice PA, {len(rotti)} siti non trovati nell'ultimo giro)")



def carica_istituti():
    scarica_anagrafe()
    istituti, senza_sito, sedi = {}, {}, {}
    for path in sorted(DATA.glob("scuole*.csv")):
        raw = path.read_bytes().decode("utf-8-sig", errors="replace")
        delim = ";" if raw[:2000].count(";") > raw[:2000].count(",") else ","
        for row in csv.DictReader(io.StringIO(raw), delimiter=delim):
            regione = _col(row, "REGIONE").upper()
            if REGIONE != "TUTTE" and regione not in REGIONE.split(","):
                continue
            if _col(row, "INDICAZIONESEDEDIRETTIVO").upper() == "SI":  # comune della segreteria, non di un plesso
                sedi.setdefault(_col(row, "CODICEISTITUTORIFERIMENTO"), _col(row, "DESCRIZIONECOMUNE").title())
            sito = normalizza_url(_col(row, "SITOWEBSCUOLA"))
            codice = _col(row, "CODICEISTITUTORIFERIMENTO") or _col(row, "CODICESCUOLA")
            nome = (_col(row, "DENOMINAZIONEISTITUTORIFERIMENTO")
                    or _col(row, "DENOMINAZIONESCUOLA"))
            if not sito:
                # scuola statale senza indirizzo (o scritto in modo illeggibile): quasi tutte
                # hanno il dominio <codice>.edu.it; lo proviamo solo se nessun'altra riga
                # dello stesso istituto ha un indirizzo vero
                if re.fullmatch(r"[A-Z]{2}[A-Z]{2}[0-9A-Z]{6}", codice or "") and not re.match(r"[A-Z]{2}1", codice):
                    senza_sito.setdefault(codice, (row, nome))
                continue
            if codice in istituti:
                continue
            istituti[codice] = {
                "codice": codice,
                "nome": titolo(nome),
                "comune": _col(row, "DESCRIZIONECOMUNE").title(),
                "provincia": _col(row, "PROVINCIA").title(),
                "regione": re.sub(r"\bD'", "d'", regione.title()),
                "sito": sito,
            }
    for codice, comune in sedi.items():
        if comune and codice in istituti:
            istituti[codice]["comune"] = comune
    # (le statali senza indirizzo provate su <codice>.edu.it non rispondevano mai: tolte)
    extra = DATA / "siti_extra.txt"
    if extra.exists():
        # formato: url ; nome scuola ; comune ; provincia ; regione
        for line in extra.read_text(encoding="utf-8").splitlines():
            if not line.strip() or line.startswith("#"):
                continue
            p = [x.strip() for x in line.split(";")] + [""] * 5
            sito = normalizza_url(p[0])
            if sito:
                istituti["EXTRA-" + sito] = {
                    "codice": "", "nome": p[1] or urlparse(sito).netloc,
                    "comune": p[2], "provincia": p[3], "regione": p[4], "sito": sito}
    try:  # scuole in piu' dall'Indice PA: Trentino-Alto Adige, Valle d'Aosta, statali senza sito nell'anagrafe
        import ipa
        dom = lambda u: re.sub(r"^www\.", "", re.sub(r"^https?://", "", u).split("/")[0].lower())
        nomi_prov = {}
        for i in istituti.values():
            nomi_prov.setdefault(i["provincia"].lower(), (i["provincia"], i["regione"]))
        copia = DATA / "scuole_ipa.json"  # ultima lettura riuscita: serve quando ISTAT o Indice PA non rispondono
        try:
            nuove = ipa.istituti(SESSION, set(istituti), {dom(i["sito"]) for i in istituti.values()},
                                 normalizza_url, titolo, esistenti=set(senza_sito))
            if len(nuove) >= 100 and REGIONE == "TUTTE":
                copia.write_text(json.dumps(sorted(nuove, key=lambda n: n["codice"]), ensure_ascii=False, indent=0),
                                 encoding="utf-8")
        except Exception as e:
            print(f"  [ipa] non letto ({type(e).__name__}): uso l'ultima copia salvata")
            nuove = json.loads(copia.read_text(encoding="utf-8"))
            ipa._cache["lista"] = [dict(x) for x in nuove]  # non si riprova piu' in questa esecuzione
        for n in nuove:  # stessi nomi di provincia e regione dell'anagrafe, quando ci sono
            n["provincia"], n["regione"] = nomi_prov.get(n["provincia"].lower(), (n["provincia"], n["regione"]))
            if REGIONE == "TUTTE" or n["regione"].upper() in REGIONE.split(","):
                istituti.setdefault(n["codice"], n)
        siti_ipa = ipa.siti_per_codice()
        print(f"Scuole aggiunte dall'Indice PA: {len(nuove)} "
              f"({sum(1 for n in nuove if n['regione'] in ('Trentino-Alto Adige', "Valle d'Aosta"))} in Trentino-Alto Adige e Valle d'Aosta)")
    except Exception as e:
        print(f"  [ipa] non letto: {type(e).__name__}: {e}")
    applica_correzioni(istituti, locals().get("siti_ipa") or {})
    lista = list(istituti.values())
    if MAX_ISTITUTI:
        lista = lista[:MAX_ISTITUTI]
    return lista


# ---------------------------------------------------------------- rete
_robots = {}


NOME_BOT = "lascuolacercabot"


def consentito(url):
    """Ignora i blocchi generici del robots.txt (spesso impostazioni di default delle piattaforme),
    ma rispetta quelli rivolti esplicitamente a LaScuolaCercaBot: li' la scuola ha scelto di non comparire."""
    host = urlparse(url)
    base = f"{host.scheme}://{host.netloc}"
    if base not in _robots:
        regole = None
        try:
            with _Turno(base):
                r = SESSION.get(base + "/robots.txt", timeout=8)
            if r.status_code == 200 and re.search(r"(?im)^\s*user-agent\s*:\s*" + NOME_BOT + r"\b", r.text):
                regole = urllib.robotparser.RobotFileParser()
                regole.parse(r.text.splitlines())
        except requests.RequestException:
            pass
        _robots[base] = regole
    return _robots[base] is None or _robots[base].can_fetch(UA, url)


class BloccatoRobots(Exception):
    pass


# ---- gentilezza verso i server condivisi
# Molte scuole stanno sullo stesso server (stesso hosting o stessa piattaforma di albo).
# Le richieste allo stesso server non partono mai piu' di PER_SERVER alla volta e sono
# distanziate di almeno PAUSA_SERVER secondi, anche se arrivano da scuole diverse.
import socket
import threading
PER_SERVER = int(os.environ.get("PER_SERVER", "2") or 2)
PAUSA_SERVER = float(os.environ.get("PAUSA_SERVER", "0.6") or 0.6)
_ip_host, _sem_server, _ultimo_server = {}, {}, {}
_lock_server = threading.Lock()
# Se un server rifiuta piu' visite DI FILA (403/429) si rallenta; una risposta buona riporta al passo normale.
# Dopo BASTA_RIFIUTI rifiuti di fila non gli si chiede piu' niente per RIPROVA_DOPO secondi, poi si fa un tentativo.
PAUSA_LENTA, BASTA_RIFIUTI, RIPROVA_DOPO = 2.0, 25, 600
# Lo stesso se non risponde proprio (BASTA_SILENZI connessioni a vuoto di fila): ogni attesa costa fino a 12 secondi.
BASTA_SILENZI = 10
_rifiuti_fila, _chiuso_fino, _volte_chiuso = {}, {}, collections.Counter()
_silenzi_fila, _motivo_chiuso = {}, {}
# Oltre questo tempo le scuole non ancora lette si saltano: meglio salvare un giro incompleto che perderlo tutto
MINUTI_MAX = float(os.environ.get("MINUTI_MAX", "230") or 230)
_inizio = time.monotonic()


def tempo_scaduto():
    return time.monotonic() - _inizio > MINUTI_MAX * 60


def segna_risposta(url, stato):
    """stato: codice HTTP, oppure "ConnectTimeout" se il server non ha risposto."""
    srv = _server(url)
    with _lock_server:
        if stato == "ConnectTimeout":
            fila, basta, motivo = _silenzi_fila, BASTA_SILENZI, "ConnectTimeout"
        else:
            _silenzi_fila[srv] = 0  # ha risposto, anche se con un errore
            if stato == 200:
                _rifiuti_fila[srv] = 0
                _chiuso_fino.pop(srv, None)
            if stato not in (403, 429):
                return
            fila, basta, motivo = _rifiuti_fila, BASTA_RIFIUTI, "HTTP 403"
        fila[srv] = fila.get(srv, 0) + 1
        if fila[srv] >= basta and _chiuso_fino.get(srv, 0) <= time.monotonic():
            _chiuso_fino[srv] = time.monotonic() + RIPROVA_DOPO
            _motivo_chiuso[srv] = motivo
            _volte_chiuso[f"{srv} {motivo}"] += 1


def server_chiuso(url):
    return _chiuso_fino.get(_server(url), 0) > time.monotonic()


def _server(url):
    host = (urlparse(url).hostname or "").lower()
    if host not in _ip_host:
        try:
            _ip_host[host] = socket.gethostbyname(host)
        except OSError:
            _ip_host[host] = host
    return _ip_host[host]


class _Turno:
    """Aspetta il proprio turno sul server di destinazione."""
    def __init__(self, url):
        self.srv = _server(url)
        with _lock_server:
            self.sem = _sem_server.setdefault(self.srv, threading.Semaphore(PER_SERVER))

    def __enter__(self):
        self.sem.acquire()
        with _lock_server:
            pausa = PAUSA_LENTA if _rifiuti_fila.get(self.srv, 0) >= 3 else PAUSA_SERVER
            attesa = _ultimo_server.get(self.srv, 0) + pausa - time.monotonic()
            _ultimo_server[self.srv] = max(time.monotonic(), _ultimo_server.get(self.srv, 0) + pausa)
        if attesa > 0:
            time.sleep(attesa)

    def __exit__(self, *exc):
        self.sem.release()


import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
SSL_NON_VERIFICATI = set()


def scarica(url):
    if not consentito(url):
        raise BloccatoRobots(url)
    _ultima_risposta.stato = None
    with _Turno(url):
        try:
            r = SESSION.get(url, timeout=TIMEOUT, allow_redirects=True)
        except requests.exceptions.SSLError:
            # molti siti pubblici (es. tutti gli uffici scolastici lombardi) hanno il certificato
            # configurato male (manca il certificato intermedio): sono pagine pubbliche da leggere,
            # quindi riproviamo senza verifica invece di perderle
            r = SESSION.get(url, timeout=TIMEOUT, allow_redirects=True, verify=False)
            SSL_NON_VERIFICATI.add(urlparse(url).hostname)
        except requests.exceptions.ConnectTimeout:
            segna_risposta(url, "ConnectTimeout")
            raise
    segna_risposta(url, r.status_code)
    if r.status_code != 200 or "html" not in r.headers.get("Content-Type", "html"):
        _ultima_risposta.stato = f"HTTP {r.status_code}" if r.status_code != 200 else "non html"
        return None
    r.encoding = r.apparent_encoding if not r.encoding or r.encoding.lower() == "iso-8859-1" else r.encoding
    return r.url, BeautifulSoup(r.text, "html.parser")


def _riga(a):
    """La riga (tabella/lista) che contiene il link, se e' una riga vera e non un menu."""
    riga = a.find_parent(["tr", "li", "article"])
    if riga is None:
        return ""
    t = riga.get_text(" ", strip=True)
    return t if len(t) <= 600 else ""


def in_menu(a):
    return a.find_parent(["nav", "header", "footer"]) is not None or any(
        re.search(r"menu|navbar|breadcrumb|footer|sidebar", " ".join(p.get("class", []) + [p.get("id") or ""]), re.I)
        for p in a.parents if getattr(p, "get", None) and p.name in ("div", "ul", "aside"))


def testo_link(a):
    parti = [a.get_text(" ", strip=True), a.get("title", ""), _riga(a)]
    # spesso l'oggetto dell'atto e' nella riga della tabella, non nel link
    return " ".join(p for p in parti if p)


RE_LINK_GENERICO = re.compile(r"^(scopri di pi\S*|leggi (tutto|di pi\S*|l'articolo)|continua( a leggere)?|dettagli|"
                              r"visualizza|download|scarica|apri|vai (a|al|ai|alla)\b.*|clicca qui|qui|link( alla?\b.*)?|"
                              r"allegato|pdf)\W*$", re.I)


def titolo_pulito(a):
    t = a.get_text(" ", strip=True)
    if RE_LINK_GENERICO.match(t) and len(t) < 40:
        riga = a.find_parent(["tr", "li", "article", "div"])
        t = riga.get_text(" ", strip=True)[:300] if riga is not None else ""
        t = re.sub(r"\s*(scopri di pi\S*|leggi tutto|continua a leggere)\s*$", "", t, flags=re.I)
    if len(t) < 25 and _riga(a):
        t = _riga(a)
    t = " ".join(t.split())
    t = re.sub(r"^\d{1,2}[/.-]\d{1,2}[/.-]\d{2,4}\s*", "", t)          # data iniziale
    t = re.sub(r"\s*(scarica|download|visualizza|apri|allegat[oi])\s*$", "", t, flags=re.I)
    return t[:300]


def alternative(ist):
    """Indirizzi da provare se quello dell'anagrafe non risponde."""
    u = urlparse(ist["sito"])
    host = u.netloc.lower()
    nudo = host[4:] if host.startswith("www.") else host
    cand = [ist["sito"],
            f"https://{'www.' + nudo if host == nudo else nudo}/",
            f"http://{host}/"]
    cod = (ist.get("codice") or "").lower()
    if re.fullmatch(r"[a-z]{4}[0-9a-z]{6}", cod):
        # molte scuole sono passate al dominio <codice>.edu.it
        cand += [f"https://www.{cod}.edu.it/", f"https://{cod}.edu.it/"]
    if not re.search(r"\.[a-z]{2,}$", nudo):     # dominio senza finale (es. 'www.scuolaxyz')
        cand += [f"https://{host}.it/", f"https://{nudo}.edu.it/"]
    base = re.sub(r"\.(gov\.it|it|eu|org|net|com|info)$", "", nudo)
    if not nudo.endswith(".edu.it") and "." in nudo:
        cand.append(f"https://www.{base}.edu.it/")
    visti, out = set(), []
    for c in cand:
        if c not in visti:
            visti.add(c)
            out.append(c)
    return out


# quale motivo mostrare se nessun indirizzo funziona: il piu' informativo, non l'ultimo provato
# (prima "ConnectionError" dell'ultima variante copriva un 403 del sito vero)
PRIORITA_ERRORE = ["HTTP 403", "HTTP 401", "HTTP 429", "HTTP 503", "HTTP 5xx", "HTTP 4xx", "non html",
                   "SSLError", "ReadTimeout", "ConnectTimeout", "TooManyRedirects", "ConnectionError"]


def _rango(err):
    e = err if err in PRIORITA_ERRORE else (err[:6] + "xx" if err.startswith("HTTP ") else err)
    return PRIORITA_ERRORE.index(e) if e in PRIORITA_ERRORE else len(PRIORITA_ERRORE)


def apri_home(ist):
    errori = []
    for url in alternative(ist):
        if server_chiuso(url):
            errori.append(_motivo_chiuso.get(_server(url), "HTTP 403"))
            continue
        try:
            res = scarica(url)
            if res is not None:
                return res, None
            errori.append(getattr(_ultima_risposta, "stato", None) or "home non raggiungibile")
        except BloccatoRobots:
            return None, "robots"
        except requests.exceptions.SSLError:
            errori.append("SSLError")
        except requests.RequestException as e:
            errori.append(type(e).__name__)
    if not errori:
        return None, "home non raggiungibile"
    return None, min(errori, key=_rango)


GIORNI_ASSENZA = 3  # giorni in cui un interpello sparito dalla prima pagina dell'albo resta ancora in elenco
PAGINE_LETTE = set()  # pagine albo lette in questo giro: un interpello che non c'e' piu' e' stato tolto dalla scuola
_conosciuti = None


def conosciuto(id_):
    """True se l'interpello era gia' in elenco: resta finche' la scuola lo pubblica, anche se la data e' vecchia."""
    global _conosciuti
    if _conosciuti is None:
        try:
            _conosciuti = {a["id"] for a in json.loads(INTERPELLI.read_text(encoding="utf-8")) if "id" in a}
        except (FileNotFoundError, json.JSONDecodeError):
            _conosciuti = set()
    return id_ in _conosciuti



def estrai(pagine, ist, solo_interpelli=False):
    """Dalle pagine lette ricava (avvisi per esperti, interpelli)."""
    import interpelli as ip_mod
    esperti, interp = [], []
    for url_pagina, soup in pagine:
        PAGINE_LETTE.add(url_pagina)
        for a in soup.find_all("a", href=True):
            if in_menu(a):
                continue
            link = urljoin(url_pagina, a["href"])
            testo = testo_link(a) + " " + link
            titolo = titolo_pulito(a)
            if len(titolo) < 12:
                continue
            base = {
                "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                "titolo": titolo,
                "link": link,
                "pagina_albo": url_pagina,
                "scuola": ist["nome"],
                "codice": ist["codice"],
                "comune": ist["comune"],
                "provincia": ist["provincia"],
                "regione": ist["regione"],
                "data_atto": data_piu_recente(testo)[0],
            }
            nome_file = urlparse(link).path.rsplit("/", 1)[-1]
            ip = ip_mod.classifica(testo, titolo + " " + nome_file)
            if ip:
                if recente(testo) or ip.get("scadenza") or conosciuto(base["id"]):
                    interp.append({**base, **ip, "titolo": ip_mod.pulisci(titolo)})
                continue
            if ip_mod.RE_INTERPELLO.search(titolo):
                continue  # interpello generico/menu: non e' nemmeno un avviso per esperti
            if solo_interpelli:
                continue
            cat = classifica(testo)
            if cat:
                esperti.append({**base, "categoria": cat[0], "categoria_label": cat[1]})
    return esperti, interp


ALBI_NOTI = {}          # codice scuola -> pagine albo trovate nei giri precedenti (data/albi.json)
ERRORI_SOTTOPAGINE = collections.Counter()


def scarica_sottopagina(url):
    """Come scarica(), ma con un secondo tentativo: molti siti scolastici sono sugli stessi
    server condivisi e ogni tanto rifiutano una richiesta se ne arrivano tante insieme."""
    if server_chiuso(url):
        ERRORI_SOTTOPAGINE["server che rifiuta"] += 1
        return None
    for tentativo in (1, 2):
        try:
            return scarica(url)
        except BloccatoRobots:
            return None
        except (requests.ConnectionError, requests.Timeout) as e:
            ERRORI_SOTTOPAGINE[type(e).__name__] += 1
            if tentativo == 1:
                time.sleep(3)
        except requests.RequestException as e:
            ERRORI_SOTTOPAGINE[type(e).__name__] += 1
            return None
    return None


def _dominio(u):
    return (urlparse(u if "://" in u else "https://" + u).hostname or "").lower().removeprefix("www.")


ERRORI_PASSEGGERI = {"ConnectionError", "ConnectTimeout", "ReadTimeout"}


def scansiona(ist):
    """Ritorna (avvisi trovati, errore o None, info per il report di copertura)."""
    trovati, errore = [], None
    info = {"url": None, "albo": 0, "interpelli": [], "albi": []}
    albo_letti = 0
    if tempo_scaduto():
        return trovati, "tempo", info
    try:
        res, err = apri_home(ist)
        if res is None:
            # Il sito della scuola non risponde o rifiuta le visite, ma l'albo ufficiale spesso e' su un altro
            # servizio pubblico (Nuvola, Argo...) che risponde normalmente: si legge quello. Il sito non si forza.
            casa = {_dominio(u) for u in [ist["sito"], *alternative(ist)]}
            pagine = []
            for href in [u for u in ALBI_NOTI.get(ist["codice"] or ist["sito"], []) if _dominio(u) not in casa][:MAX_PAGINE_ALBO]:
                r = scarica_sottopagina(href)
                if r:
                    pagine.append(r)
                time.sleep(0.5)
            if not pagine:
                return trovati, err, info
            trovati, info["interpelli"] = estrai(pagine, ist)
            info["url"], info["albo"] = pagine[0][0], len(pagine)
            return trovati, None, info  # info["albi"] resta vuoto: main() conserva le pagine gia' note
        home_url, home = res
        info["url"] = home_url
        pagine = [(home_url, home)]
        visti = {home_url}
        for a in home.find_all("a", href=True):
            if len(pagine) > MAX_PAGINE_ALBO:
                break
            href = urljoin(home_url, a["href"])
            if href in visti or not href.startswith("http"):
                continue
            if RE_LINK_ALBO.search(a.get_text(" ", strip=True)) or RE_LINK_ALBO.search(a["href"]):
                visti.add(href)
                r = scarica_sottopagina(href)
                if r:
                    pagine.append(r)
                    if RE_LINK_ALBO.search(r[0]) or RE_LINK_ALBO.search(a.get_text(" ", strip=True)):
                        albo_letti += 1
                time.sleep(0.5)
        if albo_letti == 0:
            # la home non ha dato link all'albo (sito lento, menu caricato in modo diverso...):
            # riprova con le pagine albo trovate nei giri precedenti
            for href in ALBI_NOTI.get(ist["codice"] or ist["sito"], [])[1:MAX_PAGINE_ALBO + 1]:
                if href in visti:
                    continue
                visti.add(href)
                r = scarica_sottopagina(href)
                if r:
                    pagine.append(r)
                    albo_letti += 1
                time.sleep(0.5)
        trovati, info["interpelli"] = estrai(pagine, ist)
        info["albi"] = [u for u, _ in pagine]
    except requests.RequestException as e:
        errore = type(e).__name__
    except Exception as e:  # una scuola rotta non deve fermare tutto
        errore = "errore: " + type(e).__name__
    info["albo"] = albo_letti
    return trovati, errore, info


MOTIVI = {
    "ConnectionError": "indirizzo inesistente o sito spento",
    "InvalidURL": "indirizzo non valido",
    "errore: LocationParseError": "indirizzo non valido",
    "SSLError": "certificato di sicurezza del sito non valido",
    "ConnectTimeout": "il sito non risponde (troppo lento)",
    "ReadTimeout": "il sito non risponde (troppo lento)",
    "TooManyRedirects": "il sito rimanda all'infinito ad altre pagine",
    "home non raggiungibile": "il sito risponde con un errore o blocca le visite automatiche",
    "tempo": "non ancora letta: il giro e' finito prima",
    "robots": "la scuola ha chiesto di non comparire su questo sito",
    "HTTP 403": "il sito blocca le visite automatiche (errore 403)",
    "HTTP 401": "il sito chiede una password",
    "HTTP 429": "il sito limita le visite troppo frequenti (errore 429)",
    "HTTP 404": "la pagina indicata nell'anagrafe non esiste più (errore 404)",
    "HTTP 503": "il sito è temporaneamente non disponibile (errore 503)",
    "HTTP 509": "il sito ha esaurito il traffico concesso dal suo hosting (errore 509)",
    "non html": "all'indirizzo non c'è una pagina web (es. un file)",
}


def voce_copertura(ist, err, info, n_avvisi):
    if err or not info["url"]:
        esito, motivo = "err", MOTIVI.get(err) or (f"il sito risponde con un errore ({err})" if str(err).startswith("HTTP ") else "errore tecnico del sito")
    elif info["albo"] == 0:
        esito, motivo = "home", "sito raggiunto, ma la sezione albo/bandi non è stata trovata"
    else:
        esito, motivo = "ok", ""
    return {"c": ist["codice"], "n": ist["nome"], "m": ist["comune"], "p": ist["provincia"],
            "r": ist["regione"], "s": info["url"] or ist["sito"], "e": esito, "x": motivo,
            "a": n_avvisi}


# ---------------------------------------------------------------- telegram
def pubblica_telegram(sezione, elementi):
    try:
        import telegram
        telegram.pubblica(sezione, elementi, DATA, SITO_URL)
    except Exception as e:  # Telegram non deve mai bloccare l'aggiornamento
        print(f"  [telegram] errore: {type(e).__name__}: {e}")
    try:  # avvisi personali in privato a chi si e' iscritto al bot
        import iscrizioni
        iscrizioni.notifica(sezione, elementi, DATA, os.environ.get("TELEGRAM_BOT_TOKEN", ""), SITO_URL)
    except Exception as e:
        print(f"  [avvisi personali] errore: {type(e).__name__}: {e}")


# ---------------------------------------------------------------- main
def main():
    oggi = dt.date.today().isoformat()
    istituti = carica_istituti()
    if not istituti:
        print("Nessun istituto: carica data/scuole.csv (vedi README).")
        sys.exit(0)
    print(f"Istituti da scansionare: {len(istituti)} (regione: {REGIONE})")
    # ordine diverso a ogni giro (se manca il tempo non restano fuori sempre le stesse): le scuole dello stesso hosting (spesso vicine nell'elenco) non arrivano tutte insieme
    __import__("random").Random(dt.datetime.now().isoformat()).shuffle(istituti)

    vecchi = {}
    if OUT.exists():
        try:
            vecchi = {a["id"]: a for a in json.loads(OUT.read_text(encoding="utf-8"))}
        except (json.JSONDecodeError, KeyError):
            vecchi = {}

    try:
        ALBI_NOTI.update({k: v.get("albi", []) for k, v in
                          json.loads((DATA / "albi.json").read_text(encoding="utf-8")).items()})
    except (FileNotFoundError, json.JSONDecodeError, AttributeError):
        pass

    try:
        prima_copertura = {(c["c"], c["n"]): c for c in
                           json.loads((DATA / "copertura.json").read_text(encoding="utf-8"))["scuole"]}
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        prima_copertura = {}

    trovati, errori = {}, 0
    tipi_errore = collections.Counter()
    with cf.ThreadPoolExecutor(max_workers=THREADS) as ex:
        copertura, tutti_interpelli, albi = [], [], {}
        ritenta = []

        def risultati():
            for ist, esito in zip(istituti, ex.map(scansiona, istituti)):
                if esito[1] in ERRORI_PASSEGGERI:
                    ritenta.append((ist, esito))  # rete o server in difficolta': si riprova a fine giro
                else:
                    yield ist, esito
            if ritenta:
                print(f"  secondo tentativo per {len(ritenta)} scuole che non rispondevano")
                salve = 0
                for (ist, prima), dopo in zip(ritenta, ex.map(scansiona, [x[0] for x in ritenta])):
                    salve += not dopo[1]
                    yield ist, dopo
                print(f"  recuperate {salve}")

        for i, (ist, (items, err, info)) in enumerate(risultati(), 1):
            tutti_interpelli.extend(info.get("interpelli", []))
            chiave_albi = ist["codice"] or ist["sito"]
            if len(info.get("albi") or []) <= 1 and len(ALBI_NOTI.get(chiave_albi, [])) > 1:
                # giro andato male per questa scuola: non dimenticare le pagine albo note
                albi[chiave_albi] = {**ist, "albi": ALBI_NOTI[chiave_albi]}
            elif info.get("albi"):
                albi[chiave_albi] = {**ist, "albi": info["albi"]}
            if err:
                tipi_errore[err] += 1
            if err == "tempo" and (ist["codice"], ist["nome"]) in prima_copertura:
                voce = prima_copertura[(ist["codice"], ist["nome"])]  # non letta: resta l'esito del giro prima
                errori += voce["e"] == "err"
                copertura.append(voce)
                continue
            errori += bool(err)
            copertura.append(voce_copertura(ist, err, info, len({x["id"] for x in items})))
            for it in items:
                trovati.setdefault(it["id"], it)
            if i % 100 == 0:
                print(f"  {i}/{len(istituti)} – avvisi finora: {len(trovati)}")
    print(f"  server che rifiutano le visite (quante volte messi in pausa): {dict(_volte_chiuso)}")
    print(f"  scuole saltate per mancanza di tempo: {tipi_errore.get('tempo', 0)}; durata {(time.monotonic() - _inizio) / 60:.0f} min")
    print(f"  errori sulle pagine interne (dopo il secondo tentativo conta 1 per tentativo): {dict(ERRORI_SOTTOPAGINE)}")

    nuovi = []
    for id_, it in trovati.items():
        if id_ in vecchi:
            it["trovato_il"] = vecchi[id_].get("trovato_il", oggi)
        else:
            it["trovato_il"] = oggi
            nuovi.append(it)
        it["visto_il"] = oggi

    limite = (dt.date.today() - dt.timedelta(days=GIORNI_CONSERVAZIONE)).isoformat()
    # tiene anche gli avvisi non piu' visti (scuole irraggiungibili oggi), finche' recenti
    for id_, it in vecchi.items():
        if (id_ not in trovati and it.get("trovato_il", oggi) >= limite
                and len(it.get("titolo", "").strip()) >= 12
                and classifica(it.get("titolo", "") + " " + it.get("link", ""))):  # riapplica le regole aggiornate
            trovati[id_] = it
    try:  # titoli leggibili, via moduli, anni passati e doppioni
        import pulizia
        puliti, via = pulizia.pulisci(list(trovati.values()), oggi, classifica)
        trovati = {a["id"]: a for a in puliti}
        print(f"Pulizia avvisi: {len(trovati)} tenuti, scartati {dict(via)}")
    except Exception as e:
        print(f"  [avvisi] pulizia non riuscita: {type(e).__name__}: {e}")
    try:  # scadenza dal titolo o dal documento; gli avvisi gia' scaduti si tolgono
        import scadenze
        lista = list(trovati.values())
        scadenze.completa(lista, SESSION, DATA, oggi, nome_cache="scadenze_avvisi.json", massimo=1000, avvisi=True)
        scaduti = [k for k, it in trovati.items() if it.pop("vecchio", False) or (it.get("scadenza") and it["scadenza"] < oggi)]
        for k in scaduti:
            del trovati[k]
        print(f"Avvisi esperti gia' scaduti tolti: {len(scaduti)}")
    except Exception as e:
        print(f"  [avvisi] scadenze non lette: {type(e).__name__}: {e}")
    nuovi = [it for id_, it in trovati.items() if id_ not in vecchi]  # solo quelli rimasti dopo la pulizia
    tutti = sorted(trovati.values(), key=lambda a: (a["trovato_il"], a["scuola"]), reverse=True)

    try:
        import geo
        geo.aggiungi_coordinate(tutti, DATA, UA)
    except Exception as e:  # la mappa non deve mai bloccare l'aggiornamento
        print(f"  [mappa] coordinate non aggiunte: {type(e).__name__}: {e}")
    OUT.write_text(json.dumps(tutti, ensure_ascii=False, indent=1), encoding="utf-8")
    copertura.sort(key=lambda c: (c["r"], c["p"], c["n"]))
    (DATA / "copertura.json").write_text(
        json.dumps({"aggiornato": oggi, "scuole": copertura}, ensure_ascii=False, separators=(",", ":")),
        encoding="utf-8")
    esiti = collections.Counter(c["e"] for c in copertura)
    STATO.write_text(json.dumps({
        "aggiornato": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "istituti_scansionati": len(istituti),
        "istituti_non_raggiungibili": errori,
        "avvisi_totali": len(tutti),
        "nuovi_oggi": len(nuovi),
        "regione": REGIONE,
        "tipi_errore": dict(tipi_errore.most_common()),
        "copertura": {"albo_letto": esiti["ok"], "albo_non_trovato": esiti["home"],
                      "non_raggiungibili": esiti["err"]},
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Fatto: {len(tutti)} avvisi ({len(nuovi)} nuovi), {errori} scuole non raggiungibili")
    try:
        import pagine
        n = pagine.genera(tutti, ROOT, SITO_URL, oggi)
        print(f"Pagine statiche generate: {n}")
    except Exception as e:  # le pagine SEO non devono mai bloccare l'aggiornamento
        print(f"  [pagine] generazione fallita: {type(e).__name__}: {e}")
    pubblica_telegram("esperti", tutti)
    (DATA / "albi.json").write_text(json.dumps(albi, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    salva_interpelli(unisci_fonti(tutti_interpelli, leggi_usp()[0] + leggi_piemonte() + leggi_mim_lombardia()), len(istituti), completo=True)


# ---------------------------------------------------------------- interpelli
INTERPELLI = DATA / "interpelli.json"


RE_CHIUSURA = re.compile(r"(?i)^[\W\d]*(?:avviso (?:di )?)?(?:chiusura|annullamento|revoca|esito)\b.{0,25}\binterpell|^(?:(?!\binterpello\b).)*?\bchiusura interpello\b")


def salva_interpelli(trovati_lista, n_scuole, completo):
    import interpelli as ip_mod
    oggi = dt.date.today().isoformat()
    try:
        vecchi = {a["id"]: a for a in json.loads(INTERPELLI.read_text(encoding="utf-8"))}
    except (FileNotFoundError, json.JSONDecodeError, KeyError):
        vecchi = {}
    trovati = {}
    for it in trovati_lista:
        it["trovato_il"] = vecchi.get(it["id"], {}).get("trovato_il", oggi)
        trovati.setdefault(it["id"], it)
    nuovi = [it for id_, it in trovati.items() if id_ not in vecchi]
    for id_, it in vecchi.items():  # scuole non lette in questo giro: li tiene finche' validi
        nome_file = urlparse(it.get("link", "")).path.rsplit("/", 1)[-1]
        if id_ not in trovati and it.get("pagina_albo") in PIEMONTE_LETTI:
            continue  # l'USR Piemonte non lo da' piu' come aperto (chiuso o cancellato): il dettaglio sarebbe vuoto
        if id_ not in trovati and it.get("pagina_albo") in PAGINE_LETTE:
            # la prima pagina dell'albo e' stata letta e l'interpello non c'e' piu': cancellato dalla scuola
            # o scivolato in pagina 2. Resta ancora qualche giorno, poi esce (se non e' scaduto prima)
            it.setdefault("assente_dal", oggi)
            if (dt.date.fromisoformat(oggi) - dt.date.fromisoformat(it["assente_dal"])).days >= GIORNI_ASSENZA:
                continue
        if id_ not in trovati and ip_mod.classifica(it.get("titolo", ""), it.get("titolo", "") + " " + nome_file):
            trovati[id_] = it
    try:  # scadenza letta dal documento per chi non la ha nel titolo
        import scadenze
        scadenze.completa(list(trovati.values()), SESSION, DATA, oggi)
    except Exception as e:
        print(f"  [interpelli] scadenze dai documenti non lette: {type(e).__name__}: {e}")
    aggiorna_pagine_interpelli(trovati_lista, oggi)  # prima delle correzioni: la pagina e' della scuola che la pubblica
    try:
        import attribuzione
        if not _ist_per_codice:
            _ist_per_codice.update({i["codice"]: i for i in carica_istituti() if i.get("codice")})
        attribuzione.prepara(_ist_per_codice.values())
        correggi = attribuzione.correggi
    except Exception as e:
        print(f"  [interpelli] scuole non riconosciute dai titoli: {type(e).__name__}: {e}")
        correggi = lambda it: it
    for it in {**vecchi, **trovati}.values():
        correggi(rilocalizza(it))
    validi = togli_doppioni([it for it in trovati.values()
                             if ip_mod.ancora_valido(it) and not RE_CHIUSURA.search(it.get("titolo", ""))])
    validi.sort(key=lambda a: (a.get("scadenza") or "9999", a["trovato_il"]))
    try:
        import geo
        geo.aggiungi_coordinate(validi, DATA, UA)
    except Exception as e:
        print(f"  [interpelli] coordinate non aggiunte: {type(e).__name__}: {e}")
    INTERPELLI.write_text(json.dumps(validi, ensure_ascii=False, indent=1), encoding="utf-8")
    chiusi = []
    try:  # quelli usciti dalla lista, per le pagine di classe e provincia
        import archivio
        scaduti = [it for it in trovati.values() if it.get("scadenza") and it["id"] not in vecchi]
        chiusi = archivio.aggiorna(DATA, [it for it in scaduti + list(vecchi.values()) if not RE_CHIUSURA.search(it.get("titolo", ""))],
                                   validi, oggi)
    except Exception as e:
        print(f"  [interpelli] archivio dei chiusi non aggiornato: {type(e).__name__}: {e}")
    try:  # pagine statiche per provincia e classe (SEO): non devono mai bloccare l'aggiornamento
        import pagine
        nomi = json.loads((DATA / "classi_concorso.json").read_text(encoding="utf-8"))
        tot, cambiate = pagine.genera_interpelli(validi, ROOT, SITO_URL, oggi, nomi, chiusi)
        print(f"Pagine interpelli: {tot} ({cambiate} aggiornate)")
    except Exception as e:
        print(f"  [pagine] interpelli: generazione fallita: {type(e).__name__}: {e}")
    pubblica_telegram("interpelli", validi)
    (DATA / "interpelli_stato.json").write_text(json.dumps({
        "aggiornato": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "giro": "completo" if completo else "rapido",
        "scuole_controllate": n_scuole,
        "interpelli": len(validi),
        "nuovi": len(nuovi),
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"Interpelli: {len(validi)} aperti ({len(nuovi)} nuovi)")


# ---------------------------------------------------------------- USP
# nome della scuola nel titolo: sigle e parole tipiche, a inizio parola
RE_SCUOLA_TITOLO = re.compile(
    r"(?:^|[–\-|:,]\s*|\bc/o\s+|\bpresso\s+(?:l['’])?)"
    r"((?:I\.\s?C\.|IC|I\.\s?I\.\s?S\.(?:\s?S\.)?|IIS|IISS|ITIS|ITI|ITC|ITT|ITE|ITET|IPSIA|IPSEOA|IPSSAR|ISIS|CPIA|D\.\s?D\.|"
    r"Istituto|"
    r"Liceo|Convitto|Circolo Didattico|Educandato|Primo IC|Secondo IC|\d+°?\s?I\.?C\.?)\b[^–|,;()]{2,60})",
    re.I)
RE_SIGLA = re.compile(r"\(([A-Z]{2})\)")
RE_LINK_NAVIGAZIONE = re.compile(r"/(tag|category|categoria|argomento|author|page)/", re.I)


def province_regioni():
    mappa = {}
    for path in DATA.glob("scuole*.csv"):
        raw = path.read_bytes().decode("utf-8-sig", errors="replace")
        delim = ";" if raw[:2000].count(";") > raw[:2000].count(",") else ","
        for row in csv.DictReader(io.StringIO(raw), delimiter=delim):
            p, r = _col(row, "PROVINCIA").title(), _col(row, "REGIONE").title()
            if p and r:
                mappa.setdefault(p.lower(), (p, re.sub(r"\bD'", "d'", r)))
    return mappa


RE_CODICE_SCUOLA = re.compile(r"\b[A-Z]{2}[A-Z]{2}[0-9A-Z]{5}[0-9A-Z]\b")
_ist_per_codice = {}


def leggi_tabella_usp(soup, url_pagina, provincia, regione):
    """Pagine degli uffici fatte a tabella (es. Arezzo): data | codice scuola | scuola | classe | LINK."""
    import interpelli as ip_mod
    if not _ist_per_codice:
        _ist_per_codice.update({i["codice"]: i for i in carica_istituti() if i.get("codice")})
    out, oggi = [], dt.date.today()
    for t in soup.find_all("table"):
        intest = re.sub(r"\s+", " ", (t.find("tr") or t).get_text(" ", strip=True)).lower()
        if "meccanografico" not in intest and "classe di concorso" not in intest:
            continue
        for tr in t.find_all("tr")[1:]:
            celle = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in tr.find_all(["td", "th"])]
            testo = " | ".join(celle)
            m = RE_CODICE_SCUOLA.search(testo)
            a = tr.find("a", href=True)
            if not m or not a:
                continue
            data = _data_it(testo)
            if data and (oggi - dt.date.fromisoformat(data)).days > 10:
                continue
            codice = m.group(0)
            ist = _ist_per_codice.get(codice, {})
            cdc = ip_mod.classi_concorso(testo)
            altre = [c for c in celle if c and c != codice and not _data_it(c) and c.upper() != "LINK"]
            nome = ist.get("nome") or (altre[0].title() if altre else codice)
            titolo = f"Interpello {', '.join(cdc) if cdc else ''} – {nome}".replace("Interpello  –", "Interpello –")
            ip = ip_mod.classifica(testo + " interpello", titolo) or {}
            link = urljoin(url_pagina, a["href"])
            out.append({
                "id": hashlib.sha1((link + codice + testo).encode()).hexdigest()[:16],
                "titolo": titolo, "link": link, "pagina_albo": url_pagina,
                "scuola": nome, "codice": codice, "comune": ist.get("comune", ""),
                "provincia": ist.get("provincia") or provincia, "regione": ist.get("regione") or regione,
                "data_atto": data, "fonte": "USP",
                "classi": cdc, "sostegno": ip.get("sostegno", any(c.startswith("AD") for c in cdc)),
                "gradi": ip.get("gradi", []), "scadenza": ip.get("scadenza"), "ata": ip.get("ata"),
            })
    return out


def leggi_usp():
    """Interpelli dalle pagine degli Uffici scolastici provinciali (data/usp.csv)."""
    import interpelli as ip_mod
    try:
        righe = list(csv.DictReader(io.StringIO((DATA / "usp.csv").read_text(encoding="utf-8")), delimiter=";"))
    except FileNotFoundError:
        return [], []
    pr = province_regioni()
    trovati, stato, visti = [], [], set()
    for riga in righe:
        url, prov_testo = riga["url"].strip(), riga["provincia"].strip()
        if not url or url in visti:
            continue
        visti.add(url)
        prima = prov_testo.split("/")[0].strip()
        provincia, regione = pr.get(prima.lower(), (prima, ""))
        esito = {"provincia": prov_testo, "url": url, "esito": "ok", "interpelli": 0}
        try:
            r = scarica(url)
            if not r:
                esito["esito"] = "pagina non leggibile"
            else:
                url_pagina, soup = r
                PAGINE_LETTE.add(url_pagina)
                da_tabella = leggi_tabella_usp(soup, url_pagina, provincia, regione)
                trovati += da_tabella
                esito["interpelli"] += len(da_tabella)
                for a in soup.find_all("a", href=True):
                    if in_menu(a):
                        continue
                    link = urljoin(url_pagina, a["href"])
                    if RE_LINK_NAVIGAZIONE.search(urlparse(link).path):
                        continue
                    titolo = ip_mod.pulisci(titolo_pulito(a))
                    if len(titolo) < 15:
                        continue
                    testo = testo_link(a) + " " + link
                    nome_file = urlparse(link).path.rsplit("/", 1)[-1]
                    ip = ip_mod.classifica(testo, titolo + " " + nome_file)
                    if not ip or not (recente(testo) or ip.get("scadenza")
                                      or conosciuto(hashlib.sha1(link.encode()).hexdigest()[:16])):
                        continue
                    m = RE_SCUOLA_TITOLO.search(titolo)
                    prov_it, reg_it = provincia, regione
                    sig = [x for x in RE_SIGLA.findall(titolo) if x in SIGLE_PROVINCE]
                    if sig:  # alcuni uffici ripubblicano interpelli di altre province
                        prov_it, reg_it = pr.get(SIGLE_PROVINCE[sig[-1]].lower(), (SIGLE_PROVINCE[sig[-1]], ""))
                    trovati.append({
                        "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                        "titolo": titolo, "link": link, "pagina_albo": url_pagina,
                        "scuola": (m.group(1).strip(" .") if m else f"Ufficio scolastico di {prov_testo}"),
                        "codice": "", "comune": "", "provincia": prov_it, "regione": reg_it,
                        "data_atto": data_piu_recente(testo)[0], "fonte": "USP", **ip,
                    })
                    esito["interpelli"] += 1
        except BloccatoRobots:
            esito["esito"] = "l'ufficio ha chiesto di non comparire su questo sito"
        except requests.RequestException as e:
            esito["esito"] = MOTIVI.get(type(e).__name__, type(e).__name__)
        stato.append(esito)
        time.sleep(0.5)
    (DATA / "usp_stato.json").write_text(json.dumps(stato, ensure_ascii=False, indent=1), encoding="utf-8")
    ok = sum(1 for e in stato if e["interpelli"])
    print(f"USP: {len(stato)} pagine, {ok} con interpelli, {len(trovati)} interpelli")
    return trovati, stato


# ---- Lombardia: gli uffici provinciali pubblicano gli interpelli sul portale del Ministero (mim.gov.it/web/<ufficio>)
MIM_LOMBARDIA = {"bergamo": "Bergamo", "brescia": "Brescia", "como": "Como", "cremona": "Cremona", "lecco": "Lecco",
                 "lodi": "Lodi", "mantova": "Mantova", "milano": "Milano", "monza-brianza": "Monza e della Brianza",
                 "pavia": "Pavia", "sondrio": "Sondrio", "varese": "Varese"}
MIM_VISTI = DATA / "mim_visti.json"
MESI_IT = {m: i for i, m in enumerate(("gennaio febbraio marzo aprile maggio giugno luglio agosto settembre "
                                         "ottobre novembre dicembre").split(), 1)}


RE_POSTO_TESTO = re.compile(r"(?i)interpell|supplenz|\bpost[oi]\b|sostegno|classe di concorso|cattedra")
RE_NOME_SCUOLA = re.compile(r"(?i)^\W*(?:I\.?\s?C\.?|I\.?\s?I\.?\s?S\.?|I\.?\s?S\.?|IPSIA|ITIS|ITAS|C\.?P\.?I\.?A\.?|istituto|liceo|scuola|convitto|omnicomprensivo)[\s\"“«.]")


def _posti_da_testo(testo):
    """'1 posto comune, scuola primaria' -> EEEE; 'sostegno infanzia e primaria' -> ADAA, ADEE."""
    t = testo.lower()
    if re.search(r"inglese|motoria|montessori|\bata\b|alternativ", t):
        return []  # posti particolari: hanno un codice loro, meglio nessuno che uno sbagliato
    gradi = [g for g, ok in (("infanzia", "infanzia" in t), ("primaria", "primaria" in t),
                             ("i", re.search(r"(\bi|primo|1°) grado", t)),
                             ("ii", re.search(r"(\bii|secondo|2°) grado", t))) if ok]
    out = []
    if re.search(r"post[oi] comun[ei]|post[oi]\W+(?:di )?(?:infanzia|primaria) comun|tipologia di posto: comune", t):
        out += [{"infanzia": "AAAA", "primaria": "EEEE"}[g] for g in gradi if g in ("infanzia", "primaria")]
    if "sostegno" in t:
        out += [{"infanzia": "ADAA", "primaria": "ADEE", "i": "ADMM", "ii": "ADSS"}[g] for g in gradi]
    return out


def _mim_scuola_e_posto(etichetta, testo, nome_prov):
    """(scuola, comune, descrizione del posto). Di solito l'etichetta e' la scuola e il testo il posto;
    Cremona e Monza fanno il contrario, Varese mette tutto nell'etichetta."""
    etichetta, testo = etichetta.strip(), testo.strip(" .")
    ufficio = f"Ufficio scolastico di {nome_prov}"
    m = re.match(r"(?i)interpello\s+[-–]\s+(.+)$", etichetta)
    if m and RE_NOME_SCUOLA.search(re.sub(r"^[A-Z0-9]{10}\s*[-–]\s*", "", m.group(1)) + " ") and testo:
        return re.sub(r"^[A-Z0-9]{10}\s*[-–]\s*", "", m.group(1)), "", testo[:1].upper() + testo[1:]  # Como
    if RE_POSTO_TESTO.search(etichetta) and RE_NOME_SCUOLA.search(testo) and not RE_POSTO_TESTO.search(testo):
        m = re.search(r"(?i)[\s.\-–]*(scadenza\b.*)$", testo)
        nome = (testo[:m.start()] if m else testo).strip(" .-")
        parti = re.split(r"\s+[-–]\s+|\s+di\s+(?=[A-Z])", nome)
        comune = parti[-1] if len(parti) > 1 else ""
        return nome, comune, etichetta + (f". {m.group(1)}" if m else "")
    if not testo:
        m = RE_CODICE_SCUOLA.search(etichetta)
        ist = None
        if m:
            if not _ist_per_codice:
                _ist_per_codice.update({i["codice"]: i for i in carica_istituti() if i.get("codice")})
            ist = _ist_per_codice.get(m.group(0))
        descr = re.sub(r"^[\s\-–]+", "", etichetta.replace(m.group(0), "", 1)) if m else etichetta
        return (ist["nome"], ist["comune"], descr) if ist else (ufficio, "", descr)
    scuola, sep, comune = etichetta.partition(" - ")
    descr = re.sub(r"^Si pubblica(?:no)?\s+(?:l['’]\s*|la |il |gli |le )?", "", testo).strip()
    descr = descr[:1].upper() + descr[1:]
    if not sep and RE_POSTO_TESTO.search(etichetta):  # etichetta generica: scuola e comune dalla descrizione
        m = re.search(r"\bdell['’]\s*([^,;]{4,80}?)\s*(?:,|;|$)", descr) or RE_SCUOLA_TITOLO.search(descr)
        scuola = m.group(1).strip(" .") if m else ufficio
        mc = re.search(r"\b(?:di|a)\s+([A-Z][\w'’]+(?:\s+(?:di|del|sul|al|[A-Z][\w'’]+))*)\s*(?:,|\(|$)", descr)
        comune = mc.group(1) if mc else ""
    return scuola, comune, descr


def leggi_mim_lombardia():
    """Ogni voce dell'elenco e' una pagina con scuola, posto e date: si legge una volta sola (cache)."""
    import interpelli as ip_mod
    pr = province_regioni()
    oggi = dt.date.today()
    try:
        visti = json.loads(MIM_VISTI.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        visti = {}
    trovati, stato = [], []
    for slug, nome_prov in MIM_LOMBARDIA.items():
        provincia, regione = pr.get(nome_prov.lower(), (nome_prov, "Lombardia"))
        url = f"https://www.mim.gov.it/web/{slug}/interpelli-ricerca-supplenti"
        esito = {"provincia": nome_prov, "url": url, "esito": "ok", "interpelli": 0}
        try:
            r = scarica(url)
            if not r:
                esito["esito"] = "pagina non leggibile"
                stato.append(esito)
                continue
            url_pagina, soup = r
            PAGINE_LETTE.add(url_pagina)
            voci = []
            for a in soup.find_all("a", href=True):
                link = urljoin(url_pagina, a["href"]).split("?")[0]
                if f"/web/{slug}/-/" in link and link not in [v[0] for v in voci]:
                    voci.append((link, " ".join(a.get_text(" ").split())))
            for link, etichetta in voci[:40]:
                if link not in visti:
                    try:
                        d = scarica(link)
                    except requests.RequestException:
                        continue
                    if not d:
                        continue
                    testo = " ".join(d[1].get_text(" ").split())
                    # "... Interpelli Ricerca Supplenti <titolo> <titolo> <descrizione>. Venerdì, 04 dicembre 2026 Interpello Categorie:"
                    m = re.search(re.escape(etichetta) + r"\s+" + re.escape(etichetta) + r"\s+(.*?)\s*(?:\w+,\s*)?(\d{1,2})\s+("
                                  + "|".join(MESI_IT) + r")\s+(20\d\d)", testo, re.I)
                    if not m:
                        visti[link] = {"no": 1, "il": oggi.isoformat()}
                        continue
                    data = dt.date(int(m.group(4)), MESI_IT[m.group(3).lower()], int(m.group(2))).isoformat()
                    visti[link] = {"t": etichetta, "d": m.group(1)[:400], "data": data, "il": oggi.isoformat()}
                v = visti[link]
                if v.get("no") or ((oggi - dt.date.fromisoformat(v["data"])).days > 15
                                   and not conosciuto(hashlib.sha1(link.encode()).hexdigest()[:16])):
                    continue
                tutto = v["t"] + " " + v["d"]
                if re.search(r"(?i)annullament|annulla\b|revoca", tutto) or not (
                        RE_POSTO_TESTO.search(tutto) or ip_mod.classi_concorso(tutto)):
                    continue  # annullamenti, oppure avvisi che non sono interpelli
                scuola, comune, descr = _mim_scuola_e_posto(v["t"], v["d"], nome_prov)
                titolo = descr if re.search(r"(?i)interpell", descr) else f"Interpello – {descr}"
                if titolo.lower().startswith("tabella riassuntiva") and (oggi - dt.date.fromisoformat(v["data"])).days > 4:
                    continue  # riepiloghi giornalieri (Bergamo): bastano gli ultimi
                ip = ip_mod.classifica(titolo, titolo) or {}
                cdc = ip.get("classi") or ip_mod.classi_concorso(descr)
                cdc = cdc or _posti_da_testo(descr)
                gradi = ip.get("gradi") or sorted({CDC_GRADI[c][0] for c in cdc if c in CDC_GRADI})
                trovati.append({
                    "id": hashlib.sha1(link.encode()).hexdigest()[:16],
                    "titolo": titolo[:220], "link": link, "pagina_albo": url_pagina,
                    "scuola": scuola.strip(), "codice": "", "comune": comune.strip().title(),
                    "provincia": provincia, "regione": regione, "data_atto": v["data"], "fonte": "USP",
                    "classi": cdc, "sostegno": ip.get("sostegno", any(c.startswith("AD") for c in cdc)),
                    "gradi": gradi, "scadenza": ip.get("scadenza"), "ata": ip.get("ata"),
                })
                esito["interpelli"] += 1
        except requests.RequestException as e:
            esito["esito"] = MOTIVI.get(type(e).__name__, type(e).__name__)
        stato.append(esito)
    limite = (oggi - dt.timedelta(days=60)).isoformat()
    visti = {k: v for k, v in visti.items() if v.get("il", "") >= limite}
    MIM_VISTI.write_text(json.dumps(visti, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(f"Lombardia (mim.gov.it): {len(trovati)} interpelli – " + ", ".join(f"{e['provincia']} {e['interpelli'] if e['esito'] == 'ok' else e['esito']}" for e in stato))
    return trovati


# ---- Piemonte: elenco ufficiale degli interpelli dell'USR, una tabella per provincia
PIEMONTE_AMBITI = {"al": "Alessandria", "at": "Asti", "bi": "Biella", "cn": "Cuneo", "no": "Novara",
                   "to": "Torino", "vb": "Verbano-Cusio-Ossola", "vc": "Vercelli"}
PIEMONTE_URL = "https://servizi.istruzionepiemonte.it/interpello{anno}/ric_interpello_ambito_{sigla}.php"
# elenchi provinciali letti in questo giro: per queste province vale solo cio' che l'USR dice ora "aperto"
PIEMONTE_LETTI = set()
CDC_GRADI = {"AAAA": ("infanzia", False), "EEEE": ("primaria", False), "ADAA": ("infanzia", True),
             "ADEE": ("primaria", True), "ADMM": ("secondaria I grado", True), "ADSS": ("secondaria II grado", True)}


def _data_it(t):
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", t or "")
    if not m:
        return None
    try:
        return dt.date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
    except ValueError:
        return None


def leggi_piemonte(istituti_per_codice=None):
    """Interpelli 'aperti' dalle tabelle di servizi.istruzionepiemonte.it (tutte le scuole statali piemontesi)."""
    import interpelli as ip_mod
    if istituti_per_codice is None:
        istituti_per_codice = {i["codice"]: i for i in carica_istituti() if i.get("codice")}
    oggi = dt.date.today()
    anni = [oggi.year, oggi.year + 1] if oggi.month >= 9 else [oggi.year, oggi.year - 1]
    trovati = []
    for sigla, provincia in PIEMONTE_AMBITI.items():
        soup = url = None
        for a in anni:
            try:
                r = scarica(PIEMONTE_URL.format(anno=a, sigla=sigla))
            except (requests.RequestException, BloccatoRobots):
                r = None
            if r and r[1].find("table"):
                url, soup = r
                break
        if not soup:
            print(f"  Piemonte {provincia}: elenco non raggiungibile")
            continue
        PIEMONTE_LETTI.add(url)
        n = 0
        for tr in soup.find_all("tr"):
            celle = tr.find_all("td")
            if len(celle) < 10:
                continue
            testi = [re.sub(r"\s+", " ", c.get_text(" ", strip=True)) for c in celle]
            codice, nome, cdc, cattedra, corso, durata, data_ip, _, stato, scad = testi[:10]
            if stato.lower() != "aperto":
                continue
            scadenza = _data_it(scad)
            if scadenza and scadenza < oggi.isoformat():
                continue
            prog = tr.find("input", attrs={"name": "progr"})
            sigla_cdc = cdc.split(" - ")[0].strip().upper()
            classi, gradi, sostegno = ([sigla_cdc] if re.fullmatch(r"[A-Z]{4}", sigla_cdc) else []), [], False
            if sigla_cdc in CDC_GRADI:
                g, sostegno = CDC_GRADI[sigla_cdc]
                gradi = [g]
            elif re.fullmatch(r"[A-B][A-Z0-9]\d{2}", sigla_cdc):
                classi = [sigla_cdc]
                gradi = ip_mod.classifica(cdc, cdc).get("gradi", []) if ip_mod.classifica(cdc, cdc) else []
            cattedra = re.sub(r"\s*(Interna|Esterna|Spezzone|Cattedra)\s*$", "", cattedra).strip() or cattedra
            if cattedra.lower() in ("interna", "esterna"):
                cattedra = "cattedra " + cattedra.lower()
            descr = cdc.split(" - ", 1)[-1].strip().capitalize()
            durata = re.sub(r"(\d{4})-(\d{2})-(\d{2})", lambda m: f"{m.group(3)}/{m.group(2)}/{m.group(1)}", durata)
            durata = durata.lower()
            titolo = (f"Interpello {descr}" if sigla_cdc in CDC_GRADI else f"Interpello {sigla_cdc} {descr}") \
                + f" – {cattedra}, {durata}"
            ist = istituti_per_codice.get(codice, {})
            chiave = f"{url}#interpello-{prog['value'] if prog else codice + data_ip + sigla_cdc}"
            m_anno = re.search(r"interpello(\d{4})", url)
            # il dettaglio si apre solo con un modulo POST: la nostra pagina apri-piemonte.html lo invia
            link = (f"{SITO_URL or 'https://lascuolacerca.it/'}apri-piemonte.html"
                    f"?a={m_anno.group(1)}&p={prog['value']}") if (prog and m_anno) else chiave
            trovati.append({
                "id": hashlib.sha1(chiave.encode()).hexdigest()[:16],
                "titolo": titolo, "link": link, "pagina_albo": url,
                "scuola": ist.get("nome") or nome.title(), "codice": codice,
                "comune": ist.get("comune", ""), "provincia": ist.get("provincia") or provincia,
                "regione": "Piemonte", "data_atto": _data_it(data_ip), "fonte": "USP",
                "classi": classi, "sostegno": sostegno, "gradi": gradi, "scadenza": scadenza, "ata": None,
            })
            n += 1
        print(f"  Piemonte {provincia}: {n} interpelli aperti")
    return trovati


# ---- interpelli ripubblicati: "presso l'IIS X di Carbonia" -> provincia del Sud Sardegna
RE_PRESSO = re.compile(r"\bpresso\s+(?:l['’]\s*|la\s+|il\s+)?(.{3,90}?)\s+di\s+([A-ZÀ-Ý][\w'’À-ÿ]+(?:[ -][A-ZÀ-Ýa-z][\w'’À-ÿ]+){0,3}?)"
                       r"(?=\s*[.,;()\-–]|\s+\d|\s*$)")
CAPOLUOGHI_AMBIGUI = {"fermo", "prato", "massa", "lodi", "enna", "como", "asti", "terni", "sondrio"}
_geo_cache = {}


def _geo():
    if not _geo_cache:
        import geo
        _geo_cache["istat"] = geo.carica_istat(DATA)
        _geo_cache["norm"] = geo.norm
        _geo_cache["pr"] = {geo.norm(k): v for k, v in province_regioni().items()}
        cap = {geo.norm(v.split("-")[0].split(" e ")[0]): v for v in SIGLE_PROVINCE.values()}
        for citta, prov in {"Carbonia": "Sulcis Iglesiente", "Iglesias": "Sulcis Iglesiente", "Olbia": "Gallura Nord-Est Sardegna",
                            "Tempio Pausania": "Gallura Nord-Est Sardegna", "Sanluri": "Medio Campidano", "Tortoli": "Ogliastra",
                            "Lanusei": "Ogliastra", "Cesena": "Forli'-Cesena", "Forli": "Forli'-Cesena", "Urbino": "Pesaro e Urbino",
                            "Pesaro": "Pesaro e Urbino", "Andria": "Barletta-Andria-Trani", "Barletta": "Barletta-Andria-Trani",
                            "Trani": "Barletta-Andria-Trani", "Carrara": "Massa-Carrara", "Verbania": "Verbano-Cusio-Ossola",
                            "Monza": "Monza e della Brianza"}.items():
            cap[geo.norm(citta)] = prov
        _geo_cache["capoluoghi"] = cap
    return _geo_cache


def rilocalizza(it):
    """Se il titolo indica una scuola di un'altra provincia, sposta l'interpello li'."""
    g = _geo()
    titolo = it.get("titolo", "")
    nuova = None
    m = RE_PRESSO.search(titolo)
    if m:
        comune = m.group(2).strip()
        cand = g["istat"].get(g["norm"](comune))
        if cand and len({c[2] for c in cand}) == 1:
            nuova = (cand[0][2], comune.title() if comune.isupper() else comune)
            scuola = re.sub(r"[“”\"«»]", "", m.group(1)).strip(" '")
            if 3 <= len(scuola) <= 90:
                it["scuola"] = scuola
    if not nuova:
        for parola in re.findall(r"\b[A-Z][a-zà-ÿ']+(?:\s[A-Z][a-zà-ÿ']+)?\b", titolo):
            k = g["norm"](parola)
            if k in g["capoluoghi"] and k not in CAPOLUOGHI_AMBIGUI:
                nuova = (g["norm"](g["capoluoghi"][k]), "")
                m2 = re.search(r"\bpresso\s+(?:l['’]\s*)?(.+)$", titolo)
                if m2:
                    sc = re.sub(r"\s+\d{1,2}\s+[A-Za-z]+\s+20\d\d.*$", "", m2.group(1))  # data e autore in coda
                    it["scuola"] = re.sub(r"[“”\"«»]", "", sc).strip(" .'")[:60]
                break
    if not nuova:
        return it
    prov_norm, comune = nuova
    if prov_norm == g["norm"](it.get("provincia", "")):
        return it
    prov, reg = g["pr"].get(prov_norm, (prov_norm.title(), it.get("regione", "")))
    it.update({"provincia": prov, "regione": reg, "comune": comune, "codice": ""})
    it.pop("lat", None), it.pop("lon", None)
    return it


def togli_doppioni(lista):
    """Lo stesso interpello ripubblicato da piu' uffici/siti diventa uno (stessa provincia, scuola, classe).
    Due interpelli dello stesso sito restano sempre separati."""
    def k(a):
        sc = re.sub(r"[^a-z0-9]", "", (a.get("scuola") or "").lower().replace("istitutodiistruzionesuperiore", "iis"))[:18]
        return (a.get("provincia", "").lower(), sc, tuple(a.get("classi") or []), bool(a.get("sostegno")),
                tuple(a.get("gradi") or []))
    host = lambda a: urlparse(a.get("pagina_albo") or a.get("link", "")).netloc.lower().removeprefix("www.")
    siti, out = {}, []
    # lo stesso documento con e senza ?download=1
    interi = {a.get("link") for a in lista}
    lista = [a for a in lista if not (re.search(r"[?&]download=1$", a.get("link", ""))
                                      and re.sub(r"[?&]download=1$", "", a["link"]) in interi)]
    for a in sorted(lista, key=lambda a: a.get("fonte") == "USP"):  # prima le versioni delle scuole
        kk = k(a)
        generico = kk[1].startswith("ufficioscolastico") or not (kk[2] or kk[3])
        # scadenze diverse = interpelli diversi della stessa scuola
        if not generico and any(h != host(a) and (not s or not a.get("scadenza") or s == a["scadenza"])
                                for h, s in siti.get(kk, ())) and not any(h == host(a) for h, _ in siti[kk]):
            continue
        siti.setdefault(kk, set()).add((host(a), a.get("scadenza") or ""))
        out.append(a)
    return out


def unisci_fonti(da_scuole, da_usp):
    """Lo stesso interpello puo' arrivare da scuola e USP (o due volte, con http e https): uno solo."""
    def chiave(a):
        # col codice scuola: gli elenchi ufficiali (es. Piemonte) hanno titoli uguali per scuole diverse
        return (a.get("provincia", "").lower(), a.get("codice") or "", re.sub(r"\W+", " ", a["titolo"].lower())[:70])

    def link(a):
        return re.sub(r"^https?://(www\.)?", "", a.get("link", "")).rstrip("/")

    noti, link_noti, out = {chiave(a) for a in da_scuole}, {link(a) for a in da_scuole}, list(da_scuole)
    for a in da_usp:
        if chiave(a) in noti or link(a) in link_noti:
            continue
        noti.add(chiave(a))
        link_noti.add(link(a))
        out.append(a)
    return out


PAGINE_IP = DATA / "pagine_interpelli.json"
GIORNI_PAGINE_IP = 30


def aggiorna_pagine_interpelli(lista, oggi):
    """Ricorda su quali pagine degli albi compaiono interpelli (per il giro rapido)."""
    try:
        pagine = json.loads(PAGINE_IP.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        pagine = {}
    for it in lista:
        if it.get("fonte") == "USP" or not it.get("pagina_albo"):
            continue
        pagine[it["pagina_albo"]] = {
            "visto": oggi, "nome": it["scuola"], "codice": it.get("codice", ""),
            "comune": it.get("comune", ""), "provincia": it.get("provincia", ""), "regione": it.get("regione", ""),
        }
    limite = (dt.date.fromisoformat(oggi) - dt.timedelta(days=GIORNI_PAGINE_IP)).isoformat()
    pagine = {u: v for u, v in pagine.items() if v.get("visto", oggi) >= limite}
    PAGINE_IP.write_text(json.dumps(pagine, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")


def leggi_albi(voce):
    """Giro rapido: rilegge solo le pagine albo gia' note di una scuola."""
    pagine = []
    for u in voce.get("albi", [])[:MAX_PAGINE_ALBO + 1]:
        try:
            r = scarica(u)
            if r:
                pagine.append(r)
        except (requests.RequestException, BloccatoRobots):
            pass
        time.sleep(0.3)
    try:
        return estrai(pagine, voce, solo_interpelli=True)[1]
    except Exception:
        return []


def main_rapido():
    """Giro rapido: solo le pagine dove negli ultimi 30 giorni sono comparsi interpelli, piu' gli USP."""
    try:
        pagine = json.loads(PAGINE_IP.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        pagine = {}
    voci = {}
    if pagine:
        for url, info in pagine.items():
            k = info.get("codice") or info.get("nome")
            v = voci.setdefault(k, {**info, "nome": info.get("nome", ""), "albi": []})
            v["albi"].append(url)
    else:  # prima volta: usa tutti gli albi noti
        try:
            voci = json.loads((DATA / "albi.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError):
            print("Nessun albo noto: serve prima un giro completo.")
            return
    voci = list(voci.values())
    if REGIONE != "TUTTE":
        voci = [v for v in voci if (v.get("regione") or "").upper() in REGIONE.split(",")]
    if MAX_ISTITUTI:
        voci = voci[:MAX_ISTITUTI]
    print(f"Giro rapido interpelli: {len(voci)} scuole, {sum(len(v['albi']) for v in voci)} pagine")
    trovati = []
    with cf.ThreadPoolExecutor(max_workers=THREADS) as ex:
        for lista in ex.map(leggi_albi, voci):
            trovati.extend(lista)
    salva_interpelli(unisci_fonti(trovati, leggi_usp()[0] + leggi_piemonte() + leggi_mim_lombardia()), len(voci), completo=False)


if __name__ == "__main__":
    if os.environ.get("MODO", "").lower() == "interpelli":
        main_rapido()
    else:
        main()
