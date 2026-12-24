"""
Legge i messaggi scritti al bot (getUpdates) e gestisce le iscrizioni agli avvisi personali.
Lanciato dal workflow "Comandi bot" ogni pochi minuti.
Niente comandi da imparare: ci si iscrive solo dal pulsante "Attiva" del sito (/start <filtro>);
qualsiasi altro messaggio riceve la spiegazione. Per smettere si blocca il bot (o /stop, non pubblicizzato).
"""
import csv
import datetime as dt
import html
import json
import os
import time
from pathlib import Path

import requests

import iscrizioni as isc

DATA = Path(__file__).resolve().parent.parent / "data"
SITO = os.environ.get("SITO_URL", "https://lascuolacerca.it/")
TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
API = f"https://api.telegram.org/bot{TOKEN}/"

AIUTO = (
    "Ti avviso io, in privato e gratis, quando esce un interpello o un avviso per esperti che fa per te.\n\n"
    f"Per scegliere cosa ricevere vai su {SITO}interpelli.html (o sulla pagina Esperti), imposta provincia e "
    "classe di concorso e tocca <i>🔔 Attiva</i>. Puoi attivare più avvisi.\n\n"
    "Per smettere: blocca il bot (menu ⋮ → <i>Interrompi bot</i>) e i tuoi dati vengono cancellati.\n"
    f"Privacy: {SITO}privacy.html")


def chiama(metodo, **parametri):
    """Lettura da Telegram: ogni tanto chiude la connessione, quindi si riprova per circa un minuto e mezzo.
    Se non risponde nemmeno cosi' il giro fallisce (e GitHub avvisa): i messaggi restano in coda da Telegram."""
    for attesa in (3, 8, 20, 45, None):
        try:
            return requests.get(API + metodo, params=parametri, timeout=30).json()
        except (requests.RequestException, ValueError) as e:
            if attesa is None:
                raise SystemExit(f"Telegram non risponde a {metodo}: {type(e).__name__}") from None
            print(f"  {metodo}: {type(e).__name__}, riprovo tra {attesa} s")
            time.sleep(attesa)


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
    me = chiama("getMe").get("result", {})
    if me.get("username"):
        (DATA / "telegram_bot.json").write_text(json.dumps({"username": me.get("username", "")}), encoding="utf-8")

    # allowed_updates va sempre indicato: Telegram ricorda l'ultima scelta, e in passato era limitato ai canali
    tipi = json.dumps(["message", "my_chat_member", "channel_post", "edited_channel_post"])
    r = chiama("getUpdates", offset=arch.get("offset", 0) + 1 if arch.get("offset") else None,
               timeout=0, allowed_updates=tipi)
    if not r.get("ok"):
        print(f"getUpdates non riuscito: {r.get('description')}")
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
        mcm = u.get("my_chat_member") or {}
        if (mcm.get("chat") or {}).get("type") == "private" and (mcm.get("new_chat_member") or {}).get("status") == "kicked":
            cid = str(mcm["chat"]["id"])  # l'utente ha bloccato il bot: si cancella subito
            arch["utenti"].pop(cid, None)
            arch.setdefault("tolti", {})[cid] = adesso
            continue
        msg = u.get("message") or {}
        if (msg.get("chat") or {}).get("type") != "private" or not msg.get("text"):
            continue
        cid, testo = str(msg["chat"]["id"]), msg["text"].strip()
        n_cmd += 1
        utente = arch["utenti"].get(cid) or {"filtri": [], "inviati": {}}
        comando = testo.split()[0].split("@")[0].lower() if testo.startswith("/") else ""
        risposta, nuovo = None, None

        if comando == "/start" and " " in testo:
            nuovo = isc.da_payload(testo.split(maxsplit=1)[1])
            if not nuovo:
                risposta = AIUTO
        elif comando == "/stop":
            arch["utenti"].pop(cid, None)
            arch.setdefault("tolti", {})[cid] = adesso
            risposta = "Fatto: non ti scrivo più e ho cancellato i tuoi dati."
        else:
            risposta = ("👋 Ciao! " if comando == "/start" else "") + AIUTO

        if nuovo:
            nuovo["dal"] = oggi
            chiave = lambda f: (f["s"], f["prov"], f["reg"], tuple(f.get("geo") or ()), tuple(sorted(isc._voci(f))))
            if any(chiave(f) == chiave(nuovo) for f in utente["filtri"]):
                risposta = f"Questo avviso ce l'hai già: {html.escape(isc.descrivi(nuovo, nomi))}"
            else:
                if len(utente["filtri"]) >= isc.MAX_FILTRI:
                    utente["filtri"].pop(0)  # oltre il massimo: il piu' vecchio lascia il posto al nuovo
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
                risposta += ("\n\nPer smettere: blocca il bot (⋮ → <i>Interrompi bot</i>)."
                             f"\nPrivacy: {SITO}privacy.html")
        if risposta:
            if isc._invia(TOKEN, cid, risposta) == "via":
                arch["utenti"].pop(cid, None)

    (DATA / "telegram_chat.json").write_text(json.dumps(chat_noti, ensure_ascii=False, sort_keys=True, indent=0),
                                            encoding="utf-8")
    if aggiornamenti:
        isc.salva(DATA, TOKEN, arch)
        # conferma a Telegram gli aggiornamenti letti
        try:
            requests.get(API + "getUpdates", params={"offset": arch["offset"] + 1, "timeout": 0, "allowed_updates": tipi}, timeout=30)
        except requests.RequestException as e:  # le iscrizioni sono gia' salvate: al prossimo giro si riparte da "offset"
            print(f"  conferma non riuscita: {type(e).__name__}")
    elif not (DATA / isc.FILE).exists():
        isc.salva(DATA, TOKEN, arch)
    print(f"Bot @{me.get('username')}: {len(aggiornamenti)} aggiornamenti, {n_cmd} messaggi, "
          f"{len(arch['utenti'])} iscritti, {sum(len(u.get('filtri', [])) for u in arch['utenti'].values())} avvisi")


if __name__ == "__main__":
    main()
