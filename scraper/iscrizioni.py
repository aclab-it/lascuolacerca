"""
Avvisi personali su Telegram: ognuno sceglie provincia (o regione) e classe di concorso / categoria,
e il bot gli scrive in privato solo quando esce qualcosa che gli interessa.

- Nessun server: i comandi al bot si leggono con getUpdates dal workflow "Comandi bot" (ogni pochi minuti),
  gli avvisi partono alla fine di ogni aggiornamento degli interpelli e degli avvisi.
- Le iscrizioni (id della chat Telegram + filtri) stanno in data/iscrizioni.bin, CIFRATE con una chiave
  ricavata dal token del bot (secret GitHub): nel repository pubblico non si legge chi e' iscritto.
- Dal sito: link https://t.me/<bot>?start=<filtro>, es. i_p-cuneo_A022 (interpelli, provincia di Cuneo, A022)
  oppure e_r-piemonte_psicologo (esperti, Piemonte, psicologi). Oppure scrivendo al bot: "interpelli Cuneo A022".
"""
import base64
import datetime as dt
import hashlib
import html
import json
import re
import time
import unicodedata
from pathlib import Path

import requests

FILE = "iscrizioni.bin"
MAX_FILTRI = 10
MAX_RIGHE = 12
GRADI = {"infanzia": "infanzia", "primaria": "primaria", "media": "secondaria I grado", "medie": "secondaria I grado",
         "superiori": "secondaria II grado", "superiore": "secondaria II grado"}
TIPI = {"sostegno", "ata"} | set(GRADI)
CATEGORIE = {
    "psicologo": "psicologi e sportello d'ascolto", "formatore": "formatori ed esperti", "tutor": "tutor",
    "madrelingua": "madrelingua", "rspp": "RSPP e sicurezza", "dpo": "DPO e privacy",
    "collaudo": "progettisti e collaudatori", "asacom": "assistenti alla comunicazione ed educatori",
    "mediatore": "mediatori linguistici", "orientatore": "orientatori e coach",
}
SINONIMI_CAT = {"psicologi": "psicologo", "psicologa": "psicologo", "psicologia": "psicologo", "formatori": "formatore",
                "madrelingue": "madrelingua", "sicurezza": "rspp",
                "privacy": "dpo", "collaudatore": "collaudo", "progettista": "collaudo", "educatore": "asacom",
                "educatori": "asacom", "mediatori": "mediatore", "orientamento": "orientatore", "coach": "orientatore"}


