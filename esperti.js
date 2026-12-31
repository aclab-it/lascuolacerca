/* ====== CONFIGURAZIONE ====== */
const AD_OGNI = 0;              // es. 8 = uno spazio pubblicitario ogni 8 avvisi (0 = nessuno)
/* ============================ */

const PAGINA = 30;
const CAT = {
  psicologo:"Psicologo", formatore:"Formatore / esperto", tutor:"Tutor", madrelingua:"Madrelingua",
  rspp:"RSPP / sicurezza", dpo:"DPO / privacy", collaudo:"Progettista / collaudatore",
  asacom:"Assistente / educatore", mediatore:"Mediatore", orientatore:"Orientatore / coach"
};
const DEMO = [
  {id:"d1",titolo:"Avviso pubblico di selezione per il reclutamento di uno psicologo per lo sportello d'ascolto a.s. 2026/27",categoria:"psicologo",categoria_label:"Psicologo / sportello d'ascolto",link:"#",pagina_albo:"#",scuola:"Istituto Comprensivo Esempio",comune:"Roma",provincia:"Roma",regione:"Lazio",trovato_il:new Date().toISOString().slice(0,10)},
  {id:"d2",titolo:"Avviso selezione esperti esterni formatori PNRR DM 219/2025 – percorsi di formazione sull'intelligenza artificiale",categoria:"formatore",categoria_label:"Formatore / esperto",link:"#",pagina_albo:"#",scuola:"Liceo Scientifico Esempio",comune:"Milano",provincia:"Milano",regione:"Lombardia",trovato_il:"2026-11-20"},
  {id:"d3",titolo:"Manifestazione di interesse per esperto madrelingua inglese – certificazioni Cambridge",categoria:"madrelingua",categoria_label:"Esperto madrelingua",link:"#",pagina_albo:"#",scuola:"IIS Esempio",comune:"Napoli",provincia:"Napoli",regione:"Campania",trovato_il:"2026-11-18"}
];

let tutti = [], filtrati = [], mostrati = 0, cat = "", canaleEsperti = "";
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const oggi = new Date().toISOString().slice(0,10);
const domani = new Date(Date.now() + 864e5).toISOString().slice(0,10);
function scadTesto(a){ return !a.scadenza ? "" : a.scadenza === oggi ? "scade oggi" : a.scadenza === domani ? "scade domani" : "scade " + fmt(a.scadenza); }
function scadClasse(a){ return a.scadenza === oggi ? " oggi" : a.scadenza === domani ? " dom" : ""; }
const fmt = d => { try { return new Date(d+"T12:00").toLocaleDateString("it-IT",{day:"numeric",month:"short"}); } catch(e){ return d; } };

