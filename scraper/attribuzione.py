"""
A quale scuola appartiene un interpello quando la pagina non e' della scuola che lo bandisce:
 - siti di scuole che ripubblicano le notizie dell'Ufficio scolastico (link verso il sito dell'ufficio);
 - pagine degli uffici, dove la scuola e' scritta solo nel titolo ("... c/o CONVITTO NAZIONALE RINALDO CORSO").
Si cerca nell'anagrafe della provincia e si accetta solo una corrispondenza unica: nel dubbio resta il nome
scritto nel titolo, senza comune, oppure l'Ufficio scolastico.
"""
import re
import unicodedata
from urllib.parse import urlparse

RE_UFFICIO = re.compile(r"(^|\.)(istruzioneer\.gov\.it|istruzionepiemonte\.it|istruzionelombardia\.gov\.it|istruzioneveneto\.gov\.it|"
                        r"istruzioneliguria\.it|mim\.gov\.it|miur\.gov\.it|usr\.sicilia\.it)$|(^|\.)(usp|ust|csa)[a-z]*\.(it|gov\.it)$")
RE_CODICE = re.compile(r"(?<![A-Z0-9])([A-Z]{2}(?:IC|IS|EE|MM|P[CSMQL]|SL|SD|T[ADEFLHNB]|R[ACFHIEMV]|VC|VE|CT)[0-9A-Z]{5}[0-9A-Z])(?![A-Z0-9])")
TIPI = [
    (r"\bi\.?\s?c\.?s?\.?(?=\W|$)|istituto comprensivo|ist\.? ?compr", {"IC"}),
    (r"\bc\.?p\.?i\.?a\b", {"MM", "CT"}),
    (r"convitto|educandato", {"VC", "VE"}),
    (r"circolo didattico|direzione didattica|\bd\.\s?d\.", {"EE"}),
    (r"\bliceo\b", {"PC", "PS", "PM", "PQ", "PL", "SL", "SD", "IS"}),
    (r"\bi\.?\s?i\.?\s?s\.?|\bi\.?\s?s\.?\s?i\.?\s?s|istituto (?:d['’i] ?)?\s*istruzione superiore|istituto superiore|\bi\.\s?s\.", {"IS"}),
    (r"tecnico|\bi\.?t\.?[iceatsg]\.?[sgt]?\b", {"TD", "TF", "TA", "TN", "TL", "TE", "TH", "IS"}),
    (r"professionale|alberghiero|\bip[sai]", {"RI", "RC", "RF", "RH", "RA", "IS"}),
]
GENERICHE = set("""istituto istituzione scolastica comprensivo istruzione superiore statale scuola scuole liceo classico scientifico artistico
 linguistico tecnico professionale economico tecnologico industriale commerciale alberghiero agrario convitto nazionale educandato circolo
 didattico direzione cpia iis isis itis iti itc itt ite itet ipsia ipseoa ipssar ics infanzia primaria secondaria grado primo secondo
 della dello delle degli del dei dal dalla alla con per presso sede plesso omnicomprensivo docente docenti personale posto comune sostegno
 supplenza interpello classe concorso ore fino anno scolastico provincia scienze umane annesso annessa via statali insegnamento link stato supplenze""".split())
RE_FINE = re.compile(r"\s+[–—-]\s+|[,;(|]|\s+(?:per|fino|dal|dall|scadenza|classe|cl\.|cdc|c\.d\.c|posto|n\.|insegnamento|a\.s)\b|\s\d{1,2}[/ ]", re.I)
RE_INIZIO = re.compile(
    r"\bc/o\s+(?:l['’]\s*|il\s+|la\s+)?|\bpresso\s+(?:l['’]\s*|il\s+|la\s+)?|(?:^|[\s–\-|:,“\"(])(?=(?:I\.\s?C\.|ICS?\s|I\.\s?I\.\s?S\.|IIS\s|ISIS\s|IISS\s|"
    r"I\.T\.[A-Z]|ITIS\s|ITET?\s|ITC\s|ITT\s|IPSIA\s|IPSEOA\s|CPIA\s|I\.O\.|Istituto\s+(?:Compr|Tecn|Prof|Istr|d|Sup|Omni)|ISTITUTO\s+(?:COMPR|TECN|PROF|ISTR|D|SUP|OMNI)|"
    r"Liceo\s|LICEO\s|Convitto\s|CONVITTO\s|Circolo Didattico|CIRCOLO DIDATTICO|Direzione Didattica))")

_indice = {}