def slug(t):
    t = unicodedata.normalize("NFKD", t or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")


# ---------------------------------------------------------------- archivio cifrato
def _fernet(token):
    from cryptography.fernet import Fernet
    chiave = hashlib.sha256(b"lascuolacerca-iscrizioni:" + token.encode()).digest()
    return Fernet(base64.urlsafe_b64encode(chiave))


def carica(data_dir: Path, token, dati=None):
    try:
        grezzo = dati if dati is not None else (data_dir / FILE).read_bytes()
        return json.loads(_fernet(token).decrypt(grezzo))
    except FileNotFoundError:
        pass
    except Exception as e:
        print(f"  [iscrizioni] archivio non leggibile: {type(e).__name__}")
        if dati is None:
            raise  # meglio fermarsi che sovrascrivere le iscrizioni con un archivio vuoto
    return {"utenti": {}, "offset": 0}


def salva(data_dir: Path, token, arch):
    limite = (dt.date.today() - dt.timedelta(days=90)).isoformat()
    for u in arch["utenti"].values():
        u["inviati"] = {k: v for k, v in u.get("inviati", {}).items() if v >= limite}
    # dopo /stop si ricorda l'id solo per 30 giorni (serve a non far "risorgere" l'iscrizione unendo due versioni)
    soglia = (dt.datetime.now() - dt.timedelta(days=30)).isoformat(timespec="seconds")
    arch["tolti"] = {k: v for k, v in arch.get("tolti", {}).items() if v >= soglia}
    (data_dir / FILE).write_bytes(_fernet(token).encrypt(json.dumps(arch, separators=(",", ":")).encode()))


def unisci(a, b):
    """Unione di due versioni dell'archivio (due workflow che salvano insieme)."""
    out = {"utenti": {}, "offset": max(a.get("offset", 0), b.get("offset", 0)),
           "tolti": {**b.get("tolti", {}), **a.get("tolti", {})}}
    for cid in set(a["utenti"]) | set(b["utenti"]):
        ua, ub = a["utenti"].get(cid), b["utenti"].get(cid)
        if not ua or not ub:
            u = dict(ua or ub)
        else:
            u = dict(ua if ua.get("agg", "") >= ub.get("agg", "") else ub)
            u["inviati"] = {**ub.get("inviati", {}), **ua.get("inviati", {})}
        if out["tolti"].get(cid, "") >= u.get("agg", ""):
            continue  # ha scritto /stop dopo l'ultima modifica
        out["utenti"][cid] = u
    return out


# ---------------------------------------------------------------- filtri
def da_payload(p):
    """'i_p-cuneo_A022' -> filtro. Formato: sezione _ luogo _ cosa (luogo: p-<prov>, r-<regione>, it)."""
    parti = (p or "").split("_")
    if len(parti) < 2 or parti[0] not in ("i", "e"):
        return None
    sez = "interpelli" if parti[0] == "i" else "esperti"
    luogo, cosa = parti[1], "_".join(parti[2:]).strip()
    f = {"s": sez, "prov": "", "reg": "", "cosa": ""}
    m = re.fullmatch(r"g(\d{3,4})x(\d{2,4})x(\d{1,3})", luogo)
    if m:  # entro N km da un punto (comune scelto sul sito)
        f["geo"] = [int(m.group(1)) / 100, int(m.group(2)) / 100, min(int(m.group(3)), 200)]
    elif luogo.startswith("p-"):
        f["prov"] = luogo[2:]
    elif luogo.startswith("r-"):
        f["reg"] = luogo[2:]
    voci = []
    for c in [x for x in cosa.split("-") if x]:
        if sez == "interpelli":
            v = c.lower() if c.lower() in TIPI else c.upper() if re.fullmatch(r"[A-Za-z0-9]{4}", c) else ""
        else:
            v = c.lower() if c.lower() in CATEGORIE else ""
        if v and v not in voci:
            voci.append(v)
    f["cosa"] = voci
    return f


def da_testo(testo, province, regioni):
    """'interpelli Cuneo A022' / 'esperti Torino psicologo' / 'sostegno Milano'."""
    t = " " + slug(testo).replace("-", " ") + " "
    sez = "esperti" if re.search(r" (espert|psicolog|formator|tutor|madreling|rspp|dpo|mediator|orientator|educator|collaud|band)\w* ", t) \
        and not re.search(r" interpell", t) else "interpelli"
    f = {"s": sez, "prov": "", "reg": "", "cosa": ""}
    for nome in sorted(province, key=len, reverse=True):
        if f" {nome.replace('-', ' ')} " in t:
            f["prov"] = nome
            break
    if not f["prov"]:
        for nome in sorted(regioni, key=len, reverse=True):
            if f" {nome.replace('-', ' ')} " in t:
                f["reg"] = nome
                break
    if sez == "interpelli":
        cand = [w for w in re.findall(r"\b[A-Z0-9]{4}\b", testo.upper()) if re.search(r"\d", w) or w in
                ("AAAA", "EEEE", "ADAA", "ADEE", "ADMM", "ADSS", "EEEM", "EEIL")]
        if cand:
            f["cosa"] = cand[0]
        else:
            for w in TIPI:
                if f" {w} " in t:
                    f["cosa"] = w
                    break
    else:
        for w in t.split():
            k = SINONIMI_CAT.get(w, w)
            if k in CATEGORIE:
                f["cosa"] = k
                break
    return f


def _voci(f):
    c = f.get("cosa") or []
    return [c] if isinstance(c, str) else list(c)


_comuni = []


def _comune_vicino(lat, lon):
    """Nome del comune piu' vicino al punto (per scrivere 'entro 30 km da Cuneo')."""
    if not _comuni:
        try:
            j = json.loads((Path(__file__).resolve().parent.parent / "data" / "comuni_istat.json").read_text(encoding="utf-8"))
            _comuni.extend((n, la, lo) for n, posti in j["comuni"].items() for la, lo, _ in posti)
        except Exception:
            return ""
    n = min(_comuni, key=lambda c: (c[1] - lat) ** 2 + ((c[2] - lon) * 0.72) ** 2)[0]
    return re.sub(r"(^|[\s'’-])(\w)", lambda m: m.group(1) + m.group(2).upper(), n)


def km(a, lat, lon):
    import math
    if a.get("lat") is None or a.get("lon") is None:
        return None
    p1, p2 = math.radians(lat), math.radians(a["lat"])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(a["lon"] - lon) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def descrivi(f, nomi):
    if f.get("geo"):
        luogo = f"entro {f['geo'][2]} km da {_comune_vicino(f['geo'][0], f['geo'][1])}"
    else:
        luogo = None
    luogo = luogo or (f"provincia di {nomi.get(f['prov'], f['prov'].replace('-', ' ').title())}" if f["prov"] else
             nomi.get(f["reg"], f["reg"].replace("-", " ").title()) if f["reg"] else "tutta Italia")
    voci = _voci(f)
    if f["s"] == "interpelli":
        cosa = ", ".join("personale ATA" if c == "ata" else GRADI.get(c, c) for c in voci) or "tutte le classi"
        return f"Interpelli · {cosa} · {luogo}"
    return f"Esperti · {', '.join(CATEGORIE.get(c, c) for c in voci) or 'tutte le categorie'} · {luogo}"


def corrisponde(f, a, sezione):
    if f["s"] != sezione:
        return False
    if f.get("geo"):
        d = km(a, f["geo"][0], f["geo"][1])
        if d is None or d > f["geo"][2]:
            return False
    if f["prov"] and slug(a.get("provincia")) != f["prov"]:
        return False
    if f["reg"] and slug(a.get("regione")) != f["reg"]:
        return False
    voci = _voci(f)
    if not voci:
        return True
    return any(_va(c, a, sezione) for c in voci)  # basta una delle scelte


def _va(c, a, sezione):
    if sezione == "esperti":
        return a.get("categoria") == c
    if c == "sostegno":
        return bool(a.get("sostegno"))
    if c == "ata":
        return bool(a.get("ata"))
    if c in GRADI:
        return GRADI[c] in (a.get("gradi") or []) or c in (a.get("gradi") or [])
    return c in (a.get("classi") or [])


# ---------------------------------------------------------------- Telegram
def _invia(token, chat, testo):
    for _ in range(3):
        try:
            r = requests.post(f"https://api.telegram.org/bot{token}/sendMessage", timeout=20, data={
                "chat_id": chat, "text": testo, "parse_mode": "HTML", "disable_web_page_preview": "true"}).json()
        except requests.RequestException:
            time.sleep(2)
            continue
        if r.get("ok"):
            return "ok"
        if r.get("error_code") == 429:
            time.sleep(int((r.get("parameters") or {}).get("retry_after", 3)) + 1)
            continue
        if r.get("error_code") in (400, 403):  # bot bloccato o chat sparita
            return "via"
        return "errore"
    return "errore"


def _riga(a, sezione):
    e = html.escape
    if sezione == "interpelli":
        cosa = ", ".join(a.get("classi") or []) or (f"ATA {a['ata']}" if a.get("ata") else "Interpello")
        scad = f" · scade {dt.date.fromisoformat(a['scadenza']).strftime('%d/%m')}" if a.get("scadenza") else ""
        luogo = a.get("comune") or a.get("provincia") or ""
        return f"• <b>{e(cosa)}</b> {e(luogo)}{scad} – <a href=\"{e(a['link'])}\">{e(a.get('scuola') or 'apri')}</a>"
    scad = f" · scade {dt.date.fromisoformat(a['scadenza']).strftime('%d/%m')}" if a.get("scadenza") else ""
    return f"• <b>{e(a.get('comune') or '')}</b>{scad} – <a href=\"{e(a['link'])}\">{e((a.get('titolo') or '')[:90])}</a>"


def _messaggio(intest, lista, sezione, sito, f):
    righe = [intest, ""] + [_riga(a, sezione) for a in lista[:MAX_RIGHE]]
    if len(lista) > MAX_RIGHE:
        righe.append(f"… e altri {len(lista) - MAX_RIGHE}")
    if sito:
        q = []
        codici = [c for c in _voci(f) if c not in TIPI]
        if sezione == "interpelli" and codici:
            q.append("cdc=" + ",".join(codici))
        pag = "interpelli.html" if sezione == "interpelli" else ""
        righe += ["", f"<a href=\"{sito}{pag}{'?' + '&'.join(q) if q else ''}\">Vedi tutto su La Scuola Cerca</a>"]
    return "\n".join(righe)


def notifica(sezione, elementi, data_dir: Path, token, sito=""):
    """Alla fine di un aggiornamento: a ogni iscritto, i nuovi annunci che corrispondono ai suoi filtri."""
    if not token:
        return
    arch = carica(data_dir, token)
    if not arch["utenti"]:
        return
    oggi = dt.date.today().isoformat()
    inviati_tot, tolti = 0, []
    for cid, u in arch["utenti"].items():
        per_filtro = []
        for f in u.get("filtri", []):
            lista = [a for a in elementi if a["id"] not in u.setdefault("inviati", {})
                     and a.get("trovato_il", oggi) >= f.get("dal", oggi) and corrisponde(f, a, sezione)
                     and not (a.get("scadenza") and a["scadenza"] < oggi)]
            if lista:
                per_filtro.append((f, lista))
        for f, lista in per_filtro:
            lista = [a for a in lista if a["id"] not in u["inviati"]]  # gia' mandato per un altro filtro
            if not lista:
                continue
            esito = _invia(token, cid, _messaggio(f"🔔 <b>Novità</b> · {html.escape(descrivi(f, {}))}", lista, sezione, sito, f))
            if esito == "via":
                tolti.append(cid)
                break
            if esito == "ok":
                for a in lista:
                    u["inviati"][a["id"]] = oggi
                inviati_tot += 1
            time.sleep(0.05)
    for cid in tolti:
        arch["utenti"].pop(cid, None)
        arch.setdefault("tolti", {})[cid] = dt.datetime.now().isoformat(timespec="seconds")
    salva(data_dir, token, arch)
    print(f"  [avvisi personali] {sezione}: {inviati_tot} messaggi a {len(arch['utenti'])} iscritti")
