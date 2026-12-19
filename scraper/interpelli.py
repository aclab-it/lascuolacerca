"""
Riconoscimento degli INTERPELLI per supplenze (docenti) negli albi delle scuole.

Per ogni interpello estrae: classi di concorso, tipo di posto (sostegno, posto comune,
classe di concorso), grado di scuola e scadenza per candidarsi.
"""
import datetime as dt
import re

RE_INTERPELLO = re.compile(r"interpell", re.I)

# atti che non sono interpelli aperti: esiti, individuazioni, nomine, revoche...
RE_ESCLUDI = re.compile(
    r"esit[oi]\b|individuazion|individuat|nomina|graduatori|decreto di (conferimento|individuazione)|"
    r"revoca|annullament|rettifica|accettazione|contratt|presa di servizio|convocazion|"
    r"elenco (candidati|domande|ammessi)|verbale|deserto", re.I)

# classi di concorso: A022, A-22, A 022, B015, AB24, AJ56 (strumento), ecc.
RE_CDC = re.compile(r"\b(A[A-Z]?|B[A-Z]?)-?(\d{2,3})\b")
RE_POSTO = re.compile(r"\b(AA[A-Z]{2}|EE[A-Z]{2}|AD(?:AA|EE|MM|SS))\b")
RE_CDC_ESTESA = re.compile(r"(?:classe di concorso|classi di concorso|cdc|c\.d\.c\.)\s*:?\s*(A[A-Z]?|B)\s?-?\s?(\d{2,3})\b", re.I)
RE_SOSTEGNO = re.compile(r"sostegno|\bAD(SS|MM|EE|AA)\b", re.I)
GRADI = [
    ("infanzia", re.compile(r"infanzia|\bAAAA\b|\bADAA\b", re.I)),
    ("primaria", re.compile(r"primaria|\bEEEE\b|\bADEE\b|elementare", re.I)),
    ("secondaria I grado", re.compile(r"(secondaria|scuola) (di )?(i|1|primo)\s*(°|grado)|\bADMM\b|scuola media", re.I)),
    ("secondaria II grado", re.compile(r"(secondaria|scuola) (di )?(ii|2|secondo)\s*(°|grado)|\bADSS\b|liceo|istituto tecnico|professionale", re.I)),
]

# personale ATA: profilo -> espressione
PROFILI_ATA = [
    ("DSGA", re.compile(r"\bDSGA\b|direttore dei servizi generali|funzionari[oa] (dell['’]|dall['’]|di |ad )?elevata qualificazione|\bEQ\b", re.I)),
    ("Assistente tecnico", re.compile(r"assistent[ei] tecnic|\bAR\s?\d{2}\b", re.I)),
    ("Assistente amministrativo", re.compile(r"assistent[ei] amministrativ", re.I)),
    ("Collaboratore scolastico", re.compile(r"collaborator[ei] scolastic", re.I)),
    ("Infermiere", re.compile(r"infermier", re.I)),
    ("Cuoco / guardarobiere", re.compile(r"\bcuoc[oh]i?\b|guardarobier", re.I)),
    ("ATA", re.compile(r"\bATA\b|personale ausiliario", re.I)),
]
RE_AREA_AR = re.compile(r"\b(AR)\s?(\d{2})\b", re.I)


def profilo_ata(testo):
    for nome, rx in PROFILI_ATA:
        if rx.search(testo or ""):
            return nome
    return None


MESI = {m: i for i, m in enumerate("gen feb mar apr mag giu lug ago set ott nov dic".split(), 1)}
# "entro il 26/11/2026", "scadenza: 26.11.2026", "entro le ore 12:00 del 26 novembre 2026"
RE_SCAD = re.compile(
    r"(?:entro|scadenza|scade|termine|non oltre)[^0-9]{0,40}?"
    r"(?:ore\s*\d{1,2}[:.]\d{2}\s*(?:del(?:\s+giorno)?\s*)?)?"
    r"(\d{1,2})\s*(?:[/.-]\s*(\d{1,2})|\s+(gen|feb|mar|apr|mag|giu|lug|ago|set|ott|nov|dic)[a-z]*)"
    r"(?:\s*[/.-]?\s*(20\d\d|\d{2}))?", re.I)
