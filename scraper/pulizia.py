"""
Pulizia degli avvisi per esperti PRIMA che finiscano sul sito (chiamata da scan.py a ogni giro).
  1. titoli leggibili: via prefissi tecnici (annotazione_, timbro_, FIRMATO...), estensioni, trattini bassi;
  2. scarta cio' che non e' un avviso: link di condivisione, loghi, moduli di domanda, avvisi solo interni;
  3. scarta gli anni scolastici passati (a.s. 2025/26, "23-24-AVVISO"...);
  4. toglie i doppioni della stessa scuola (stesso file con e senza "?download=1", pagina + PDF...).
"""
import collections
import datetime as dt
import re

RE_PREFISSO = re.compile(
    r"^(?:(?:annotazione|timbro|timbrato|firmato|segnatura|protocollato|signed|documenti|notizie slide|"
    r"avvisi|news|bandi)[\s:]+(?=\S)|\d{9,}\s+|\d{1,2}[/-]\d{1,2}[/-]\d{4}\s+|\d{4}-\d{2}-\d{2}\s+(?:\d{2}-\d{2}-\d{2}\s+)?)", re.I)
RE_CODA = re.compile(r"[\s\-]*(?:\bsigned\b|\bfirmato\b|\btimbrato\b|\.p7m\b|\.pdf\b|\.docx?\b|\.odt\b|\(\d\))\s*$", re.I)
RE_GENERICO = re.compile(r"^(?:clicca qui.*|apri(?: il)? documento|visualizza.*|scarica.*|leggi.*|download|documento)$", re.I)
RE_SCARTA_TITOLO = re.compile(
    r"^logo\b|^skip to|^regolamento\b|condividi|^stampa\b|facebook|chiusura (?:al pubblico|dello sportello|sportello)|errata corrige|"
    r"decisione a? ?contrarre(?!.*avviso)|specifiche delle prestazioni", re.I)
RE_SCARTA_LINK = re.compile(r"classroom\.google\.com/share|facebook\.com|twitter\.com|x\.com/intent|linkedin\.com|"
                            r"api\.whatsapp|wa\.me/|t\.me/share|mailto:|/print/|\.(?:png|jpe?g|svg|gif)(?:$|\?)", re.I)
# moduli e allegati: non sono l'avviso
RE_MODULO = re.compile(r"^(?:domanda|modulo|modello|istanza|scheda|griglia|informativa|schema (?:di )?domanda|all(?:egat[oi])?[\s.]*"
                       r"(?:n[\s.]*)?(?:\d+|[a-f])?\b(?!\s*(?:avviso|bando)\b)|allegati\b)|\bdomanda di partecipazione\b", re.I)
RE_MESE = r"(?!\s*(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic|ore|anni))"
RE_AS = re.compile(r"(?<![\d/.\-])(20)?(\d\d)\s?[/_\-–]\s?(20)?(\d\d)(?![\d/.\-]\d|\d)" + RE_MESE, re.I)
RE_DATA = re.compile(r"\b\d{1,2}(?:[/.-]\d{1,2}[/.-]|\s+(?:gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*\s+)(20\d\d)\b", re.I)
RE_NORMA = re.compile(r"\bd\.?\s?m\b|\bd\.?\s?lgs|\bd\.?\s?d\b|\bd\.?\s?i\b|decreto|legge|nota|avviso m|delibera|regolamento", re.I)
RE_AS_PRIMA = re.compile(r"(?:a\.?\s?s\.?|anno scolastico|anno)\s*$", re.I)


def anno_scolastico(oggi):
    """Anno in cui e' iniziato l'anno scolastico in corso (2026 per il 2026/27)."""
    d = dt.date.fromisoformat(oggi)
    return d.year if d.month >= 9 else d.year - 1


def pulisci_titolo(t):
    t = re.sub(r"\s+", " ", (t or "").replace("_", " ")).strip()
    for _ in range(6):
        n = RE_CODA.sub("", RE_PREFISSO.sub("", t)).strip(" -–|:.")
        if n == t or len(n) < 12:
            break
        t = n
    meta = len(t) // 2  # "Avviso X Avviso X" -> "Avviso X"
    if len(t) > 30 and t[:meta].strip().lower() == t[meta:].strip().lower():
        t = t[:meta].strip()
    return t[:1].upper() + t[1:]


