"""
Genera pagine HTML statiche (indicizzabili da Google) per regione e figura,
piu' sitemap.xml e robots.txt. Chiamato da scan.py dopo ogni aggiornamento.

Struttura:
  avvisi/index.html                       -> indice di tutte le pagine
  avvisi/<regione>/index.html             -> tutti gli avvisi di una regione
  avvisi/figura/<figura>/index.html       -> una figura in tutta Italia
  avvisi/<regione>/<figura>/index.html    -> figura + regione
"""
import html
import json
import re
import shutil
import unicodedata
from collections import defaultdict
from pathlib import Path
from urllib.parse import urlencode

NOME_SITO = "La Scuola Cerca"
CF_ANALYTICS = ""   # statistiche: le aggiunge Cloudflare Pages in automatico (Web Analytics attivo sul progetto)

PLURALE = {
    "psicologo": "psicologi e sportello d'ascolto",
    "formatore": "formatori ed esperti esterni",
    "tutor": "tutor",
    "madrelingua": "esperti madrelingua",
    "rspp": "RSPP e sicurezza",
    "dpo": "DPO e privacy",
    "collaudo": "progettisti e collaudatori",
    "asacom": "assistenti alla comunicazione ed educatori",
    "mediatore": "mediatori linguistici e culturali",
    "orientatore": "orientatori e coach",
}

CSS = """*{box-sizing:border-box}body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:#f6f5f1;color:#1d1d1f;line-height:1.5}
header{background:#0f5c4d;color:#fff;padding:13px 16px 0}header .w{max-width:860px;margin:auto}header a{color:#fff;text-decoration:none;font-weight:600}header .brand{font-weight:800;font-size:1.3rem}
header nav{display:flex;gap:4px;margin-top:10px}header nav a{flex:1;text-align:center;font-size:.8rem;padding:9px 3px;border-radius:10px 10px 0 0;white-space:nowrap}header nav a.on{background:#f6f5f1;color:#0f5c4d}
main{max-width:860px;margin:auto;padding:16px}h1{font-size:1.45rem;margin:4px 0 8px;letter-spacing:-.01em}.intro{color:#4a4a50;margin:0 0 14px}
.cta{display:inline-block;background:#0f5c4d;color:#fff;padding:9px 14px;border-radius:10px;text-decoration:none;font-weight:600;font-size:.92rem;margin-bottom:14px}
.card{background:#fff;border:1px solid #e4e2dc;border-radius:14px;padding:14px 16px;margin-bottom:10px}.card h2{font-size:1rem;margin:0 0 6px}
.card h2 a{color:#1d1d1f;text-decoration:none}.meta{color:#6b6b70;font-size:.86rem}.tag{display:inline-block;background:#e3f0ec;color:#0f5c4d;font-size:.75rem;font-weight:600;border-radius:6px;padding:2px 8px;margin-bottom:6px}
nav.rel{margin-top:22px}nav.rel h3{font-size:1rem;margin:14px 0 6px}nav.rel a{display:inline-block;margin:0 6px 8px 0;padding:5px 10px;background:#fff;border:1px solid #e4e2dc;border-radius:999px;color:#0f5c4d;text-decoration:none;font-size:.85rem}
.vuoto{color:#6b6b70;background:#fff;border:1px dashed #e4e2dc;border-radius:14px;padding:18px}footer{max-width:860px;margin:24px auto;padding:0 16px 30px;color:#6b6b70;font-size:.8rem}"""