# "supplenza fino al 30/06/2027", "con termine 31/05": e' la durata del contratto, non la scadenza per candidarsi
RE_DURATA = re.compile(r"fino al|sino al|al termine delle|termine delle attivit|avente termine|con termine|termine contratt", re.I)
GIORNI_MAX_SCADENZA = 40  # un interpello si chiude in pochi giorni: una data piu' lontana e' quasi sempre la durata


def classi_concorso(testo):
    out = []
    testo = re.sub(r"\bA[oO](\d{2})\b", r"A0\1", testo or "")  # "Ao41" -> "A041"
    for pref, num in RE_CDC.findall(testo) + RE_CDC_ESTESA.findall(testo):
        pref = pref.upper()
        num = num.zfill(3) if pref in ("A", "B") else num.zfill(2)
        cdc = f"{pref.upper()}{num}"
        if cdc not in out:
            out.append(cdc)
    # codici dei posti di infanzia/primaria/sostegno (AAAA, EEEE, EEEM, ADEE, ADMM...): solo maiuscoli
    for cod in RE_POSTO.findall(testo):
        if cod not in out:
            out.append(cod)
    # educazione motoria alla primaria (EEEM) spesso scritta solo a parole
    if "EEEM" not in out and re.search(r"(?i)\bed(?:\.|ucazione)\s*motoria\b", testo) and re.search(r"(?i)primaria", testo):
        out.append("EEEM")
    return out[:6]


def grado(testo):
    return [g for g, rx in GRADI if rx.search(testo or "")]


def scadenza(testo, oggi=None):
    """Data di scadenza (ISO) se indicata nel testo, altrimenti None."""
    oggi = oggi or dt.date.today()
    for m in RE_SCAD.finditer(testo or ""):
        if RE_DURATA.search(m.group(0)):
            continue
        g, m_num, m_txt, a = m.groups()
        try:
            mese = int(m_num) if m_num else MESI[m_txt.lower()[:3]]
            anno = int(a) + 2000 if a and len(a) == 2 else int(a) if a else oggi.year
            d = dt.date(anno, mese, int(g))
            if not a and d < oggi - dt.timedelta(days=180):  # "entro il 3/1" detto a dicembre
                d = dt.date(anno + 1, mese, int(g))
            if oggi - dt.timedelta(days=400) <= d <= oggi + dt.timedelta(days=GIORNI_MAX_SCADENZA):
                return d.isoformat()
        except (ValueError, KeyError):
            continue
    return None


# link di menu/sezione o pagine di servizio, non singoli interpelli
RE_GENERICO = re.compile(
    r"\bmad\b|messa a disposizione|come (mettersi|candidarsi|fare|presentare)|servizio dedicato|"
    r"informativa|modell|modulo|domanda di|vai al|footer|menu|\bargo\b|istruzioni|guida|faq|"
    r"tutti gli interpelli|archivio|sezione", re.I)
# un interpello vero cita almeno uno di questi elementi specifici
RE_SPECIFICO = re.compile(
    r"supplenz|\bposto\b|\bposti\b|\bore\b|cattedr|spezzone|sostegno|classe di concorso|\bcdc\b|"
    r"\bn\.?\s*\d|\bprot|\bAAAA\b|\bEEEE\b|\bAD(MM|SS|EE|AA)\b|\b[AB]\d{2,3}\b|\bA[A-Z]\d{2}\b|"
    r"docente di|insegnante|infanzia|primaria|secondaria|lingua|matematica|italiano|inglese|"
    r"musica|strumento|tecnologia|religione|educazione|"
    r"assistent[ei] (tecnic|amministrativ)|collaborator[ei] scolastic|\bDSGA\b|elevata qualificazione|\bAR\s?\d{2}\b|"
    r"\bATA\b|infermier|cuoc|guardarobier", re.I)


# per le voci al plurale ("Interpelli ...") serve un dettaglio forte: altrimenti e' una sezione
RE_FORTE = re.compile(
    r"\b(posto|posti|ore|h)\b|\d+\s*h\b|sostegno|\bAAAA\b|\bEEEE\b|\bAD(MM|SS|EE|AA)\b|"
    r"\b[AB]\d{2,3}\b|\bA[A-Z0O]\d{2}\b|classe di concorso|\bn\.?\s*\d|"
    r"assistent[ei] (tecnic|amministrativ)|collaborator[ei] scolastic|\bDSGA\b|\bAR\s?\d{2}\b|\bATA\b", re.I)
