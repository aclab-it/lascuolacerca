/* Filtro "vicino a un comune": entro N km (in linea d'aria) dal comune scelto.
   L'elenco dei comuni (data/comuni_istat.json) si scarica solo quando si tocca il campo. */
const VICINO = { pos: null, nome: "", km: 30, comuni: null };

function _titolo(s) {
  return s.replace(/(^|[\s'’\-(])(\p{L})/gu, (m, a, b) => a + b.toUpperCase())
          .replace(/\b(Di|Del|Della|Dei|Delle|In|Sul|Sulla|Al|Alla|E|D'|Nell'|Sull')\b(?!$)/g, w => w.toLowerCase());
}

async function _caricaComuni() {
  if (VICINO.comuni) return VICINO.comuni;
  const j = await fetch("data/comuni_istat.json").then(r => r.json());
  const lista = [];
  for (const [nome, posti] of Object.entries(j.comuni || {}))
    for (const [lat, lon, prov] of posti) lista.push({ t: `${_titolo(nome)} (${_titolo(prov)})`, lat, lon });
  lista.sort((a, b) => a.t.localeCompare(b.t, "it"));
  VICINO.comuni = lista;
  const dl = document.getElementById("comuni-lista");
  dl.innerHTML = lista.map(c => `<option value="${c.t.replace(/"/g, "&quot;")}">`).join("");
  return lista;
}

function distanzaKm(a) {
  if (!VICINO.pos || a.lat == null || a.lon == null) return null;
  const R = 6371, rad = x => x * Math.PI / 180;
  const dLat = rad(a.lat - VICINO.pos[0]), dLon = rad(a.lon - VICINO.pos[1]);
  const h = Math.sin(dLat / 2) ** 2 + Math.cos(rad(VICINO.pos[0])) * Math.cos(rad(a.lat)) * Math.sin(dLon / 2) ** 2;
  return 2 * R * Math.asin(Math.sqrt(h));
}
function entroRaggio(a) { if (!VICINO.pos) return true; const d = distanzaKm(a); return d != null && d <= VICINO.km; }

// per il link al bot: g<lat*100>x<lon*100>x<km>, es. g4442x755x30
function luogoVicino() {
  return VICINO.pos ? `g${Math.round(VICINO.pos[0] * 100)}x${Math.round(VICINO.pos[1] * 100)}x${VICINO.km}` : "";
}

function initVicino(quandoCambia) {
  const inp = document.getElementById("vicino"), sel = document.getElementById("raggio");
  inp.addEventListener("focus", () => _caricaComuni().catch(() => {}), { once: true });
  async function scegli() {
    const v = inp.value.trim();
    if (!v) { VICINO.pos = null; VICINO.nome = ""; sel.hidden = true; quandoCambia(); return; }
    const lista = await _caricaComuni();
    const c = lista.find(x => x.t.toLowerCase() === v.toLowerCase())
           || lista.find(x => x.t.toLowerCase().startsWith(v.toLowerCase() + " ("));
    if (!c) return;
    inp.value = c.t; VICINO.pos = [c.lat, c.lon]; VICINO.nome = c.t.replace(/ \(.*\)$/, ""); sel.hidden = false;
    quandoCambia(true);
  }
  inp.addEventListener("change", scegli);
  inp.addEventListener("search", scegli);   // la "x" del campo di ricerca
  sel.addEventListener("change", () => { VICINO.km = +sel.value; quandoCambia(); });
  const p = new URLSearchParams(location.search);
  if (p.get("km")) { VICINO.km = +p.get("km") || 30; sel.value = String(VICINO.km); }
  if (p.get("vicino")) { inp.value = p.get("vicino"); return scegli(); }
}