def _n(s):
    s = unicodedata.normalize("NFKD", (s or "").replace("’", "'")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def prepara(istituti):
    _indice.clear()
    _indice["codici"] = {i["codice"]: i for i in istituti if i.get("codice")}
    prov = {}
    for i in istituti:
        c = i.get("codice") or ""
        if len(c) < 10 or c[2] == "1" or re.search(r"\d?50\d", c[4:]) and not c[4:5].isdigit():
            continue  # solo scuole statali: le paritarie non fanno interpelli
        testo = _n(i["nome"] + " " + i["comune"])
        prov.setdefault(_n(i["provincia"]), []).append((c[2:4], testo, testo.replace(" ", ""), i))
    _indice["prov"] = prov


def nome_nel_titolo(titolo):
    """La parte del titolo che nomina la scuola, o ''."""
    for m in RE_INIZIO.finditer(titolo):
        resto = titolo[m.end():]
        fine = RE_FINE.search(resto, 4)
        nome = re.sub(r"\s+", " ", resto[:fine.start()] if fine else resto).strip(" .,-–'")
        if 4 <= len(nome) <= 90 and any(re.search(t, nome.lower()) for t, _ in TIPI):
            return nome
    return ""


def _parole(nome):
    return [p for p in _n(nome).split() if len(p) >= 3 and p not in GENERICHE and not p.isdigit()]


def cerca(nome, provincia=None):
    """L'istituto dell'anagrafe che corrisponde al nome, solo se e' uno. Senza provincia cerca in tutta Italia,
    ma allora nel nome dev'esserci anche il comune ("I.C. Don Milani di Lanciano")."""
    parole = _parole(nome)
    tipi = next((v for t, v in TIPI if re.search(t, nome.lower())), None)
    tutte = _indice.get("prov", {})
    elenco = tutte.get(_n(provincia), []) if provincia else [x for v in tutte.values() for x in v]
    cand = [x for x in elenco if not tipi or x[0] in tipi]
    if tipi == {"MM", "CT"}:
        cand = [x for x in cand if "cpia" in x[1] or x[0] == "CT"]
        if provincia and len(cand) == 1:
            return cand[0][3]
    if not parole:
        return None
    numeri = set(re.findall(r"\b\d{1,2}\b", _n(nome)))
    punti = []
    for tipo, testo, unito, i in cand:
        intere, comune = set(testo.split()), set(_n(i["comune"]).split())
        ok = [p for p in parole if p in intere or (len(p) >= 5 and p in unito)]
        fuori = [p for p in parole if p not in ok]
        # puo' mancare solo un nome di battesimo che l'anagrafe scrive con l'iniziale ("R. Corso")
        if not ok or len(fuori) > 1 or (fuori and (fuori[0] == parole[-1] or fuori[0][0] not in intere)):
            continue
        if not provincia:
            vero = {p for p in comune if len(p) >= 4}
            if not vero or not vero <= set(parole) or not set(ok) - comune:
                continue
        num = set(re.findall(r"\b\d{1,2}\b", testo))
        if numeri and num and not numeri & num:
            continue
        punti.append((-len(fuori), i))
    if not punti:
        return None
    migliore = max(p for p, _ in punti)
    primi = [i for p, i in punti if p == migliore]
    return primi[0] if len(primi) == 1 else None


def correggi(it):
    """Sistema scuola, comune e codice dell'interpello. Da chiamare dopo aver salvato le pagine lette."""
    if "prov" not in _indice:
        return it
    noto = _indice["codici"].get(it.get("codice") or "")
    if noto and noto["comune"] and noto["comune"] != it.get("comune"):  # comune della sede, non di un plesso
        it["comune"] = noto["comune"]
        it.pop("lat", None), it.pop("lon", None)
    sito = lambda u: urlparse(u or "").netloc.lower().removeprefix("www.")
    ripubblicato = (it.get("fonte") != "USP" and RE_UFFICIO.search(sito(it.get("link")))
                    and sito(it.get("link")) != sito(it.get("pagina_albo")))
    generico = it.get("fonte") == "USP" and not it.get("codice") and not it.get("comune")
    if not ripubblicato and not generico:
        return it
    titolo = it.get("titolo", "")
    trovato = None
    m = RE_CODICE.search(titolo)
    if m:
        trovato = _indice["codici"].get(m.group(1))
    gia = it.get("scuola", "") if generico and not it.get("scuola", "").startswith("Ufficio scolastico") else ""
    nome = nome_nel_titolo(titolo) or gia
    if not trovato and nome:
        trovato = cerca(nome, it.get("provincia") or "?") or cerca(nome)
    if trovato:
        nuovo = {k: trovato[k] for k in ("codice", "comune", "provincia", "regione")}
        nuovo["scuola"] = trovato["nome"]
    elif ripubblicato and it.get("codice"):  # la scuola che ripubblica non c'entra: meglio il nome nel titolo
        nuovo = {"scuola": nome or f"Ufficio scolastico di {it.get('provincia', '')}", "comune": "", "codice": ""}
    else:
        return it
    if nuovo["comune"] != it.get("comune"):
        it.pop("lat", None), it.pop("lon", None)
    it.update(nuovo)
    return it
