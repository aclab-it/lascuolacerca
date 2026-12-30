"""
Scadenze degli interpelli lette dal documento (pagina della notizia o PDF allegato),
per quelli che non la riportano nel titolo.

- Ogni interpello si legge una volta sola: l'esito va in data/scadenze_doc.json.
- Un numero massimo per giro e un tempo massimo, per non rallentare gli aggiornamenti.
- Accetta solo date "da scadenza" (entro / non oltre / termine / scadenza ...) vicine
  alla data di pubblicazione, cosi' non scambia la durata della supplenza per la scadenza.
"""
import datetime as dt
import io
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

MAX_PER_GIRO = 300
TEMPO_MAX = 240          # secondi
MAX_BYTE = 4_000_000
VERSIONE_AVVISI = 3      # si alza quando migliora la lettura degli avvisi: quelli gia' letti si rileggono una volta

MESI = {m: i for i, m in enumerate("gen feb mar apr mag giu lug ago set ott nov dic".split(), 1)}
# "entro e non oltre le ore 12:00 del giorno 09/12/2026", "dovranno pervenire entro il 25 novembre 2026",
# "termine di presentazione: 10.12.2026", "scadenza ore 10 del 3/12/2026"
RE_SCAD_DOC = re.compile(
    r"(?:entro|non oltre|scadenza|scade|termine(?: ultimo)?(?: di| per| per la)? (?:presentazione|invio|candidatur)\w*)"
    r"[^0-9\n]{0,60}?"
    r"(?:(?:ore|h\.?)\s*\d{1,2}(?:[:.,]\d{2})?\s*(?:del(?:\s+giorno)?|di|,)?\s*)?"
    r"(?:(?:luned|marted|mercoled|gioved|venerd|sabato|domenica)\w*\s+)?"
    r"(\d{1,2})\s*(?:[/.-]\s*(\d{1,2})\s*[/.-]\s*(20\d\d|\d{2})\b|\s+(gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\b(?:\s+(20\d\d))?)",
    re.I)
# la durata della supplenza non e' una scadenza
RE_DURATA = re.compile(r"(fino al|sino al|al termine delle|termine delle attivit|avente termine|con termine|dal \d)", re.I)


def trova_scadenza(testo, rif):
    """Prima data 'da scadenza' nel testo (fino a 3 anni prima e 40 giorni dopo la data di riferimento).
    Una scadenza gia' passata e' utile: vuol dire che l'interpello e' chiuso e va tolto."""
    rif = dt.date.fromisoformat(rif)
    for m in RE_SCAD_DOC.finditer(testo or ""):
        if RE_DURATA.search(m.group(0)):
            continue
        g, mm, a, mtxt, a2 = m.groups()
        try:
            if mm:
                anno = int(a) + 2000 if len(a) == 2 else int(a)
                d = dt.date(anno, int(mm), int(g))
            elif a2:
                d = dt.date(int(a2), MESI[mtxt.lower()[:3]], int(g))
            else:  # "scadenza sabato 7 novembre": l'anno e' quello piu' vicino alla data di riferimento
                d = dt.date(rif.year, MESI[mtxt.lower()[:3]], int(g))
                if d > rif + dt.timedelta(days=40):
                    d = dt.date(rif.year - 1, d.month, d.day)
        except (ValueError, KeyError):
            continue
        if rif - dt.timedelta(days=1100) <= d <= rif + dt.timedelta(days=40):
            return d.isoformat()
    return None


# --- avvisi per esperti: frasi piu' varie e documenti anche molto vecchi rimasti sugli albi
RE_SCAD_AVVISO = re.compile(
    r"(?:entro|non oltre|scadenza|scade|scadono|termine)\b[^0-9]{0,70}?"
    r"(?:(?:ore|h\.?|alle)?\s*\d{1,2}(?:[:.,]\d{2}){0,2}\s*(?:del(?:\s+giorno)?|di|,|-)?\s*)?"
    r"(?:giorno\s+)?(?:(?:luned|marted|mercoled|gioved|venerd|sabato|domenica)\w*\s*,?\s*)?(?:l\s?['’]\s*)?"
    r"(?<!\d)(\d{1,2})\s*(?:[/.-]\s*(\d{1,2})\s*[/.-]\s*(20\d\d|\d{2})(?!\d)|"
    r"°?\s*(gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|ottobre|novembre|dicembre)(?:\s+(20\d\d)(?!\d)|(?![a-z])))", re.I)