def slug(testo):
    t = unicodedata.normalize("NFKD", testo or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-") or "altro"


def _e(s):
    return html.escape(str(s or ""), quote=True)


def _n(n):
    return "1 avviso" if n == 1 else f"{n} avvisi"


def _data(iso):
    mesi = "gen feb mar apr mag giu lug ago set ott nov dic".split()
    try:
        a, m, g = iso.split("-")
        return f"{int(g)} {mesi[int(m) - 1]} {a}"
    except (ValueError, IndexError, AttributeError):
        return iso or ""


def _riga_avviso(a):
    return (
            f'<article class="card"><span class="tag">{_e(a.get("categoria_label"))}</span>'
            f'<h2><a href="{_e(a["link"])}" rel="nofollow noopener" target="_blank">{_e(a["titolo"])}</a></h2>'
            f'<div class="meta">🏫 {_e(a["scuola"])} · 📍 {_e(a["comune"])}'
            f'{" (" + _e(a["provincia"]) + ")" if a.get("provincia") else ""} · trovato il {_data(a.get("trovato_il"))}</div></article>')


def _pagina(base, profondita, titolo, descrizione, h1, intro, avvisi, correlati, url_canonico,
            righe=None, cta=("", "🔍 Cerca e filtra tutti gli avvisi"), vuoto=None):
    su = "../" * profondita
    pronte = righe
    righe = list(pronte or [])
    for a in ([] if pronte is not None else avvisi[:200]):
        righe.append(_riga_avviso(a))
    if not righe:
        righe.append(vuoto or ('<p class="vuoto">Al momento non ci sono avvisi aperti in questa sezione. '
                               'La pagina si aggiorna ogni mattina.</p>'))
    blocchi = []
    for titolo_blocco, links in correlati:
        if links:
            blocchi.append(f"<h3>{_e(titolo_blocco)}</h3>" + "".join(
                f'<a href="{su}{_e(href)}">{_e(testo)}</a>' for href, testo in links))
    canon = f'<link rel="canonical" href="{_e(base + url_canonico)}">' if base else ""
    return f"""<!DOCTYPE html>
<html lang="it"><head><script>(function(h,p){{if(h.endsWith("github.io")||h.endsWith("pages.dev")||h==="www.lascuolacerca.it")location.replace("https://lascuolacerca.it"+(h.endsWith("github.io")?p.replace(/^\\/lascuolacerca/,""):p)+location.search+location.hash);}})(location.hostname,location.pathname);</script><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(titolo)}</title><meta name="description" content="{_e(descrizione)}">{canon}
<link rel="icon" href="{su}favicon.ico" sizes="48x48"><link rel="icon" href="{su}favicon.svg" type="image/svg+xml"><link rel="apple-touch-icon" href="{su}apple-touch-icon.png"><link rel="manifest" href="{su}site.webmanifest"><meta name="theme-color" content="#0f5c4d"><meta property="og:site_name" content="{NOME_SITO}">
<style>{CSS}</style></head><body>
<header><div class="w"><a class="brand" href="{su}"><img src="{su}favicon.svg" width="22" height="22" alt="" style="vertical-align:-4px;margin-right:6px">{NOME_SITO}</a>
<nav><a href="{su}"{' class="on"' if url_canonico.startswith("avvisi") else ""}>🧑‍🏫 Esperti esterni</a><a href="{su}interpelli.html"{' class="on"' if url_canonico.startswith("interp") else ""}>📚 Interpelli</a><a href="{su}mappa.html">🗺️ Mappa</a></nav></div></header>
<main><h1>{_e(h1)}</h1><p class="intro">{_e(intro)}</p>
<a class="cta" href="{su}{_e(cta[0])}"{' rel="nofollow"' if "?" in cta[0] else ""}>{_e(cta[1])}</a>
{"".join(righe)}
<nav class="rel">{"".join(blocchi)}</nav></main>
<footer>Avvisi raccolti automaticamente dagli albi online delle scuole: verifica sempre requisiti e scadenze sul documento ufficiale.
Sito non affiliato al Ministero dell'Istruzione e del Merito. · <a href="{su}chi-siamo.html">Chi siamo</a> · <a href="{su}privacy.html">Privacy e cookie</a><br>© 2026–2027 La Scuola Cerca · <a href="{su}chi-siamo.html#riuso">Citare e linkare il sito</a></footer>
<script>if("serviceWorker" in navigator)navigator.serviceWorker.register("/sw.js").catch(()=>{{}});</script><script src="/installa.js" defer></script>
{CF_ANALYTICS}</body></html>"""


# Motori di ricerca: tutto, compresi i dati (Google li usa per vedere la pagina come un visitatore).
# Assistenti che citano il sito e mandano visite (ChatGPT, Gemini, Claude...): le pagine.
# Raccolta di massa e addestramento delle IA: niente. Vale solo per i programmi che rispettano robots.txt.
ROBOTS = "".join(f"User-agent: {b}\n" for b in ("Googlebot", "Bingbot", "DuckDuckBot", "Applebot")) + "Allow: /\n\n" + "".join(
    f"User-agent: {b}\n" for b in (
        "GPTBot", "CCBot", "ClaudeBot", "anthropic-ai", "Google-Extended", "Applebot-Extended", "Bytespider", "Amazonbot",
        "meta-externalagent", "FacebookBot", "cohere-ai", "Diffbot", "omgili", "omgilibot", "ImagesiftBot", "Scrapy",
        "AhrefsBot", "SemrushBot", "MJ12bot", "DotBot", "DataForSeoBot", "PetalBot")) + "Disallow: /\n\n" + (
    "User-agent: *\nDisallow: /data/\n\n")


def _tra(s, nome, contenuto):
    a, b = f"<!--{nome}-->", f"<!--/{nome}-->"
    if s.count(a) != 1 or s.count(b) != 1:
        raise ValueError(f"segnaposto {nome} mancante nel modello")
    return s[:s.index(a) + len(a)] + contenuto + s[s.index(b):]


def _dedicata(modello, base, titolo, descrizione, h1, intro, righe, correlati, url, filtro, vuoto, extra=""):
    """Pagina di una provincia, classe, figura o regione: e' la pagina della lista (index.html o interpelli.html)
    con titolo, annunci e filtro propri. Cosi' chi arriva da Google trova il sito intero, non una pagina a parte."""
    interpelli = "interpelli.js" in modello
    s = re.sub(r"<!--SOLO-PRINCIPALE-->.*?<!--/SOLO-PRINCIPALE-->", "", modello, flags=re.S)
    s = re.sub(r"<title>.*?</title>", lambda m: f"<title>{_e(titolo)}</title>", s, count=1, flags=re.S)
    s = re.sub(r'<meta name="description" content="[^"]*">', lambda m: f'<meta name="description" content="{_e(descrizione)}">'
               + (f'<link rel="canonical" href="{_e(base + url)}">' if base else ""), s, count=1)
    s = s.replace('<meta charset="utf-8">', '<meta charset="utf-8"><base href="/">', 1)
    dati = {"FILTRO": urlencode(filtro), "LISTA": "/interpelli" if interpelli else "/",
            "TITOLO_LISTA": "Interpelli docenti e ATA" if interpelli else "Avvisi per esperti esterni"}
    s = s.replace("<body>", '<body class="mirata"><script>' + "".join(
        f"window.{k}={json.dumps(v, ensure_ascii=False)};".replace("<", "\\u003c") for k, v in dati.items()) + "</script>", 1)
    s = _tra(s, "TITOLO", f"<h1>{_e(h1)}</h1>\n  <p>{_e(intro)}</p>")
    s = _tra(s, "ANNUNCI", "\n" + "\n".join(righe or [vuoto]) + "\n")
    s = s.replace('<section class="indice">', extra.strip() + '<section class="indice">', 1)
    s = _tra(s, "LINK", "".join(_links(t, l) for t, l in correlati if l) + "\n")
    return re.sub(r"<!--/?(?:TITOLO|ANNUNCI|LINK)-->", "", s)


def scrivi_sitemap(root: Path, base: str, oggi: str):
    """sitemap con le pagine principali + tutte le pagine statiche presenti su disco"""
    if not base:
        return
    urls = ["", "interpelli", "mappa", "copertura", "chi-siamo"]  # indirizzi finali: Cloudflare Pages toglie ".html" con un 308
    for cartella in ("avvisi", "interpelli-docenti"):
        urls += sorted(str(f.parent.relative_to(root)) + "/" for f in (root / cartella).rglob("index.html"))
    voci = "".join(f"<url><loc>{_e(base + u)}</loc><lastmod>{oggi}</lastmod></url>" for u in urls)
    (root / "sitemap.xml").write_text(
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{voci}</urlset>\n', encoding="utf-8")
    (root / "robots.txt").write_text(ROBOTS + f"Sitemap: {base}sitemap.xml\n", encoding="utf-8")


# ---------------------------------------------------------------- blocchi statici in index.html e interpelli.html
# Le due pagine principali caricano l'elenco con JavaScript: qui si scrivono nel testo gli ultimi annunci e i link
# a regioni, province e classi, tra <!--NOME--> e <!--/NOME-->. Il JavaScript poi sostituisce l'elenco con quello completo.
def _blocco(root: Path, file: str, nome: str, contenuto: str):
    p = root / file
    s = p.read_text(encoding="utf-8")
    a, b = f"<!--{nome}-->", f"<!--/{nome}-->"
    if s.count(a) != 1 or s.count(b) != 1:
        print(f"  [pagine] {file}: segnaposto {nome} mancante")
        return
    nuovo = s[:s.index(a) + len(a)] + contenuto + s[s.index(b):]
    if nuovo != s:
        p.write_text(nuovo, encoding="utf-8")


def _links(titolo, links):
    return f"\n<h3>{_e(titolo)}</h3><p>" + "\n".join(f'<a href="{_e(h)}">{_e(t)}</a>' for h, t in links) + "</p>"


def _recenti(lista, n=30):
    return sorted(lista, key=lambda a: (a.get("trovato_il") or "", a.get("id") or ""), reverse=True)[:n]


def _in(r):
    return {"Lazio": "nel Lazio", "Marche": "nelle Marche"}.get(r, "in " + r)


def genera(avvisi, root: Path, base_url: str, oggi: str):
    base = (base_url or "").rstrip("/") + "/" if base_url else ""
    out = root / "avvisi"
    modello = (root / "index.html").read_text(encoding="utf-8")
    # le pagine figura+regione gia' pubblicate restano anche se per ora non hanno avvisi: Google le conosce gia'
    prima = {(f.parent.parent.name, f.parent.name) for f in out.glob("*/*/index.html")} if out.exists() else set()
    if out.exists():
        shutil.rmtree(out)  # rigenera da zero: niente pagine vecchie orfane
    pagine = []  # url relativi per la sitemap

    per_reg = defaultdict(list)
    per_cat = defaultdict(list)
    per_reg_cat = defaultdict(list)
    for a in avvisi:
        r, c = a.get("regione") or "Altro", a.get("categoria") or "formatore"
        per_reg[r].append(a)
        per_cat[c].append(a)
        per_reg_cat[(r, c)].append(a)

    nomi_reg = {slug(r): r for r in per_reg}
    for sr, c in prima:
        if c in PLURALE and sr in nomi_reg:
            per_reg_cat[(nomi_reg[sr], c)]  # crea la voce vuota
    for c in PLURALE:
        per_cat[c]
    regioni = sorted(per_reg)
    link_regioni = [(f"avvisi/{slug(r)}/", r) for r in regioni]
    link_figure = [(f"avvisi/figura/{c}/", PLURALE.get(c, c).capitalize())
                   for c in PLURALE if c in per_cat]

    VUOTO = ('<p class="empty">In questo momento non ci sono avvisi aperti. La pagina si aggiorna ogni mattina.</p>')

    def dedicata(rel, titolo, descrizione, h1, intro, lista, correlati, filtro):
        scrivi(rel, _dedicata(modello, base, titolo, descrizione, h1, intro, [_riga_avviso(a) for a in _recenti(lista, 60)],
                              correlati, rel, filtro, VUOTO))

    def scrivi(rel, contenuto):
        p = root / rel / "index.html"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(contenuto, encoding="utf-8")
        pagine.append(rel)

    # pagine per regione
    for r in regioni:
        lista = per_reg[r]
        figure_qui = [(f"avvisi/{slug(r)}/{c}/", PLURALE.get(c, c).capitalize())
                      for c in PLURALE if (r, c) in per_reg_cat]
        dedicata(
            f"avvisi/{slug(r)}/",
            f"Avvisi esperti esterni nelle scuole – {r} | {NOME_SITO}",
            f"{_n(len(lista))} delle scuole {_in(r)} per psicologi, formatori, tutor, madrelingua ed esperti esterni. Aggiornato ogni giorno, gratis.",
            f"Avvisi per esperti esterni nelle scuole {_in(r)}",
            f"{_n(len(lista))}, raccolti dagli albi delle scuole e aggiornati ogni mattina.",
            lista, [("Per figura " + _in(r), figure_qui), ("Altre regioni", link_regioni)],
            {"regione": r})

    # pagine per figura (tutta Italia)
    for c, lista in per_cat.items():
        nome = PLURALE.get(c, c)
        reg_qui = [(f"avvisi/{slug(r)}/{c}/", r) for r in regioni if (r, c) in per_reg_cat]
        dedicata(
            f"avvisi/figura/{c}/",
            f"Bandi scuole per {nome} – tutta Italia | {NOME_SITO}",
            f"{_n(len(lista))} delle scuole italiane per {nome}. Raccolti dagli albi online e aggiornati ogni giorno, gratis.",
            f"Avvisi delle scuole per {nome}",
            f"{_n(len(lista))} in tutta Italia, raccolti dagli albi delle scuole e aggiornati ogni mattina.",
            lista, [("Per regione", reg_qui), ("Altre figure", link_figure)],
            {"cat": c})

    # pagine figura + regione
    for (r, c), lista in per_reg_cat.items():
        nome = PLURALE.get(c, c)
        dedicata(
            f"avvisi/{slug(r)}/{c}/",
            f"Bandi {nome} nelle scuole – {r} | {NOME_SITO}",
            f"{_n(len(lista))} delle scuole {_in(r)} per {nome}. Aggiornato ogni giorno, gratis.",
            f"Avvisi per {nome} nelle scuole {_in(r)}",
            f"{_n(len(lista))}, raccolti dagli albi delle scuole e aggiornati ogni mattina.",
            lista, [(f"Tutti gli avvisi {_in(r)}", [(f"avvisi/{slug(r)}/", r)]),
                    (f"{nome.capitalize()} in altre regioni",
                     [(f"avvisi/{slug(x)}/{c}/", x) for x in regioni if (x, c) in per_reg_cat and x != r])],
            {"regione": r, "cat": c})

    # indice
    scrivi("avvisi/", _pagina(
        base, 1,
        f"Avvisi per esperti esterni nelle scuole per regione e figura | {NOME_SITO}",
        "Sfoglia gli avvisi delle scuole italiane per psicologi, formatori, tutor, madrelingua ed esperti esterni, divisi per regione e figura.",
        "Sfoglia gli avvisi per regione e figura",
        f"{_n(len(avvisi))} raccolti dagli albi online delle scuole italiane.",
        [], [("Per regione", link_regioni), ("Per figura", link_figure)], "avvisi/"))

    aperti = [a for a in avvisi if (a.get("scadenza") or "9999") >= oggi]
    _blocco(root, "index.html", "ANNUNCI", "\n" + "\n".join(_riga_avviso(a) for a in _recenti(aperti)) + "\n")
    _blocco(root, "index.html", "LINK", _links("Avvisi per figura", link_figure) + _links("Avvisi per regione", link_regioni) + "\n")

    scrivi_sitemap(root, base, oggi)
    return len(pagine)


# ---------------------------------------------------------------- interpelli
# interpelli-docenti/index.html, interpelli-docenti/<provincia>/, interpelli-docenti/classe/<codice>/
# Pagine senza date "di oggi": se gli interpelli non cambiano, i file restano identici (niente commit inutili).
PICCOLE = {"Nell'", "Di", "E", "Del", "Della", "D'", "In"}


def _bel_nome(nome):
    parti = re.split(r"(\s+|-)", nome.strip().title())
    return "".join(p.lower() if i and p in PICCOLE else p for i, p in enumerate(parti)).replace("Nell'emilia", "nell'Emilia").replace("Forli'", "Forlì")\
        .replace("Monza e della Brianza", "Monza e Brianza")  # come la cerca la gente


def _ni(n):
    return "1 interpello aperto" if n == 1 else f"{n} interpelli aperti"


def _top(valori, k=3):
    conta = defaultdict(int)
    for v in valori:
        if v:
            conta[v] += 1
    return ", ".join(x for x, _ in sorted(conta.items(), key=lambda x: (-x[1], x[0]))[:k])


def _top_classi(lista):
    return _top([c.upper() for a in lista for c in a.get("classi") or []] or [a.get("ata") for a in lista])


def _top_prov(lista):
    return _top([_bel_nome(a["provincia"]) for a in lista if a.get("provincia")])


def _ultimo(lista):
    # giorno in cui e' stato trovato l'interpello piu' recente (data_atto a volte e' sbagliata):
    # cambia solo quando cambiano gli interpelli, quindi niente commit inutili
    d = max((a.get("trovato_il") or "" for a in lista), default="")
    return f"Ultimo aggiunto il {_data(d)}. " if d else ""


def _riga_interpello(a, su):
    cosa = ", ".join(a.get("classi") or []) or (a.get("ata") and "ATA – " + a["ata"]) or "Interpello"
    if a.get("sostegno") and "sostegno" not in cosa.lower():
        cosa += " · sostegno"
    scad = f" · scade il {_data(a['scadenza'])}" if a.get("scadenza") else ""
    return (f'<article class="card"><span class="tag">{_e(cosa)}</span>'
            f'<h2><a href="{_e(a["link"])}" rel="nofollow noopener" target="_blank">{_e(a["titolo"][:180])}</a></h2>'
            f'<div class="meta">🏫 {_e(a["scuola"])} · 📍 {_e(a.get("comune"))}'
            f'{" (" + _e(a["provincia"]) + ")" if a.get("provincia") else ""}{scad}</div></article>')


def _chiusi(titolo, lista, aperti):
    """Ultimi interpelli gia' chiusi: si mostrano quando quelli aperti sono pochi."""
    if not lista or aperti >= 10:
        return ""
    righe = []
    for x in sorted(lista, key=lambda x: x["s"] or x["t"], reverse=True)[:10]:
        cosa = ", ".join(x["classi"]) or "ATA – " + x["ata"]
        luogo = (x["comune"] + (f" ({x['provincia']})" if x["provincia"] and x["provincia"] != x["comune"] else "")) or x["provincia"]
        quando = f"scaduto il {_data(x['s'])}" if x["s"] else f"trovato il {_data(x['t'])}, ora chiuso"
        righe.append(f"<li><b>{_e(cosa)}</b> · {_e(x['scuola'])}{' · ' + _e(luogo) if luogo else ''} <span>{quando}</span></li>")
    return (f'\n<section class="chiusi" id="chiusi"><h2>{_e(titolo)}</h2><p>Non si può più rispondere: servono per vedere dove e quando escono.</p>'
            f'<ul>{"".join(righe)}</ul></section>\n')


def genera_interpelli(interpelli, root: Path, base_url: str, oggi: str, classi_nomi=None, chiusi=None):
    base = (base_url or "").rstrip("/") + "/" if base_url else ""
    out = root / "interpelli-docenti"
    modello = (root / "interpelli.html").read_text(encoding="utf-8")
    classi_nomi = classi_nomi or {}
    aperti = [a for a in interpelli if (a.get("scadenza") or "9999") >= oggi]
    # elenco province fisso (da anagrafe scuole) + quelle viste negli interpelli: URL stabili
    prov = {}  # slug -> (nome, regione)
    filtro = {}  # slug -> nome provincia come nel filtro di interpelli.html
    import csv
    for f in ("scuole.csv", "scuole_paritarie.csv"):
        try:
            with open(root / "data" / f, encoding="utf-8") as fh:
                for r in csv.DictReader(fh):
                    if r.get("PROVINCIA") and r.get("REGIONE"):
                        prov.setdefault(slug(r["PROVINCIA"]), (_bel_nome(r["PROVINCIA"]), _bel_nome(r["REGIONE"])))
                        filtro.setdefault(slug(r["PROVINCIA"]), r["PROVINCIA"].strip().title())
        except FileNotFoundError:
            pass
    for k, n, r in (("aosta", "Aosta", "Valle d'Aosta"), ("trento", "Trento", "Trentino-Alto Adige"),
                    ("bolzano", "Bolzano", "Trentino-Alto Adige")):
        prov.setdefault(k, (n, r))
    per_prov, per_cl = defaultdict(list), defaultdict(list)
    ch_prov, ch_cl = defaultdict(list), defaultdict(list)
    for x in chiusi or []:
        if x["provincia"]:
            ch_prov[slug(x["provincia"])].append(x)
        for c in x["classi"]:
            ch_cl[c].append(x)
    for a in aperti:
        if a.get("provincia"):
            k = slug(a["provincia"])
            prov[k] = (prov.get(k, (_bel_nome(a["provincia"]),))[0], a.get("regione") or prov.get(k, ("", ""))[1])
            filtro[k] = a["provincia"]
            per_prov[k].append(a)
        for c in a.get("classi") or []:
            per_cl[c.upper()].append(a)
    codici = sorted(set(classi_nomi) | set(per_cl) | set(ch_cl))

    nuovi = {}  # percorso relativo -> html

    def nome_cl(c):
        return f"{c} – {classi_nomi[c]}" if c in classi_nomi else c

    per_regione = defaultdict(list)
    for k, (n, r) in prov.items():
        per_regione[r].append((k, n))
    link_prov_reg = lambda r: [(f"interpelli-docenti/{k}/", n) for k, n in sorted(per_regione[r], key=lambda x: x[1])]
    link_cl_top = [(f"interpelli-docenti/classe/{c.lower()}/", c) for c, _ in
                   sorted(per_cl.items(), key=lambda x: -len(x[1]))[:30]]

    for k, (n, r) in prov.items():
        lista = per_prov.get(k, [])
        cl_qui = sorted({c.upper() for a in lista for c in a.get("classi") or []})
        nuovi[f"interpelli-docenti/{k}/"] = _dedicata(
            modello, base,
            (f"Interpelli {n}: {len(lista)} aperti, docenti e ATA | {NOME_SITO}" if lista
             else f"Interpelli {n} – supplenze docenti e ATA | {NOME_SITO}"),
            (f"{_ni(len(lista)).capitalize()} nelle scuole della provincia di {n} ({r})"
             + (f", tra cui {_top_classi(lista)}" if _top_classi(lista) else "")
             + f". {_ultimo(lista)}Aggiornati più volte al giorno, gratis e senza registrazione." if lista
             else f"Interpelli aperti nelle scuole della provincia di {n} ({r}) per supplenze di docenti e personale ATA. "
             f"Aggiornati più volte al giorno, gratis e senza registrazione."),
            f"Interpelli nelle scuole della provincia di {n}",
            (f"{_ni(len(lista)).capitalize()} per docenti e ATA, dalle scuole e dall'ufficio scolastico. " if lista else "")
            + "Aggiornati più volte al giorno.",
            [_riga_interpello(a, "") for a in lista[:60]],
            [("Classi di concorso richieste qui", [(f"interpelli-docenti/classe/{c.lower()}/", c) for c in cl_qui]),
                 (f"Altre province – {r}", [x for x in link_prov_reg(r) if x[0] != f"interpelli-docenti/{k}/"]),
                 ("Tutte le province", [("interpelli-docenti/", "Elenco completo")])],
            f"interpelli-docenti/{k}/", {"provincia": filtro.get(k, n)},
            f'<p class="empty">In questo momento non ci sono interpelli aperti nella provincia di {_e(n)}. '
            'La pagina si aggiorna più volte al giorno.</p>',
            _chiusi(f"Ultimi interpelli chiusi in provincia di {n}", ch_prov[k], len(lista)))

    for c in codici:
        lista = per_cl.get(c, [])
        prov_qui = sorted({(slug(a["provincia"]), a["provincia"]) for a in lista if a.get("provincia")}, key=lambda x: x[1])
        nuovi[f"interpelli-docenti/classe/{c.lower()}/"] = _dedicata(
            modello, base,
            (f"Interpelli {nome_cl(c)}: {len(lista)} aperti in Italia | {NOME_SITO}" if lista
             else f"Interpelli {nome_cl(c)} – tutta Italia | {NOME_SITO}"),
            (f"{_ni(len(lista)).capitalize()} per {nome_cl(c)} nelle scuole italiane"
             + (f", anche a {_top_prov(lista)}" if _top_prov(lista) else "")
             + f". {_ultimo(lista)}Aggiornati più volte al giorno, gratis e senza registrazione." if lista
             else f"Interpelli aperti per {nome_cl(c)} nelle scuole italiane. Aggiornati più volte al giorno, gratis e senza registrazione."),
            f"Interpelli per {nome_cl(c)}",
            (f"{_ni(len(lista)).capitalize()} nelle scuole di tutta Italia. " if lista else "Supplenze nelle scuole di tutta Italia. ")
            + "Aggiornati più volte al giorno.",
            [_riga_interpello(a, "") for a in lista[:60]],
            [("Province con interpelli per " + c, [(f"interpelli-docenti/{k}/", n) for k, n in prov_qui]),
                 ("Altre classi di concorso", [x for x in link_cl_top if x[1] != c])],
            f"interpelli-docenti/classe/{c.lower()}/", {"cdc": c},
            f'<p class="empty">In questo momento non ci sono interpelli aperti per {_e(c)}. '
            'La pagina si aggiorna più volte al giorno.</p>',
            _chiusi(f"Ultimi interpelli {c} chiusi", ch_cl[c], len(lista)))

    nuovi["interpelli-docenti/"] = _pagina(
        base, 1,
        f"Interpelli docenti e ATA per provincia e classe di concorso | {NOME_SITO}",
        "Interpelli per supplenze nelle scuole italiane divisi per provincia e classe di concorso. Gratis, senza registrazione.",
        "Interpelli per provincia e classe di concorso",
        f"{len(aperti)} interpelli aperti raccolti dagli albi delle scuole e dagli uffici scolastici.",
        [], [(r, link_prov_reg(r)) for r in sorted(per_regione) if r]
            + [("Classi di concorso più richieste", link_cl_top)],
        "interpelli-docenti/", righe=[], cta=("interpelli.html", "🔍 Cerca e filtra tutti gli interpelli"),
        vuoto=" ")

    recenti = _recenti([a for a in aperti if a.get("classi") or a.get("ata")])
    _blocco(root, "interpelli.html", "ANNUNCI", "\n" + "\n".join(_riga_interpello(a, "") for a in recenti) + "\n")
    _blocco(root, "interpelli.html", "LINK",
            _links("Interpelli per classe di concorso", sorted(link_cl_top, key=lambda x: x[1]))
            + "\n<h3>Interpelli per provincia</h3>"
            + "".join(f"\n<p><b>{_e(r)}</b> " + "\n".join(f'<a href="{_e(h)}">{_e(t)}</a>' for h, t in link_prov_reg(r)) + "</p>"
                      for r in sorted(per_regione) if r) + "\n")

    # scrive solo i file cambiati e toglie quelli spariti
    scritti = 0
    for rel, contenuto in nuovi.items():
        f = root / rel / "index.html"
        if not f.exists() or f.read_text(encoding="utf-8") != contenuto:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(contenuto, encoding="utf-8")
            scritti += 1
    validi = {str((root / rel / "index.html")) for rel in nuovi}
    if out.exists():
        for f in out.rglob("index.html"):
            if str(f) not in validi:
                f.unlink()
        for d in sorted(out.rglob("*"), reverse=True):
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
    scrivi_sitemap(root, base, oggi)
    return len(nuovi), scritti
