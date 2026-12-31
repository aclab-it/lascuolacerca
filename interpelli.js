const PAGINA = 30;
let tutti = [], filtrati = [], mostrati = 0, tipi = [], scelte = [], canali = {};
fetch("data/telegram_canali.csv", {cache:"no-store"}).then(r => r.text()).then(t => {
  t.split(/\r?\n/).slice(1).forEach(riga => { const [sez, reg, can] = riga.split(";");
    if (sez === "interpelli" && reg && can && can.trim()) canali[reg.trim()] = can.trim(); });
  elencoCanali(); aggiornaPersonale();
}).catch(() => {});
function elencoCanali(){
  const nomi = Object.keys(canali).sort(); if (!nomi.length) return;
  $("canali").innerHTML = "Tutti gli interpelli di una regione, sui canali Telegram: " + nomi.map(n => `<a href="${esc(urlCanale(canali[n]))}" target="_blank" rel="noopener">${esc(n)}</a>`).join(" · ");
}

// avvisi personali: link al bot con i filtri scelti (provincia/regione + classe o categoria)
let BOT = "";
const slugJs = t => (t || "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
fetch("data/telegram_bot.json", {cache: "no-store"}).then(r => r.json()).then(j => { BOT = j.username || ""; aggiornaPersonale(); }).catch(() => {});
function aggiornaPersonale(){
  const r = $("regione").value, p = $("provincia").value;
  const TIPO = {"secondaria I grado": "media", "secondaria II grado": "superiori"};
  const voci = [...scelte, ...tipi.map(t => TIPO[t] || t)];
  mostraAvvisi(BOT, {
    cosa: "un interpello", scegli: "provincia e classe di concorso",
    voci: [...scelte, ...tipi.map(t => t === "ata" ? "personale ATA" : t)].join(", "),
    luogo: luogoFrase(r, p), attivo: !!(VICINO.pos || r || p || voci.length),
    payload: "i_" + (luogoVicino() || (p ? "p-" + slugJs(p) : r ? "r-" + slugJs(r) : "it")) + "_" + voci.join("-"),
    canale: r && canali[r] ? {url: urlCanale(canali[r]), testo: "Canale Telegram: " + r} : null
  }, filtrati.length);
}
const $ = id => document.getElementById(id);
const esc = s => String(s ?? "").replace(/[&<>"]/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;"}[c]));
const oggiD = new Date(); const iso = d => d.toISOString().slice(0,10);
const oggi = iso(oggiD), domani = iso(new Date(oggiD.getTime() + 864e5));
const fmt = d => new Date(d + "T12:00").toLocaleDateString("it-IT", {day:"numeric", month:"short"});

let CDC = {};
const LINGUE = {A:"francese", B:"inglese", C:"spagnolo", D:"tedesco"};
const STRUMENTI = {AA:"arpa", AB:"chitarra", AC:"clarinetto", AG:"flauto", AI:"percussioni", AJ:"pianoforte", AN:"violino", AR:"trombone"};
// cosa vuol dire un codice: tabella ufficiale, piu' le varianti con le lettere (AB24 = inglese, AJ56 = pianoforte...)
function nomeCdc(c){
  if (CDC[c]) return CDC[c];
  let m = c.match(/^A([A-D])(24|25)$/);
  if (m) return `${m[2] === "24" ? "Lingua e cultura" : "Lingua"} ${LINGUE[m[1]]} (${m[2] === "24" ? "II" : "I"} grado)`;
  m = c.match(/^B([A-D])02$/);
  if (m) return `Conversazione in lingua ${LINGUE[m[1]]}`;
  if (/^B[A-Z]02$/.test(c)) return "Conversazione in lingua straniera";
  m = c.match(/^(A[A-Z])(55|56)$/);
  if (m) return `Strumento musicale${STRUMENTI[m[1]] ? " – " + STRUMENTI[m[1]] : ""} (${m[2] === "55" ? "II" : "I"} grado)`;
  m = c.match(/^A[A-Z](\d\d)$/);
  if (m && CDC["A0" + m[1]]) return CDC["A0" + m[1]];
  return "";
}