RE_DOMANDA = re.compile(r"domand|candidatur|istanz|pervenir|presentazion|inoltrar|inviar|trasmess|offert|adesion|far pervenire|"
                        r"brevi manu|a mano|\bpec\b|\bpeo\b|istruzione\.it", re.I)
RE_NON_DOMANDA = re.compile(r"conclu|realizzat|termine delle attivit|terminer|rendicont|contratto e termine|nota|decreto|accordo|"
                            r"graduatori|reclam|ricors|determinazion|decadenz", re.I)


def scadenza_avviso(testo, rif, ultima=False):
    """Data entro cui mandare la domanda. Vale solo se li' vicino si parla di domande o candidature:
    un avviso cita anche la fine del progetto, i decreti, i pagamenti.
    ultima=True (proroghe, riaperture dei termini): se le date sono piu' d'una vale la piu' lontana."""
    rif = dt.date.fromisoformat(rif)
    buone, interni = [], []
    for m in RE_SCAD_AVVISO.finditer(testo or ""):
        prima, dopo = testo[max(0, m.start() - 180):m.start()], testo[m.end():m.end() + 80]
        esplicita = re.match(r"(?i)scad", m.group(0))
        if RE_NON_DOMANDA.search(m.group(0)) or RE_NON_DOMANDA.search(prima[-60:]) or re.search(r"(?i)graduatori|reclam", prima[-110:]):
            continue
        if not (RE_DOMANDA.search(prima) or RE_DOMANDA.search(m.group(0)) or RE_DOMANDA.search(dopo) or esplicita):
            continue
        g, mm, a, mtxt, a2 = m.groups()
        try:
            if mm:
                d = dt.date(int(a) + (2000 if len(a) == 2 else 0), int(mm), int(g))
            elif a2:
                d = dt.date(int(a2), MESI[mtxt.lower()[:3]], int(g))
            else:  # "le domande entro il 4 dicembre": senza anno vale solo se e' vicina alla pubblicazione
                if not re.search(r"(?i)domand|candidatur|istanz", prima[-90:] + m.group(0)):
                    continue
                vicine = [x for x in (dt.date(y, MESI[mtxt.lower()[:3]], int(g)) for y in (rif.year - 1, rif.year, rif.year + 1))
                          if -30 <= (x - rif).days <= 60]
                if not vicine:
                    continue
                d = vicine[0]
        except (ValueError, KeyError):
            continue
        if dt.date(2010, 1, 1) <= d <= rif + dt.timedelta(days=150):
            # "entro il 30/09 per i docenti interni ed entro il 10/10 per gli esterni"
            solo_interni = re.match(r"[^.;]{0,40}\bintern[oi]\b", dopo) and not re.match(r"[^.;]{0,60}\bestern", dopo[:dopo.lower().find("entro")] if "entro" in dopo.lower() else dopo)
            (interni if solo_interni else buone).append(d)
            if buone and not ultima:
                break
    tutte = buone or interni
    return (max(tutte) if ultima else tutte[0]).isoformat() if tutte else None


RE_PROROGA = re.compile(r"prorog|riapertur|rettific|nuov[ai] scadenz", re.I)


def documento_vecchio(testo, oggi, altro=""):
    """True se il documento non cita nessun anno da quello in corso in poi (es. avviso del 2022 rimasto sull'albo)."""
    d = dt.date.fromisoformat(oggi)
    corrente = d.year if d.month >= 9 else d.year - 1
    if re.search(rf"{corrente}|{corrente + 1}|{corrente % 100}\s?[-/_ ]\s?{corrente % 100 + 1}", altro):
        return False  # titolo, link o data dell'albo dicono che e' di quest'anno
    anni = [int(x) for x in re.findall(r"(?<!\d)(20[12]\d)(?!\d)", testo or "")]
    return len(testo or "") >= 800 and len(anni) >= 2 and max(anni) < corrente and not re.search(r"20[23]\d\s?[/-]\s?" + str(corrente + 1)[2:], testo)


def _testo_pdf(dati, pagine=4):
    try:
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(dati))
        return " ".join((p.extract_text() or "") for p in r.pages[:pagine])
    except Exception:
        return ""


