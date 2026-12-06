"""
Legge i messaggi scritti al bot (getUpdates) e gestisce le iscrizioni agli avvisi personali.
Lanciato dal workflow "Comandi bot" ogni pochi minuti. Comandi:
  /start [filtro]   iscrizione (il filtro arriva dal pulsante del sito)
  testo libero      es. "interpelli Cuneo A022", "sostegno Torino", "esperti Piemonte psicologo"
  /lista            i tuoi avvisi        /togli N   toglie l'avviso N        /stop   toglie tutto
"""
import csv
import datetime as dt
import html
import json
import os
from pathlib import Path

import requests

import iscrizioni as isc

DATA = Path(__file__).resolve().parent.parent / "data"
SITO = os.environ.get("SITO_URL", "https://lascuolacerca.it/")
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TOKEN}/"

AIUTO = (
    "Ti avviso io quando esce un interpello o un avviso per esperti che fa per te. Gratis.\n\n"
    "<b>Come iscriversi</b>\n"
    "• dal sito: scegli provincia e classe di concorso e tocca <i>🔔 Avvisami su Telegram</i>\n"
    "• oppure scrivimi qui, per esempio:\n"
    "   <code>interpelli Cuneo A022</code>\n"
    "   <code>sostegno Torino</code>\n"
    "   <code>ATA Milano</code>\n"
    "   <code>esperti Piemonte psicologo</code>\n\n"
    "<b>Comandi</b>\n/lista – i tuoi avvisi\n/togli 2 – toglie l'avviso n. 2\n/stop – toglie tutto e cancella i tuoi dati\n\n"
    f"Salvo solo l'id di questa chat e i filtri che scegli (cifrati): {SITO}privacy.html")


def nomi_luoghi():
    """slug -> nome per province e regioni (da anagrafe scuole + interpelli)."""
    prov, reg = {}, {}
    for f in ("scuole.csv", "scuole_paritarie.csv"):
        try:
            with open(DATA / f, encoding="utf-8-sig") as fh:
                for r in csv.DictReader(fh):
                    if r.get("PROVINCIA"):
                        prov.setdefault(isc.slug(r["PROVINCIA"]), r["PROVINCIA"].title())
                    if r.get("REGIONE"):
                        reg.setdefault(isc.slug(r["REGIONE"]), r["REGIONE"].title())
        except FileNotFoundError:
            pass
    for f in ("interpelli.json", "avvisi.json"):
        try:
            for a in json.loads((DATA / f).read_text(encoding="utf-8")):
                if a.get("provincia"):
                    prov[isc.slug(a["provincia"])] = a["provincia"]
                if a.get("regione"):
                    reg[isc.slug(a["regione"])] = a["regione"]
        except (FileNotFoundError, json.JSONDecodeError):
            pass
    for k, n in (("aosta", "Aosta"), ("trento", "Trento"), ("bolzano", "Bolzano")):
        prov.setdefault(k, n)
    return prov, reg