def anno_passato(titolo, oggi):
    """True se il titolo cita solo anni scolastici gia' finiti."""
    corrente, anni = anno_scolastico(oggi), []
    for m in RE_AS.finditer(titolo):
        a, b = int(m.group(2)), int(m.group(4))
        if b != a + 1 or not 10 <= a <= 40:
            continue
        # "25-26" da solo potrebbe essere un'altra cosa: vale se c'e' "a.s.", il secolo, o se e' un anno plausibile
        if m.group(1) or RE_AS_PRIMA.search(titolo[:m.start()]) or 18 <= a:
            anni.append(2000 + a)
    m = re.search(r"\b(2\d) (2\d)$", titolo)  # "..._ITALIANO E MATEMATICA_23_24"
    if m and int(m.group(2)) == int(m.group(1)) + 1:
        anni.append(2000 + int(m.group(1)))
    if anni:
        return max(anni) < corrente
    # nessun anno scolastico: "prot. n. 10812 del 13 maggio 2021" (ma non "D.M. 170 del 24/06/2022")
    date = [int(m.group(1)) for m in RE_DATA.finditer(titolo)
            if not RE_NORMA.search(titolo[max(0, m.start() - 40):m.start()])]
    return bool(date) and max(date) < corrente


# avvisi rivolti agli studenti (apertura dello sportello, incontri, orientamento) o fasi finali di una gara
RE_STUDENTI = re.compile(r"ascoltami|incontr[oi]\b.*(?:espert|orientament|facolt)|orientamento (?:universitario|in uscita)|"
                         r"per (?:le|gli) (?:classi|student|alunn|famigli|genitor)|prenotazion|calendario|apertura (?:delle )?buste", re.I)
RE_CERCA = re.compile(r"selezion|reclutament|bando|conferiment|incaric|reperiment|avviso pubblico|manifestazion|candidatur|"
                      r"espert|psicolog[oai]\b(?! universit)|procedura|figur[ae]\b", re.I)


def per_studenti(a, t):
    if RE_STUDENTI.search(t) and not re.search(r"selezion|reclutament|conferiment|reperiment|candidatur|bando(?!.*buste)", t, re.I):
        return True
    # "Avviso 179 Sportello d'ascolto": e' la circolare agli studenti, non la ricerca di uno psicologo
    return a.get("categoria") == "psicologo" and not RE_CERCA.search(re.sub(r"ascolto psicologico|supporto psicologico", "", t, flags=re.I))


def _link(u):
    u = re.sub(r"^https?://(?:www\.)?", "", (u or "").strip(), flags=re.I)
    u = re.sub(r"#.*$", "", u)
    return re.sub(r"[?&]download=\d+", "", u).rstrip("/?&").lower()


def _chiave_titolo(t):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^\W*(?:allegato|copia di)\s+", "", t.lower()))


def pulisci(lista, oggi, classifica=None):
    """Ritorna (avvisi puliti, Counter dei motivi di scarto)."""
    via, tenuti = collections.Counter(), []
    for a in lista:
        t = pulisci_titolo(a.get("titolo"))
        if RE_SCARTA_LINK.search(a.get("link") or "") or RE_SCARTA_TITOLO.search(t):
            via["non avvisi"] += 1
        elif RE_MODULO.search(t):
            via["moduli e allegati"] += 1
        elif per_studenti(a, t) or re.search(r"apertura (?:delle )?buste", t, re.I):
            via["rivolti agli studenti"] += 1
        elif anno_passato(t, oggi):
            via["anni passati"] += 1
        # coi trattini bassi "selezione_interna" sfuggiva alla regola sugli avvisi solo interni
        elif classifica and len(t) >= 15 and re.search(r"\bintern[aieo]\b", t, re.I) and not re.search(r"estern", t, re.I):
            via["solo interni"] += 1
        else:
            if RE_GENERICO.match(t):
                t = f"Avviso – {a.get('categoria_label') or 'esperto esterno'}"
            tenuti.append({**a, "titolo": t})
    # doppioni: vince quello trovato prima; a pari data la pagina senza "download"
    tenuti.sort(key=lambda a: (a.get("trovato_il") or "9999", "download=" in (a.get("link") or ""), a.get("id") or ""))
    visti_link, visti_titolo, out = set(), set(), []
    for a in tenuti:
        l, k = _link(a.get("link")), _chiave_titolo(a["titolo"])
        kt = (a.get("scuola"), a.get("comune"), k)
        if l in visti_link or (len(k) >= 25 and kt in visti_titolo):
            via["doppioni"] += 1
            continue
        visti_link.add(l)
        visti_titolo.add(kt)
        out.append(a)
    return out, via