def _testo_file(dati, tipo, pagine):
    """Testo di un allegato: PDF, PDF firmato (.p7m) o Word (.docx). Stringa vuota se non e' leggibile."""
    i = dati.find(b"%PDF-", 0, 4096)
    if i >= 0:
        return _pulito(_testo_pdf(dati[i:], pagine))
    if dati[:2] == b"PK":
        try:
            import zipfile
            z = zipfile.ZipFile(io.BytesIO(dati))
            if "word/document.xml" in z.namelist():
                x = z.read("word/document.xml").decode("utf-8", "ignore")
                return _pulito(re.sub(r"<[^>]+>", "", re.sub(r"</w:p>|<w:tab/>|<w:br/>", " ", x)))
        except Exception:
            pass
    return ""


def _scarica(sessione, url):
    r = sessione.get(url, timeout=20, allow_redirects=True, verify=False, stream=True)
    dati = b""
    for pezzo in r.iter_content(65536):
        dati += pezzo
        if len(dati) > MAX_BYTE:
            break
    r.close()
    tipo = r.headers.get("content-type", "").lower()
    return r.status_code, r.url, tipo, dati


def _pulito(t):
    return " ".join((t or "").replace("\xa0", " ").split())


def leggi_documento(sessione, url, pagine=4, quanti=1, basta=None, stati=None):
    """Testo dell'interpello: PDF diretto, oppure pagina + primo PDF allegato.
    Per gli avvisi si leggono piu' pagine e fino a `quanti` allegati, finche' basta(testo) e' vero."""
    from bs4 import BeautifulSoup
    stato, finale, tipo, dati = _scarica(sessione, url)
    if stato >= 400:
        if stati is not None:
            stati.append(stato)
        return ""
    if "pdf" in tipo or dati[:5] == b"%PDF-" or dati[:2] == b"PK" or "pkcs7" in tipo:
        return _testo_file(dati, tipo, pagine)
    soup = BeautifulSoup(dati, "html.parser")
    for x in soup(["script", "style", "nav", "header", "footer", "aside", "form"]):
        x.decompose()
    corpo = soup.find("article") or soup.find("main") or soup.body or soup
    testo = _pulito(corpo.get_text(" "))
    # allegati: prima quelli che sembrano l'interpello, poi qualsiasi PDF/download nel corpo
    links = []
    for a in corpo.find_all("a", href=True):
        h = a["href"]
        etichetta = (a.get_text(" ") + " " + h).lower()
        if re.search(r"\.pdf\b|download|allegat|/documento/|attachment|getfile", etichetta):
            # prima l'interpello o l'avviso vero e proprio, per ultimi moduli e informative
            voto = (0 if "interpell" in etichetta else
                    3 if re.search(r"domanda|istanz|modul|modell|griglia|privacy|informativa|autovalut|curricul", etichetta) else
                    1 if re.search(r"avviso|bando|selezion", etichetta) else 2)
            links.append((voto, urljoin(finale, h)))
    letti, provati = 0, set()
    for _, link in sorted(links, key=lambda x: x[0]):
        if letti >= quanti or len(provati) >= quanti + 1:
            break
        if link in provati or link == finale:
            continue
        provati.add(link)
        try:
            s2, _, t2, d2 = _scarica(sessione, link)
            nuovo = _testo_file(d2, t2, pagine) if s2 < 400 else ""
        except Exception:
            continue
        if nuovo:
            testo += " " + nuovo
            letti += 1
            if basta and basta(testo):
                break
    return testo


RE_ELENCO = re.compile(r"/(?:author|category|categoria|tag)/[^/]*/?$|/(?:bandi|avvisi|circolari|news|albo[\w-]*)/?$", re.I)


