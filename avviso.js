/* Riquadro "avvisami su Telegram" (bot personale), uguale in Interpelli ed Esperti.
   Compare sotto i filtri, dopo i primi annunci e quando la ricerca non trova niente.
   opz: { cosa: "un interpello"|"un avviso", scegli: cosa scegliere nei filtri, voci: testo filtri, luogo,
          attivo: ci sono filtri?, payload, canale: {url, testo}|null } */
const AVVISO_DOPO = 5;   // il richiamo va dopo questo numero di annunci

function luogoFrase(regione, provincia) {
  if (VICINO.pos) return `entro ${VICINO.km} km da ${VICINO.nome}`;
  if (provincia) return "in provincia di " + provincia;
  if (regione) return (regione === "Lazio" ? "nel " : regione === "Marche" ? "nelle " : "in ") + regione;
  return "in tutta Italia";
}
function urlCanale(c) { return /^https?:\/\//.test(c) ? c : "https://t.me/" + c.replace(/^@/, ""); }

function htmlAvviso(bot, o, vuoto) {
  const canale = o.canale
    ? `<p class="avv-can">Preferisci vedere tutto? <a href="${esc(o.canale.url)}" target="_blank" rel="noopener">${esc(o.canale.testo)}</a></p>` : "";
  if (!o.attivo)
    return `<p class="avv-t">🔔 Vuoi essere avvisato quando esce ${o.cosa}?</p>
      <p>Scegli ${o.scegli} nei filtri: ti scriviamo su Telegram, gratis.</p>${canale}`;
  if (o.payload.length > 64)   // limite di Telegram per il link
    return `<p class="avv-t">🔔 Per l'avviso hai scelto troppe voci</p><p>Togline qualcuna: al massimo 6–7.</p>${canale}`;
  const frase = `${o.cosa}${o.voci ? " per " + o.voci : ""} ${o.luogo}`;
  return `<p class="avv-t">🔔 ${vuoto ? "Per ora niente. Ti avvisiamo quando esce" : "Avvisami quando esce"} ${esc(frase)}${vuoto ? "?" : ""}</p>
    <p>Messaggio privato su Telegram, solo per quello che cerchi. Gratis.</p>
    <a class="avv-b" href="https://t.me/${esc(bot)}?start=${encodeURIComponent(o.payload)}" target="_blank" rel="noopener">Attiva l'avviso</a>${canale}`;
}

function mostraAvvisi(bot, o, nRisultati) {
  document.querySelectorAll(".avviso").forEach(b => {
    // senza risultati resta solo quello al posto della lista
    b.hidden = !bot || (b.id === "tgp" && !nRisultati && o.attivo);
    if (!b.hidden && b.id === "tgp" && FISSO && o.attivo && o.payload.length <= 64)   // pagine dedicate: una riga sola
      b.innerHTML = `<span>🔔 Avvisami quando ne esce uno${/^[A-Z0-9, ]{2,14}$/.test(o.voci || "") ? " per " + esc(o.voci) : " nuovo"}</span>
        <a class="avv-b" href="https://t.me/${esc(bot)}?start=${encodeURIComponent(o.payload)}" target="_blank" rel="noopener">Attiva</a>`;
    else if (!b.hidden) b.innerHTML = htmlAvviso(bot, o, b.classList.contains("vuoto"));
  });
}