let aggiornaFiltri = () => {};
async function carica(){
  let stato = {};
  try {
    const [a, s] = await Promise.all([fetch("data/avvisi.json",{cache:"no-store"}), fetch("data/stato.json",{cache:"no-store"})]);
    tutti = await a.json(); stato = await s.json().catch(()=>({}));
  } catch(e) { tutti = DEMO; stato = {demo:true}; }
  if (!tutti.length && !stato.aggiornato) { tutti = DEMO; stato = {demo:true}; }
  tutti = tutti.filter(x => !x.scadenza || x.scadenza >= oggi);   // nascondi quelli scaduti dopo l'ultimo controllo

  $("stats").textContent = stato.demo
    ? "Anteprima con dati di esempio"
    : `${tutti.length} avvisi da ${stato.istituti_scansionati ?? "?"} ${stato.istituti_scansionati===1?"scuola":"scuole"} · aggiornato il ${new Date(stato.aggiornato).toLocaleString("it-IT",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"})}`;

  const regioni = [...new Set(tutti.map(a=>a.regione).filter(Boolean))].sort();
  regioni.forEach(r => $("regione").add(new Option(r, r)));
  const presenti = new Set(tutti.map(a=>a.categoria));
  const chips = [["", "Tutti"], ...Object.entries(CAT).filter(([k])=>presenti.has(k))];
  $("chips").innerHTML = chips.map(([k,l]) => `<button class="chip${k===cat?" on":""}" data-k="${k}">${l}</button>`).join("");
  fetch("data/telegram_canali.csv", {cache:"no-store"}).then(r => r.text()).then(x => {
    const riga = x.split(/\r?\n/).map(l => l.split(";")).find(c => c[0] === "esperti" && (c[2] || "").trim());
    if (!riga) return; const c = riga[2].trim();
    canaleEsperti = urlCanale(c); aggiornaPersonale();
  }).catch(() => {});

  const p = parametriPagina();
  scegliValore($("regione"), p.get("regione"));
  aggiornaProvince();
  scegliValore($("provincia"), p.get("provincia"));
  if (p.get("cat")) { cat = p.get("cat"); segnaChip(); }
  if (p.get("q")) $("q").value = p.get("q");
  aggiornaFiltri = initFiltriMobile(() => {
    const luogo = VICINO.pos ? `${VICINO.nome} ${VICINO.km} km` : $("provincia").value || $("regione").value;
    const testo = [luogo, cat && (CAT[cat] || cat), $("q").value.trim() && `"${$("q").value.trim()}"`].filter(Boolean).join(" · ");
    return { testo, n: filtrati.length };
  });
  await initVicino(cambioVicino);
  filtra();
}
function cambioVicino(nuovo){
  if (nuovo) { $("regione").value = ""; aggiornaProvince(); $("provincia").value = ""; }  // la distanza sostituisce regione/provincia
  filtra();
}
const kmTxt = a => { const d = distanzaKm(a); return d == null ? "" : ` · ${d < 1 ? "<1" : Math.round(d)} km`; };

function aggiornaProvince(){
  const r = $("regione").value, sel = $("provincia");
  sel.length = 1;
  [...new Set(tutti.filter(a=>!r||a.regione===r).map(a=>a.provincia).filter(Boolean))].sort()
    .forEach(p => sel.add(new Option(p, p)));
}
function segnaChip(){ document.querySelectorAll(".chip").forEach(c=>c.classList.toggle("on", c.dataset.k===cat)); }