def completa(interpelli, sessione, cartella_dati, oggi=None, nome_cache="scadenze_doc.json", massimo=MAX_PER_GIRO, avvisi=False):
    """Aggiunge 'scadenza' (e 'scadenza_da'='documento') dove manca. Ritorna quanti ne ha trovati.
    Serve sia per gli interpelli sia per gli avvisi esperti (avvisi=True, con un file di cache diverso:
    li' segna anche 'vecchio' se il documento e' di anni passati)."""
    trova = scadenza_avviso if avvisi else trova_scadenza
    oggi = oggi or dt.date.today().isoformat()
    file = cartella_dati / nome_cache
    try:
        cache = json.loads(file.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        cache = {}
    da_fare = []
    # pagine che elencano piu' avvisi: la data trovata potrebbe essere di un altro
    volte = {}
    for it in interpelli if avvisi else []:
        volte[it.get("link")] = volte.get(it.get("link"), 0) + 1
    for it in interpelli:
        if it.get("scadenza"):
            continue
        if avvisi and (volte.get(it.get("link"), 0) > 1 or it.get("link") == it.get("pagina_albo") or RE_ELENCO.search(it.get("link") or "")):
            continue
        c = cache.get(it["id"])
        if c is not None and (not avvisi or c.get("v") == VERSIONE_AVVISI and (not c.get("k") or c["k"] >= 3 or c.get("il") == oggi)):
            if c.get("x"):
                it["vecchio"] = True
            if c.get("s"):
                it["scadenza"], it["scadenza_da"] = c["s"], "documento"
            continue
        rif = it.get("data_atto") or it.get("trovato_il") or oggi
        dal_titolo = trova_scadenza(it.get("titolo", ""), min(rif, oggi))
        if dal_titolo:
            it["scadenza"], it["scadenza_da"] = dal_titolo, "titolo"
            continue
        if avvisi and "web.spaggiari.eu/" in (it.get("link") or ""):
            continue  # ClasseViva rifiuta le letture automatiche dei documenti (403): non si insiste
        if it.get("link"):
            da_fare.append(it)
    # prima i piu' recenti: sono quelli ancora aperti
    da_fare.sort(key=lambda x: x.get("trovato_il", ""), reverse=True)
    da_fare = da_fare[:massimo]
    inizio = time.time()

    tempo = TEMPO_MAX * (3 if avvisi else 1)

    def uno(it):
        """(avviso, scadenza, fatto, vecchio, da_riprovare)"""
        if time.time() - inizio > tempo:
            return it, None, False, False, False
        rif = it.get("data_atto") if (it.get("data_atto") or "") <= oggi and it.get("data_atto") else it.get("trovato_il", oggi)
        stati = []
        try:
            if not avvisi:
                return it, trova(leggi_documento(sessione, it["link"]), rif), True, False, False
            ultima = bool(RE_PROROGA.search(it.get("titolo", "")))
            testo = leggi_documento(sessione, it["link"], pagine=14, quanti=3, stati=stati,
                                    basta=None if ultima else (lambda t: scadenza_avviso(t, rif)))
        except Exception:
            return it, None, True, False, avvisi
        if stati:
            # documento tolto dall'albo e avviso che la scuola non elenca piu': e' chiuso. Gli altri errori si riprovano
            tolto = stati[0] in (404, 410) and it.get("visto_il", oggi) < oggi
            return it, None, True, tolto, not tolto
        s = scadenza_avviso(testo, rif, ultima)
        if s and it.get("data_atto") == rif and (dt.date.fromisoformat(rif) - dt.date.fromisoformat(s)).days > 45:
            return it, None, True, False, False  # pubblicato da poco ma con una data di mesi prima: non e' affidabile
        return it, s, True, not s and documento_vecchio(
            testo, oggi, f"{it.get('titolo')} {it.get('link')} {it.get('data_atto')}"), False

    trovate = 0
    with ThreadPoolExecutor(8) as ex:
        for it, s, fatto, vecchio, riprova in ex.map(uno, da_fare):
            if not fatto:
                continue
            k = (cache.get(it["id"]) or {}).get("k", 0) + 1 if riprova else 0
            cache[it["id"]] = {"s": s, "il": oggi, **({"v": VERSIONE_AVVISI} if avvisi else {}), **({"x": 1} if vecchio else {}),
                               **({"k": k} if k else {})}
            if vecchio:
                it["vecchio"] = True
            if s:
                it["scadenza"], it["scadenza_da"] = s, "documento"
                trovate += 1
    # tiene la cache leggera: via le voci piu' vecchie di 60 giorni
    limite = (dt.date.fromisoformat(oggi) - dt.timedelta(days=60)).isoformat()
    cache = {k: v for k, v in cache.items() if v.get("il", oggi) >= limite}
    file.write_text(json.dumps(cache, ensure_ascii=False, separators=(",", ":"), sort_keys=True), encoding="utf-8")
    print(f"Scadenze dai documenti: {len(da_fare)} letti, {trovate} trovate")
    return trovate


if __name__ == "__main__":  # prova: python scadenze.py URL [data_pubblicazione]
    import sys
    import requests
    import urllib3
    urllib3.disable_warnings()
    s = requests.Session()
    s.headers["User-Agent"] = "LaScuolaCercaBot/1.0 (+https://lascuolacerca.it/)"
    t = leggi_documento(s, sys.argv[1])
    print(len(t), "caratteri")
    for m in RE_SCAD_DOC.finditer(t):
        print("  ->", m.group(0)[:120])
    print("SCADENZA:", trova_scadenza(t, sys.argv[2] if len(sys.argv) > 2 else dt.date.today().isoformat()))
