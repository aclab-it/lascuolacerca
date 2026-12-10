"""
Scuole prese dall'Indice delle Pubbliche Amministrazioni (IPA, open data):
- le scuole di Trentino, Alto Adige e Valle d'Aosta, che non sono nell'anagrafe del Ministero;
- le scuole statali che nell'anagrafe non hanno il sito, ma lo hanno in IPA.
Comune, provincia e regione vengono dall'elenco ISTAT dei comuni (codice ISTAT del comune).
"""
import csv
import io
import re

URL_IPA = "https://indicepa.gov.it/ipa-dati/datastore/dump/d09adf99-dc10-4349-8c53-27b1e5aa97b6?bom=True"
URL_ISTAT = "https://www.istat.it/storage/codici-unita-amministrative/Elenco-comuni-italiani.csv"
# codici ISTAT di provincia (prime 3 cifre del codice comune): Aosta, Bolzano, Trento
AUTONOME = {"007": "Valle d'Aosta", "021": "Trentino-Alto Adige", "022": "Trentino-Alto Adige"}


def _comuni(sessione):
    r = sessione.get(URL_ISTAT, timeout=60)
    r.raise_for_status()
    testo = r.content.decode("latin-1")
    out = {}
    rd = csv.reader(io.StringIO(testo), delimiter=";")
    intest = next(rd)
    i_cod = next(i for i, h in enumerate(intest) if "alfanumerico" in h.lower())
    i_nome = next(i for i, h in enumerate(intest) if h.lower().startswith("denominazione in italiano"))
    i_reg = next(i for i, h in enumerate(intest) if h.lower().startswith("denominazione regione"))
    i_prov = next(i for i, h in enumerate(intest) if "unit" in h.lower() and "sovracomunale" in h.lower() and "denominazione" in h.lower())
    for row in rd:
        if len(row) > max(i_cod, i_nome, i_reg, i_prov):
            out[row[i_cod].strip()] = (row[i_nome].strip(), row[i_prov].strip(), row[i_reg].strip())
    return out


_cache = {}


def istituti(sessione, codici_noti, siti_noti, normalizza_url, titolo, esistenti=None):
    """Nuove scuole da aggiungere al giro (lista di dict come quelli di carica_istituti).
    Scarica i dati una volta sola per esecuzione."""
    if "lista" in _cache:
        return [dict(x) for x in _cache["lista"]]
    comuni = _comuni(sessione)
    r = sessione.get(URL_IPA, timeout=120)
    r.raise_for_status()
    testo = r.content.decode("utf-8-sig", errors="replace")
    nuove = []
    _cache["siti"] = {}
    for row in csv.DictReader(io.StringIO(testo)):
        if row.get("Codice_Categoria") != "L33":   # istituti di istruzione statale di ogni ordine e grado
            continue
        sito = normalizza_url(row.get("Sito_istituzionale") or "")
        if not sito:
            continue
        if (row.get("Codice_MIUR") or "").strip():
            _cache["siti"][row["Codice_MIUR"].strip().upper()] = sito
        dominio = re.sub(r"^www\.", "", re.sub(r"^https?://", "", sito).split("/")[0].lower())
        if dominio in siti_noti:
            continue
        cod_comune = (row.get("Codice_comune_ISTAT") or "").strip().zfill(6)
        miur = (row.get("Codice_MIUR") or "").strip().upper()
        autonoma = cod_comune[:3] in AUTONOME
        if not autonoma and (not miur or miur in codici_noti):
            continue
        # l'Indice PA tiene anche le scuole soppresse o accorpate: fuori da Trentino-Alto Adige e Valle d'Aosta
        # si aggiungono solo quelle che l'anagrafe del Ministero elenca ancora (senza sito)
        if not autonoma and esistenti is not None and miur not in esistenti:
            continue
        comune, provincia, regione = comuni.get(cod_comune, ("", "", AUTONOME.get(cod_comune[:3], "")))
        provincia = "Aosta" if cod_comune[:3] == "007" else provincia.split("/")[0].strip()
        regione = regione.split("/")[0].strip()
        nuove.append({
            "codice": miur or ("IPA-" + row.get("Codice_IPA", "")),
            "nome": titolo(row.get("Denominazione_ente", "")),
            "comune": comune, "provincia": provincia, "regione": regione, "sito": sito,
        })
        siti_noti.add(dominio)
    _cache["lista"] = [dict(x) for x in nuove]
    return nuove


def siti_per_codice():
    """codice meccanografico -> sito secondo l'Indice PA (dopo una chiamata a istituti())."""
    return dict(_cache.get("siti", {}))
