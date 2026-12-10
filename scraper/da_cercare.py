"""
Elenco delle prossime scuole di cui cercare a mano il sito vero
(il sito dell'anagrafe non esiste piu' e non c'e' una correzione utilizzabile).

Uso:  python scraper/da_cercare.py 40        -> stampa codice;nome;comune;provincia;regione;sito_vecchio;email
Le correzioni si aggiungono in data/siti_corretti.csv:
      CODICE;https://sito-trovato/;ricerca      (sito verificato: nome e comune corrispondono)
      CODICE;;ricerca-no                        (cercato, nessun sito ufficiale trovato: non ricercare)
"""
import csv
import json
import re
import sys
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"


def main(n=40):
    corr = {}
    f = DATA / "siti_corretti.csv"
    if f.exists():
        for riga in f.read_text(encoding="utf-8").splitlines()[1:]:
            p = (riga.split(";") + ["", "", ""])[:3]
            corr[p[0].strip().upper()] = (p[1].strip(), p[2].strip())
    info = {}  # codice -> (comune, provincia, regione, email)
    for nome in ("scuole.csv", "scuole_paritarie.csv"):
        try:
            with open(DATA / nome, encoding="utf-8-sig") as fh:
                for r in csv.DictReader(fh):
                    v = (r.get("DESCRIZIONECOMUNE", "").title(), r.get("PROVINCIA", "").title(),
                         r.get("REGIONE", "").title(), r.get("INDIRIZZOEMAILSCUOLA", ""))
                    for k in (r.get("CODICEISTITUTORIFERIMENTO", ""), r.get("CODICESCUOLA", "")):
                        if k:
                            info.setdefault(k.upper(), v)
        except FileNotFoundError:
            pass
    cop = json.loads((DATA / "copertura.json").read_text(encoding="utf-8"))["scuole"]
    out = []
    for x in cop:
        if x.get("c", "").upper() not in info and x.get("r") not in ("Trentino-Alto Adige", "Valle d'Aosta"):
            continue  # non piu' nell'anagrafe: scuola soppressa o accorpata, non va cercata
        if x.get("e") != "err" or not re.search(r"inesistente|404|410", x.get("x", "")) or not x.get("c"):
            continue
        c = corr.get(x["c"].upper())
        if c and (c[1].startswith("ricerca") or (c[0] and c[1] == "IPA")):
            continue  # gia' cercata, oppure c'e' una correzione dell'Indice PA ancora da provare
        out.append(x)
    out.sort(key=lambda x: (x.get("r", ""), x.get("p", ""), x.get("c", "")))
    print(f"# da cercare: {len(out)} scuole; prime {min(n, len(out))}:")
    print("codice;nome;comune;provincia;regione;sito_vecchio;email")
    for x in out[:n]:
        m, pr, rg, em = info.get(x["c"].upper(), ("", "", "", ""))
        print(";".join([x["c"], x.get("n", ""), x.get("m") or m, x.get("p") or pr, x.get("r") or rg, x.get("s", ""), em]))


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