let aggiornaFiltri = () => {};
async function carica(){
  let stato = {};
  CDC = await fetch("data/classi_concorso.json").then(r => r.json()).catch(() => ({}));
  try {
    const [a, s] = await Promise.all([fetch("data/interpelli.json",{cache:"no-store"}), fetch("data/interpelli_stato.json",{cache:"no-store"})]);
    tutti = await a.json(); stato = await s.json().catch(() => ({}));
    tutti = tutti.filter(x => !x.scadenza || x.scadenza >= oggi);   // nascondi quelli scaduti dopo l'ultimo controllo
  } catch(e) { tutti = []; }
  $("stats").textContent = stato.aggiornato
    ? `${tutti.length} interpelli aperti · ultimo controllo ${new Date(stato.aggiornato).toLocaleString("it-IT",{day:"numeric",month:"short",hour:"2-digit",minute:"2-digit"})}`
    : "Il primo controllo degli interpelli è in arrivo.";
  [...new Set(tutti.map(a => a.regione).filter(Boolean))].sort().forEach(r => $("regione").add(new Option(r, r)));
  const POSTI = {AAAA:"Infanzia – posto comune", EEEE:"Primaria – posto comune", ADAA:"Sostegno infanzia",
                 ADEE:"Sostegno primaria", ADMM:"Sostegno secondaria I grado", ADSS:"Sostegno secondaria II grado"};
  // tutte le classi della tabella ufficiale, anche quelle senza interpelli aperti in questo momento
  const conteggio = {}; tutti.forEach(a => (a.classi || []).forEach(c => conteggio[c] = (conteggio[c] || 0) + 1));
  const cdcTutte = [...new Set([...Object.keys(conteggio), ...Object.keys(CDC)])];
  const ePosto = c => /^[A-Z]{4}$/.test(c);
  // prima i posti di infanzia/primaria/sostegno, poi le classi di concorso
  cdcTutte.filter(ePosto).sort((a, b) => (POSTI[a] ? 0 : 1) - (POSTI[b] ? 0 : 1) || a.localeCompare(b))
    .concat(cdcTutte.filter(c => !ePosto(c)).sort())
    .forEach(c => $("cdc").add(new Option((nomeCdc(c) ? `${c} – ${nomeCdc(c)}` : c) + ` (${conteggio[c] || 0})`, c)));
  const p = parametriPagina();
  scegliValore($("regione"), p.get("regione"));
  aggiornaProvince();
  scegliValore($("provincia"), p.get("provincia"));
  if (p.get("cdc")) scelte = p.get("cdc").split(",").filter(Boolean);
  if (p.get("q")) $("q").value = p.get("q");
  if (p.get("tipo")) tipi = p.get("tipo").split(",").filter(Boolean);
  segna(); mostraScelte();
  aggiornaFiltri = initFiltriMobile(() => {
    const luogo = VICINO.pos ? `${VICINO.nome} ${VICINO.km} km` : $("provincia").value || $("regione").value;
    const cosa = [...scelte, ...tipi.map(t => t === "ata" ? "ATA" : t)];
    const testo = [luogo, cosa.length > 4 ? cosa.slice(0, 4).join(", ") + ` +${cosa.length - 4}` : cosa.join(", "), $("q").value.trim() && `"${$("q").value.trim()}"`].filter(Boolean).join(" · ");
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
  const r = $("regione").value, sel = $("provincia"); sel.length = 1;
  [...new Set(tutti.filter(a => !r || a.regione === r).map(a => a.provincia).filter(Boolean))].sort().forEach(p => sel.add(new Option(p, p)));
}
function segna(){ document.querySelectorAll(".chip").forEach(c => c.classList.toggle("on", c.dataset.k ? tipi.includes(c.dataset.k) : !tipi.length)); }
// classi di concorso scelte (piu' di una): pastiglie rimovibili, il menu serve ad aggiungerne
function mostraScelte(){
  const box = $("scelte");
  box.innerHTML = scelte.map(c => `<button class="scelta" data-c="${esc(c)}" title="Togli"><b>${esc(c)}</b>${nomeCdc(c) ? `<span>${esc(nomeCdc(c))}</span>` : ""}<i>✕</i></button>`).join("");
  box.hidden = !scelte.length;
  $("cdc").options[0].text = scelte.length ? "+ Aggiungi un'altra classe di concorso" : "Tutte le classi di concorso";
  $("cdc").value = "";
}
const vaTipo = (t, a) => t === "sostegno" ? a.sostegno : t === "ata" ? !!a.ata : (a.gradi || []).includes(t);

function filtra(){
  const q = $("q").value.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const r = $("regione").value, p = $("provincia").value;
  // classi e tipi scelti: basta che l'interpello corrisponda a uno di essi
  const nessuna = !scelte.length && !tipi.length;
  filtrati = tutti.filter(a =>
    (!r || a.regione === r) && (!p || a.provincia === p) && entroRaggio(a) &&
    (nessuna || scelte.some(c => (a.classi || []).includes(c)) || tipi.some(t => vaTipo(t, a))) &&
    q.every(w => (a.titolo + " " + a.scuola + " " + a.comune + " " + a.provincia + " " + (a.classi || []).map(c => c + " " + nomeCdc(c)).join(" ") + " " + (a.ata ? "ata " + a.ata : "")).toLowerCase().includes(w)));
  if ($("ordine").value === "vicini" && VICINO.pos) filtrati.sort((x, y) => (distanzaKm(x) ?? 1e9) - (distanzaKm(y) ?? 1e9));
  else if ($("ordine").value === "nuovi") filtrati.sort((x, y) => (y.trovato_il || "").localeCompare(x.trovato_il || ""));
  else filtrati.sort((x, y) => (x.scadenza || "9999").localeCompare(y.scadenza || "9999"));
  const u = new URLSearchParams();
  if (r) u.set("regione", r); if (p) u.set("provincia", p); if (scelte.length) u.set("cdc", scelte.join(",")); if (tipi.length) u.set("tipo", tipi.join(","));
  if ($("q").value.trim()) u.set("q", $("q").value.trim());
  if (VICINO.pos) { u.set("vicino", $("vicino").value); u.set("km", VICINO.km); }
  scriviIndirizzo(u);
  $("list").innerHTML = ""; mostrati = 0; altri(); aggiornaPersonale();
  $("count").textContent = filtrati.length === 1 ? "1 interpello" : `${filtrati.length} interpelli`;
  aggiornaFiltri();
}

function badgeScadenza(a){
  if (!a.scadenza) return `<span class="scad">Scadenza nel documento</span>`;
  if (a.scadenza === oggi) return `<span class="scad oggi">Scade oggi</span>`;
  if (a.scadenza === domani) return `<span class="scad dom">Scade domani</span>`;
  return `<span class="scad">Scade il ${fmt(a.scadenza)}</span>`;
}

function rigaScad(a){
  if (!a.scadenza) return "";
  if (a.scadenza === oggi) return `<span class="rs oggi">scade oggi</span>`;
  if (a.scadenza === domani) return `<span class="rs dom">scade domani</span>`;
  return `<span class="rs">scade ${fmt(a.scadenza).replace(/ \d{4}$/, "")}</span>`;
}

function altri(){
  $("list").insertAdjacentHTML("beforeend", filtrati.slice(mostrati, mostrati + PAGINA).map(a => `
    <article class="card">
      <div class="riga">${rigaScad(a)}<span class="r1">${esc(a.ata ? "ATA" : ((a.classi || []).join(", ") || (a.sostegno ? "Sostegno" : "Interpello")))}</span><span class="r2">${esc(a.comune || a.provincia || "")}${a.comune && a.provincia && a.provincia !== a.comune ? " (" + esc(a.provincia) + ")" : ""}${kmTxt(a)} · ${esc(a.ata || (a.classi || []).map(nomeCdc).filter(Boolean)[0] || a.scuola)}</span><span class="fr">›</span></div>
      <div class="det">
      <div class="tags">${a.ata ? `<span class="tag ata">ATA · ${esc(a.ata)}</span>` : ""}${(a.classi || []).map(c => `<span class="tag" title="${esc(nomeCdc(c))}">${esc(c)}${nomeCdc(c) ? `<span class="tagn"> · ${esc(nomeCdc(c))}</span>` : ""}</span>`).join("")}
        ${a.sostegno ? '<span class="tag sost">Sostegno</span>' : ""}
        ${(a.gradi || []).map(g => `<span class="tag gr">${esc(g)}</span>`).join("")}
        ${badgeScadenza(a)}</div>
      <h2>${esc(a.titolo)}</h2>
      <div class="meta">🏫 ${esc(a.scuola)}<br>📍 ${a.comune ? esc(a.comune) + (a.provincia ? " (" + esc(a.provincia) + ")" : "") : "Provincia di " + esc(a.provincia)}${kmTxt(a)} · trovato il ${fmt(a.trovato_il)}${a.fonte === "USP" ? "<br>Segnalato dall'Ufficio scolastico provinciale" : ""}</div>
      <div class="links"><a href="${esc(a.link)}" target="_blank" rel="noopener nofollow">Apri l'interpello →</a><a href="${esc(a.pagina_albo)}" target="_blank" rel="noopener nofollow">${a.fonte === "USP" ? "Pagina dell'Ufficio scolastico" : "Albo della scuola"}</a></div>
      </div>
    </article>`).join(""));
  if (!mostrati && filtrati.length > AVVISO_DOPO)   // richiamo dopo i primi annunci
    $("list").querySelectorAll(".card")[AVVISO_DOPO - 1].insertAdjacentHTML("afterend", '<div class="avviso" hidden></div>');
  mostrati += PAGINA;
  $("more").hidden = mostrati >= filtrati.length;
  if (!filtrati.length) $("list").innerHTML = `<div class="empty">Nessun interpello aperto con questi filtri.<br>Prova ad allargare la ricerca.</div><div class="avviso vuoto" hidden></div>`;
}

let t;
$("q").addEventListener("input", () => { clearTimeout(t); t = setTimeout(filtra, 200); });
$("regione").addEventListener("change", () => { aggiornaProvince(); filtra(); });
["provincia", "ordine"].forEach(id => $(id).addEventListener("change", filtra));
$("cdc").addEventListener("change", () => { const c = $("cdc").value; if (c && !scelte.includes(c)) scelte.push(c); mostraScelte(); filtra(); });
$("scelte").addEventListener("click", e => { const b = e.target.closest(".scelta"); if (!b) return; scelte = scelte.filter(c => c !== b.dataset.c); mostraScelte(); filtra(); });
$("chips").addEventListener("click", e => { const b = e.target.closest(".chip"); if (!b) return;
  const k = b.dataset.k; tipi = !k ? [] : tipi.includes(k) ? tipi.filter(x => x !== k) : [...tipi, k]; segna(); filtra(); });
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
