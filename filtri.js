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
  if (mobile() && location.search) box.classList.add("chiusi");
  aggiorna();
  return aggiorna;
}