RE_MENU = re.compile(r"ptof|blog|calendario|registro|circolari|organigramma|modulistica|contatti|"
                     r"amministrazione trasparente|albo on\W?line|news|home", re.I)


RE_DATA_INIZIO = re.compile(r"^\s*\d{1,2}\s+(gennaio|febbraio|marzo|aprile|maggio|giugno|luglio|agosto|settembre|"
                            r"ottobre|novembre|dicembre)\s+20\d\d\s*[-–:]?\s*", re.I)


def pulisci(t):
    """Nomi di file come 'Avviso-Interpello_Supplenza_AAAA-2.pdf' -> testo leggibile; toglie la data iniziale."""
    t = RE_DATA_INIZIO.sub("", t or "")
    t = re.sub(r"\.(pdf|docx?|odt)(\.pades|\.p7m)?\b.*$", "", t, flags=re.I)
    t = re.sub(r"[_]+|(?<=[A-Za-z])-(?=[A-Za-z])", " ", t)
    # coda dei temi WordPress finita nel titolo: "... Categorie Albo Pretorio Comunicazioni Leggi di più"
    t = re.sub(r"\s+Categorie\s+(Albo|Comunicazioni|News|Notizie)\b.*$", "", t)
    t = re.sub(r"\s+(Leggi di più|Leggi tutto|Continua a leggere)\s*\W*$", "", t, flags=re.I)
    return " ".join(t.split())


def classifica(testo, titolo=None):
    """Dati dell'interpello se il testo e' un interpello aperto, altrimenti None.
    Se c'e' il titolo, la parola 'interpello' deve stare li' (o nel nome del file), non solo nella riga."""
    t = " ".join(pulisci(testo or "").split())
    tit = pulisci(titolo) if titolo is not None else t
    if len(tit) < 15 or not RE_INTERPELLO.search(tit) or RE_ESCLUDI.search(t):
        return None
    if RE_GENERICO.search(tit) and not RE_CDC.search(tit):
        return None
    if not RE_SPECIFICO.search(tit):
        return None
    if re.search(r"\binterpelli\b", tit, re.I) and not RE_FORTE.search(tit):
        return None
    if len(RE_MENU.findall(tit)) >= 2:
        return None
    ata = profilo_ata(tit)
    cdc = [] if ata else classi_concorso(t)
    if ata:  # area di laboratorio degli assistenti tecnici (es. AR02)
        cdc = [f"{a.upper()}{n}" for a, n in RE_AREA_AR.findall(t)][:3]
    return {
        "classi": cdc,
        "sostegno": False if ata else bool(RE_SOSTEGNO.search(t)),
        "gradi": [] if ata else grado(t),
        "scadenza": scadenza(t),
        "ata": ata,
    }


RE_FINE_SUPPLENZA = re.compile(
    r"(?:fino al|sino al|con termine)\s*(?:il\s*)?(\d{1,2})\s*[/.-]\s*(\d{1,2})(?:\s*[/.-]\s*(?:20\d\d|\d{2}))?", re.I)


def durata_scambiata(it):
    """True se la 'scadenza' salvata e' in realta' la fine della supplenza scritta nel titolo
    (interpelli salvati prima che 'fino al ...' smettesse di contare come scadenza)."""
    s = it.get("scadenza")
    if not s or it.get("scadenza_da"):
        return False
    if "istruzionepiemonte.it" in it.get("pagina_albo", ""):
        return False  # tabella USR Piemonte: la scadenza e' una colonna a parte, ed e' quella vera
    return any(s[5:] == f"{int(mm):02d}-{int(g):02d}" for g, mm in RE_FINE_SUPPLENZA.findall(it.get("titolo", "")))


def ancora_valido(it, oggi=None):
    """Un interpello resta in elenco finche' non scade; senza scadenza, per 5 giorni."""
    oggi = (oggi or dt.date.today()).isoformat()
    if it.get("scadenza"):
        return it["scadenza"] >= oggi
    # data_atto e' la data piu' recente citata nel testo: se e' nel futuro e' la fine della supplenza, non vale
    atto = it.get("data_atto") or ""
    rif = (atto if atto and atto <= oggi else None) or it.get("trovato_il") or oggi
    limite = (dt.date.fromisoformat(oggi) - dt.timedelta(days=5)).isoformat()
    return rif >= limite
