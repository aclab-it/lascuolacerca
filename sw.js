// Service worker minimo: rende il sito installabile come app e lo apre anche offline
// (mostra l'ultima versione vista). I dati vengono sempre presi prima dalla rete.
const CACHE = "lsc-v10";
const BASE = ["./", "index.html", "interpelli.html", "mappa.html", "esperti.css", "esperti.js", "interpelli.css", "interpelli.js", "filtri.js", "avviso.js", "vicino.js", "favicon.svg", "icon-192.png"];
self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(BASE)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(k => Promise.all(k.filter(n => n !== CACHE).map(n => caches.delete(n))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", e => {
  const req = e.request;
  if (req.method !== "GET" || new URL(req.url).origin !== location.origin) return;
  e.respondWith(
    fetch(req).then(r => {
      if (r.ok) { const copia = r.clone(); caches.open(CACHE).then(c => c.put(req, copia)); }
      return r;
    }).catch(() => caches.match(req).then(r => r || caches.match("./")))
  );
});
