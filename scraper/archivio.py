"""
Ultimi interpelli chiusi per classe di concorso e provincia (data/interpelli_chiusi.json).
Servono alle pagine dedicate: quando non c'e' niente di aperto si vede dove e quando ne sono usciti.
"""
import datetime as dt
import json
from collections import Counter
from pathlib import Path

PER_VOCE = 12       # quanti tenerne per ogni classe e per ogni provincia
GIORNI = 365


def _chiave(x):
    return (x["scuola"], ",".join(x["classi"]), x["ata"], x["s"] or x["t"])


def _quando(x):
    return x["s"] or x["t"]


def leggi(data: Path):
    try:
        return json.loads((data / "interpelli_chiusi.json").read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError):
        return []


def aggiorna(data: Path, candidati, aperti, oggi: str):
    """candidati = interpelli visti (in questo giro o nel precedente); chi non e' tra gli aperti va in archivio."""
    vivi = {a["id"] for a in aperti}
    # un doppione tolto dalla lista non e' chiuso se la stessa scuola ha ancora aperta la stessa classe
    uguali = {(a.get("scuola"), ",".join(sorted({c.upper() for c in a.get("classi") or []}))) for a in aperti}
    arch = {_chiave(x): x for x in leggi(data) if x["id"] not in vivi}
    for a in candidati:
        classi = sorted({c.upper() for c in a.get("classi") or []})
        if a["id"] in vivi or not (classi or a.get("ata")) or (a.get("scadenza") or "") >= oggi:
            continue
        if not a.get("scadenza") and (a.get("scuola"), ",".join(classi)) in uguali:
            continue
        x = {"id": a["id"], "scuola": a.get("scuola") or "", "comune": a.get("comune") or "", "provincia": a.get("provincia") or "",
             "classi": classi, "ata": a.get("ata") or "", "s": a.get("scadenza") or "", "t": a.get("trovato_il") or oggi}
        arch.setdefault(_chiave(x), x)
    limite = (dt.date.fromisoformat(oggi) - dt.timedelta(days=GIORNI)).isoformat()
    conta, tenuti = Counter(), []
    for x in sorted(arch.values(), key=lambda x: (_quando(x), x["id"]), reverse=True):
        voci = x["classi"] + (["p:" + x["provincia"]] if x["provincia"] else [])
        if _quando(x) < limite or all(conta[v] >= PER_VOCE for v in voci):
            continue
        conta.update(voci)
        tenuti.append(x)
    (data / "interpelli_chiusi.json").write_text(
        "[\n" + ",\n".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) for x in tenuti) + "\n]\n", encoding="utf-8")
    return tenuti
