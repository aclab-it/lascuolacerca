/* Pagine dedicate (es. /interpelli-docenti/classe/b012/): sono la pagina della lista con un filtro gia' impostato.
   FILTRO = i parametri della pagina, LISTA = indirizzo della lista completa, TITOLO_LISTA = il suo titolo. */
const FISSO = window.FILTRO ? new URLSearchParams(window.FILTRO).toString() : "";
const QUI = location.pathname;
function parametriPagina() {
  const p = new URLSearchParams(location.search);
  return FISSO && !["regione", "provincia", "cdc", "cat", "tipo", "q", "vicino"].some(k => p.has(k)) ? new URLSearchParams(FISSO) : p;
}
// un luogo senza annunci non e' nel menu: si aggiunge, altrimenti si vedrebbe tutta Italia
function scegliValore(sel, v) {
  if (!v) return;
  if (![...sel.options].some(o => o.value === v)) sel.add(new Option(v, v));
  sel.value = v;
}
// finche' il filtro e' quello della pagina l'indirizzo resta il suo; se cambia si passa alla lista completa
let _titoloMio = null;
function scriviIndirizzo(u) {
  const s = u.toString(), mio = FISSO && s === FISSO;
  history.replaceState(null, "", mio ? QUI : (FISSO ? window.LISTA : QUI) + (s ? "?" + s : ""));
  if (!FISSO) return;
  const h = document.querySelector(".intro h1"), p = document.querySelector(".intro p");
  if (_titoloMio === null) _titoloMio = h.textContent;
  h.textContent = mio ? _titoloMio : window.TITOLO_LISTA;
  p.hidden = !mio;
  const chiusi = document.getElementById("chiusi");
  if (chiusi) chiusi.hidden = !mio;
}

/* Su telefono i filtri occupano tutto lo schermo: si possono chiudere in una barra sottile
   (che resta in alto mentre si scorre) con il riepilogo di cosa e' impostato. */
function initFiltriMobile(riepilogo) {
  const box = document.querySelector(".filters");
  const testa = document.createElement("button");
  testa.type = "button"; testa.className = "ftesta";
  box.prepend(testa);
  const vai = document.createElement("button");
  vai.type = "button"; vai.className = "fvai";
  box.append(vai);
  const mobile = () => window.matchMedia("(max-width:520px)").matches;
  function aggiorna() {
    const r = riepilogo();
    testa.innerHTML = box.classList.contains("chiusi")
      ? `<span>🔍 ${r.testo || "Nessun filtro"}</span><b>Filtri ▾</b>`
      : `<span>Filtri</span><b>Chiudi ▴</b>`;
    vai.textContent = `Vedi ${r.n} risultat${r.n === 1 ? "o" : "i"} ↓`;
  }
  function chiudi(si) {
    box.classList.toggle("chiusi", si);
    aggiorna();
  }
  testa.addEventListener("click", () => {
    const apri = box.classList.contains("chiusi");
    chiudi(!apri);
    if (apri) box.scrollIntoView({ block: "start" });
  });
  vai.addEventListener("click", () => {
    chiudi(true);
    const lista = document.getElementById("list");
    window.scrollTo({ top: lista.getBoundingClientRect().top + scrollY - box.offsetHeight - 16 });
  });
  // chi arriva con filtri gia' impostati (link, avviso Telegram) vede subito i risultati
  if (mobile() && (location.search || FISSO)) box.classList.add("chiusi");
  aggiorna();
  return aggiorna;
}