def aperti(sezione):
    f = "interpelli.json" if sezione == "interpelli" else "avvisi.json"
    oggi = dt.date.today().isoformat()
    try:
        lista = json.loads((DATA / f).read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []
    lista = [a for a in lista if not (a.get("scadenza") and a["scadenza"] < oggi)]
    lista.sort(key=lambda a: (a.get("scadenza") or "9999") if sezione == "interpelli" else "", reverse=False)
    return lista


def main():
    arch = isc.carica(DATA, TOKEN)
    prov, reg = nomi_luoghi()
    nomi = {**reg, **prov}
    try:
        chat_noti = json.loads((DATA / "telegram_chat.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        chat_noti = {}
    me = requests.get(API + "getMe", timeout=20).json().get("result", {})
    (DATA / "telegram_bot.json").write_text(json.dumps({"username": me.get("username", "")}), encoding="utf-8")

    r = requests.get(API + "getUpdates", params={"offset": arch.get("offset", 0) + 1 if arch.get("offset") else None,
                                                  "timeout": 0}, timeout=30).json()
    aggiornamenti = r.get("result", [])
    adesso = dt.datetime.now().isoformat(timespec="seconds")
    oggi = dt.date.today().isoformat()
    n_cmd = 0
    for u in aggiornamenti:
        arch["offset"] = max(arch.get("offset", 0), u["update_id"])
        # canali: come prima, il bot si segna l'id dei canali in cui e' amministratore
        chat = (u.get("my_chat_member") or u.get("channel_post") or u.get("edited_channel_post") or {}).get("chat") or {}
        if chat.get("type") == "channel" and chat.get("title"):
            chat_noti[chat["title"]] = chat["id"]
            continue
        msg = u.get("message") or {}
        if (msg.get("chat") or {}).get("type") != "private" or not msg.get("text"):
            continue
        cid, testo = str(msg["chat"]["id"]), msg["text"].strip()
        n_cmd += 1
        utente = arch["utenti"].get(cid) or {"filtri": [], "inviati": {}}
        comando = testo.split()[0].split("@")[0].lower() if testo.startswith("/") else ""
        risposta, nuovo = None, None

        if comando == "/start":
            payload = testo.split(maxsplit=1)[1] if " " in testo else ""
            nuovo = isc.da_payload(payload)
            if not nuovo:
                risposta = "👋 Ciao! " + AIUTO
        elif comando in ("/aiuto", "/help"):
            risposta = AIUTO
        elif comando == "/lista":
            if utente["filtri"]:
                risposta = "<b>I tuoi avvisi</b>\n" + "\n".join(
                    f"{i}. {html.escape(isc.descrivi(f, nomi))}" for i, f in enumerate(utente["filtri"], 1)) + \
                    "\n\nPer toglierne uno: /togli seguito dal numero. Per toglierli tutti: /stop"
            else:
                risposta = "Non hai avvisi attivi. " + AIUTO
        elif comando == "/togli":
            try:
                i = int(testo.split()[1]) - 1
                tolto = utente["filtri"].pop(i)
                utente["agg"] = adesso
                arch["utenti"][cid] = utente
                risposta = f"Tolto: {html.escape(isc.descrivi(tolto, nomi))}"
            except (IndexError, ValueError):
                risposta = "Scrivi /togli seguito dal numero dell'avviso (lo vedi con /lista)."
        elif comando == "/stop":
            arch["utenti"].pop(cid, None)
            arch.setdefault("tolti", {})[cid] = adesso
            risposta = "Fatto: non ti scrivo più. Se cambi idea, scrivimi di nuovo quando vuoi."
        elif comando:
            risposta = AIUTO
        else:
            nuovo = isc.da_testo(testo, prov, reg)
            if not (nuovo["prov"] or nuovo["reg"] or nuovo["cosa"]):
                nuovo, risposta = None, "Non ho capito 🙈 " + AIUTO

        if nuovo:
            nuovo["dal"] = oggi
            chiave = lambda f: (f["s"], f["prov"], f["reg"], f["cosa"])
            if any(chiave(f) == chiave(nuovo) for f in utente["filtri"]):
                risposta = f"Questo avviso ce l'hai già: {html.escape(isc.descrivi(nuovo, nomi))}"
            elif len(utente["filtri"]) >= isc.MAX_FILTRI:
                risposta = f"Puoi avere al massimo {isc.MAX_FILTRI} avvisi: togline uno con /lista e /togli."
            else:
                utente["filtri"].append(nuovo)
                utente["agg"] = adesso
                arch["utenti"][cid] = utente
                arch.get("tolti", {}).pop(cid, None)
                ora = [a for a in aperti(nuovo["s"]) if isc.corrisponde(nuovo, a, nuovo["s"])]
                for a in ora:
                    utente["inviati"][a["id"]] = oggi  # questi li vede adesso: dopo arrivano solo i nuovi
                intest = (f"✅ <b>Avviso attivato</b>\n{html.escape(isc.descrivi(nuovo, nomi))}\n\n"
                          "Ti scrivo appena esce qualcosa di nuovo.")
                if ora:
                    risposta = isc._messaggio(intest + f"\n\n<b>Aperti adesso ({len(ora)}):</b>", ora, nuovo["s"], SITO, nuovo)
                else:
                    risposta = intest + "\n\nIn questo momento non c'è niente di aperto."
                risposta += f"\n\n/lista per vedere i tuoi avvisi · /stop per smettere\nPrivacy: {SITO}privacy.html"
        if risposta:
            if isc._invia(TOKEN, cid, risposta) == "via":
                arch["utenti"].pop(cid, None)

    (DATA / "telegram_chat.json").write_text(json.dumps(chat_noti, ensure_ascii=False, sort_keys=True, indent=0),
                                            encoding="utf-8")
    if aggiornamenti:
        isc.salva(DATA, TOKEN, arch)
        # conferma a Telegram gli aggiornamenti letti
        requests.get(API + "getUpdates", params={"offset": arch["offset"] + 1, "timeout": 0}, timeout=30)
    elif not (DATA / isc.FILE).exists():
        isc.salva(DATA, TOKEN, arch)
    print(f"Bot @{me.get('username')}: {len(aggiornamenti)} aggiornamenti, {n_cmd} messaggi, "
          f"{len(arch['utenti'])} iscritti, {sum(len(u.get('filtri', [])) for u in arch['utenti'].values())} avvisi")


if __name__ == "__main__":
    main()
