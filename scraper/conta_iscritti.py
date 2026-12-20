"""
Una volta al giorno salva quanti iscritti ha ogni canale Telegram (esperti e interpelli regionali)
in data/telegram_iscritti.json: {"2026-12-20": {"interpelli/Lazio": 12, ...}, ...}.
Lanciato dal workflow "Comandi bot": se il conteggio di oggi c'e' gia' non fa niente (nessuna chiamata).
Non usa getUpdates (lo usa comandi.py): gli id dei canali privati vengono da data/telegram_chat.json.
"""
import datetime as dt
import json
import os
import sys
from pathlib import Path

import requests

import telegram as tg

DATA = Path(__file__).resolve().parent.parent / "data"
FILE = DATA / "telegram_iscritti.json"


def main():
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    if not token:
        return
    oggi = dt.date.today().isoformat()
    try:
        storico = json.loads(FILE.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        storico = {}
    if oggi in storico:
        return
    try:
        noti = json.loads((DATA / "telegram_chat.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        noti = {}
    conteggi = {}
    for (sezione, regione), canale in sorted(tg.carica_canali(DATA).items()):
        if "t.me/+" in canale or "joinchat" in canale:  # privato: id dal titolo del canale
            parola = "esperti" if sezione == "esperti" else tg._parola_regione(regione)
            ids = [cid for titolo, cid in noti.items() if parola and parola in tg._norm(titolo)
                   and (sezione != "interpelli" or "interpell" in tg._norm(titolo))]
            if not ids:
                continue
            canale = ids[0]
        nome = "esperti" if sezione == "esperti" else f"{sezione}/{regione.title()}"
        try:
            r = requests.get(f"https://api.telegram.org/bot{token}/getChatMemberCount",
                             params={"chat_id": canale}, timeout=20).json()
        except (requests.RequestException, ValueError):
            continue
        if r.get("ok"):
            conteggi[nome] = r["result"]
        else:
            print(f"  [iscritti] {nome}: {r.get('description')}")
    if conteggi:
        storico[oggi] = conteggi
        FILE.write_text(json.dumps(storico, ensure_ascii=False, sort_keys=True, indent=1), encoding="utf-8")
        print(f"  [iscritti] {oggi}: {sum(conteggi.values())} iscritti in {len(conteggi)} canali")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # il conteggio non deve mai bloccare il bot
        print(f"  [iscritti] non riuscito: {type(e).__name__}: {e}", file=sys.stderr)