// avvisi personali: link al bot con i filtri scelti (provincia/regione + classe o categoria)
let BOT = "";
const slugJs = t => (t || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
fetch("data/telegram_bot.json", {cache: "no-store"}).then(r => r.json()).then(j => { BOT = j.username || ""; aggiornaPersonale(); }).catch(() => {});
function aggiornaPersonale(){
  const r = $("regione").value, p = $("provincia").value;
  mostraAvvisi(BOT, {
    cosa: "un avviso", scegli: "la provincia e la figura che ti interessa",
    voci: cat ? (CAT[cat] || cat) : "",
    luogo: luogoFrase(r, p), attivo: !!(VICINO.pos || r || p || cat),
    payload: ("e_" + (luogoVicino() || (p ? "p-" + slugJs(p) : r ? "r-" + slugJs(r) : "it")) + "_" + (cat || "")).slice(0, 64),
    canale: canaleEsperti ? {url: canaleEsperti, testo: "Canale Telegram degli esperti, tutta Italia"} : null
  }, filtrati.length);
}
function filtra(){
  const q = $("q").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const r = $("regione").value, p = $("provincia").value;
  filtrati = tutti.filter(a =>
    (!cat || a.categoria===cat) && (!r || a.regione===r) && (!p || a.provincia===p) && entroRaggio(a) &&
    q.every(w => (a.titolo+" "+a.scuola+" "+a.comune+" "+a.provincia).toLowerCase().includes(w)));
  const u = new URLSearchParams();
  if (r) u.set("regione", r); if (p) u.set("provincia", p); if (cat) u.set("cat", cat); if ($("q").value.trim()) u.set("q", $("q").value.trim());
  if (VICINO.pos) { u.set("vicino", $("vicino").value); u.set("km", VICINO.km); filtrati.sort((x, y) => (distanzaKm(x) ?? 1e9) - (distanzaKm(y) ?? 1e9)); }
  scriviIndirizzo(u);
  $("list").innerHTML = ""; mostrati = 0; altri(); aggiornaPersonale();
  $("count").textContent = filtrati.length === 1 ? "1 avviso" : `${filtrati.length} avvisi`;
  aggiornaFiltri();
}

function altri(){
  const html = [];
  filtrati.slice(mostrati, mostrati+PAGINA).forEach((a, i) => {
    const n = mostrati + i + 1;
    const nuovo = a.trovato_il === oggi;
    html.push(`<article class="card">
      <div class="riga">${a.scadenza ? `<span class="rs${scadClasse(a)}">${scadTesto(a)}</span>` : (nuovo ? '<span class="rs dom">nuovo</span>' : "")}<span class="r1">${esc(CAT[a.categoria] || a.categoria_label)}</span><span class="r2">${esc(a.comune)}${a.provincia && a.provincia !== a.comune ? " (" + esc(a.provincia) + ")" : ""}${kmTxt(a)} · ${esc(a.titolo)}</span><span class="fr">›</span></div>
      <div class="det">
      <span class="tag">${esc(CAT[a.categoria] || a.categoria_label)}</span>${nuovo?'<span class="tag new">Nuovo</span>':""}${a.scadenza ? `<span class="tag scad${scadClasse(a)}">${scadTesto(a).replace(/^s/, "S")}</span>` : ""}
      <h2>${esc(a.titolo)}</h2>
      <div class="meta">🏫 ${esc(a.scuola)}<br>📍 ${esc(a.comune)}${a.provincia?" ("+esc(a.provincia)+")":""}${kmTxt(a)} · trovato il ${fmt(a.trovato_il)}</div>
      <div class="links"><a href="${esc(a.link)}" target="_blank" rel="noopener nofollow">Apri l'avviso →</a><a href="${esc(a.pagina_albo)}" target="_blank" rel="noopener nofollow">Albo della scuola</a></div>
      </div>
    </article>`);
    if (AD_OGNI && n % AD_OGNI === 0) html.push(`<div class="ad"><!-- spazio pubblicitario -->Spazio pubblicitario</div>`);
  });
  $("list").insertAdjacentHTML("beforeend", html.join(""));
  if (!mostrati && filtrati.length > AVVISO_DOPO)   // richiamo dopo i primi annunci
    $("list").querySelectorAll(".card")[AVVISO_DOPO - 1].insertAdjacentHTML("afterend", '<div class="avviso" hidden></div>');
  mostrati += PAGINA;
  $("more").hidden = mostrati >= filtrati.length;
  if (!filtrati.length) $("list").innerHTML = `<div class="empty">Nessun avviso con questi filtri.<br>Prova ad allargare la ricerca.</div><div class="avviso vuoto" hidden></div>`;
}

let t;
$("q").addEventListener("input", () => { clearTimeout(t); t = setTimeout(filtra, 200); });
$("regione").addEventListener("change", () => { aggiornaProvince(); filtra(); });
$("provincia").addEventListener("change", filtra);
$("chips").addEventListener("click", e => { const b = e.target.closest(".chip"); if (!b) return; cat = b.dataset.k; segnaChip(); filtra(); });
$("more").addEventListener("click", altri);
// vista estesa / compatta (ricordata sul dispositivo)
(function(){
  let v = "estesa"; try { v = localStorage.getItem("lsc-vista") || "estesa"; } catch (e) {}
  const lista = $("list");
  function applica(){ lista.classList.toggle("compatta", v === "compatta");
    document.querySelectorAll(".vista button").forEach(b => b.classList.toggle("on", b.dataset.v === v)); }
  document.querySelector(".vista").addEventListener("click", e => { const b = e.target.closest("button"); if (!b) return;
    v = b.dataset.v; try { localStorage.setItem("lsc-vista", v); } catch (e) {} applica(); });
  lista.addEventListener("click", e => { if (!lista.classList.contains("compatta") || e.target.closest("a")) return;
    const c = e.target.closest(".card"); if (c) c.classList.toggle("aperta"); });
  applica();
})();

carica();
