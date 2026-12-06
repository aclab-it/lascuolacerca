/* Invito discreto a installare il sito come app (solo telefono, mai se già installato o rifiutato da poco). */
(function () {
  var standalone = window.matchMedia("(display-mode: standalone)").matches || navigator.standalone;
  var mobile = /Android|iPhone|iPad|iPod/i.test(navigator.userAgent);
  if (standalone || !mobile) return;
  var CHIAVE = "lsc-installa-no";
  function leggi() { try { return +localStorage.getItem(CHIAVE) || 0; } catch (e) { return 0; } }
  function scrivi() { try { localStorage.setItem(CHIAVE, String(Date.now())); } catch (e) {} }
  if (Date.now() - leggi() < 30 * 864e5) return; // rifiutato negli ultimi 30 giorni

  var ios = /iPhone|iPad|iPod/i.test(navigator.userAgent);
  var richiesta = null;

  function mostra() {
    if (document.getElementById("lsc-installa")) return;
    var b = document.createElement("div");
    b.id = "lsc-installa";
    b.setAttribute("role", "dialog");
    b.style.cssText = "position:fixed;left:10px;right:10px;bottom:10px;z-index:9999;background:#0f5c4d;color:#fff;" +
      "border-radius:14px;padding:12px 14px;box-shadow:0 6px 24px rgba(0,0,0,.25);font:15px/1.35 system-ui,-apple-system,sans-serif;" +
      "display:flex;gap:10px;align-items:center;max-width:560px;margin:auto";
    var testo = ios
      ? "Aggiungi La Scuola Cerca alla schermata Home: tocca <b>Condividi</b> e poi <b>Aggiungi alla schermata Home</b>."
      : "Installa La Scuola Cerca sul telefono: la apri con un tocco, come un'app.";
    b.innerHTML = '<img src="/icon-192.png" width="36" height="36" alt="" style="border-radius:8px;flex:none">' +
      '<div style="flex:1">' + testo + "</div>" +
      (ios ? "" : '<button id="lsc-si" style="flex:none;background:#fff;color:#0f5c4d;border:0;border-radius:9px;padding:8px 12px;font-weight:700;font-size:14px">Installa</button>') +
      '<button id="lsc-no" aria-label="Chiudi" style="flex:none;background:none;border:0;color:#fff;font-size:22px;line-height:1;padding:0 2px">×</button>';
    document.body.appendChild(b);
    document.getElementById("lsc-no").onclick = function () { scrivi(); b.remove(); };
    var si = document.getElementById("lsc-si");
    if (si) si.onclick = function () {
      b.remove();
      if (!richiesta) return;
      richiesta.prompt();
      richiesta.userChoice.then(function (r) { if (r.outcome !== "accepted") scrivi(); });
      richiesta = null;
    };
  }

  if (ios) {
    // Safari su iPhone non offre il pulsante: mostra le istruzioni dopo qualche secondo
    if (/Safari/i.test(navigator.userAgent) && !/CriOS|FxiOS|EdgiOS/i.test(navigator.userAgent)) setTimeout(mostra, 15000);
  } else {
    window.addEventListener("beforeinstallprompt", function (e) {
      e.preventDefault();
      richiesta = e;
      setTimeout(mostra, 10000);
    });
  }
  window.addEventListener("appinstalled", function () { scrivi(); var b = document.getElementById("lsc-installa"); if (b) b.remove(); });
})();
