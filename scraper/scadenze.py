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


def _testo_pdf(dati):
    try:
        from pypdf import PdfReader
        r = PdfReader(io.BytesIO(dati))
        return " ".join((p.extract_text() or "") for p in r.pages[:4])
    except Exception:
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


def leggi_documento(sessione, url):
    """Testo dell'interpello: PDF diretto, oppure pagina + primo PDF allegato."""
    from bs4 import BeautifulSoup
    stato, finale, tipo, dati = _scarica(sessione, url)
    if stato >= 400:
        return ""
    if "pdf" in tipo or dati[:5] == b"%PDF-":
        return _pulito(_testo_pdf(dati))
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
            links.append((0 if "interpell" in etichetta else 1, urljoin(finale, h)))
    for _, link in sorted(links)[:2]:
        try:
            s2, _, t2, d2 = _scarica(sessione, link)
            if s2 < 400 and ("pdf" in t2 or d2[:5] == b"%PDF-"):
                testo += " " + _pulito(_testo_pdf(d2))
                break
        except Exception:
            continue
    return testo


def completa(interpelli, sessione, cartella_dati, oggi=None, nome_cache="scadenze_doc.json", massimo=MAX_PER_GIRO):
    """Aggiunge 'scadenza' (e 'scadenza_da'='documento') dove manca. Ritorna quanti ne ha trovati.
    Serve sia per gli interpelli sia per gli avvisi esperti (con un file di cache diverso)."""
    oggi = oggi or dt.date.today().isoformat()
    file = cartella_dati / nome_cache
    try:
        cache = json.loads(file.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        cache = {}
    da_fare = []
    for it in interpelli:
        if it.get("scadenza"):
            continue
        c = cache.get(it["id"])
        if c is not None:
            if c.get("s"):
                it["scadenza"], it["scadenza_da"] = c["s"], "documento"
            continue
        rif = it.get("data_atto") or it.get("trovato_il") or oggi
        dal_titolo = trova_scadenza(it.get("titolo", ""), min(rif, oggi))
        if dal_titolo:
            it["scadenza"], it["scadenza_da"] = dal_titolo, "titolo"
            continue
        if it.get("link"):
            da_fare.append(it)
    # prima i piu' recenti: sono quelli ancora aperti
    da_fare.sort(key=lambda x: x.get("trovato_il", ""), reverse=True)
    da_fare = da_fare[:massimo]
    inizio = time.time()

    def uno(it):
        if time.time() - inizio > TEMPO_MAX:
            return it, None, False
        try:
            testo = leggi_documento(sessione, it["link"])
        except Exception:
            return it, None, True
        rif = it.get("data_atto") if (it.get("data_atto") or "") <= oggi and it.get("data_atto") else it.get("trovato_il", oggi)
        return it, trova_scadenza(testo, rif), True

    trovate = 0
    with ThreadPoolExecutor(8) as ex:
        for it, s, fatto in ex.map(uno, da_fare):
            if not fatto:
                continue
            cache[it["id"]] = {"s": s, "il": oggi}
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
