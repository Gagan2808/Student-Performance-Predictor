/* Student Platform service worker.
 * Caches ONLY public static files (styles, scripts, icons, the offline page) so the app starts fast and
 * shows a friendly page without a connection. API requests (/api/...) are never cached or stored, so no
 * student data, scores or sessions end up on the device through this worker.
 * New versions wait until the student chooses "Update" (no silent swaps mid-session). */
const VERSION = "__VERSION__";
const CACHE = `spp-shell-${VERSION}`;
const V = `/v/${VERSION}/static`;  // versioned addresses: change with every website update
const SHELL = [
  `${V}/css/app.css`, `${V}/js/app.js`, `${V}/js/charts.js`, `${V}/js/pwa.js`,
  "/static/css/app.css", "/static/favicon.svg", "/static/icons/icon-192.png", "/static/icons/icon-512.png",
  "/static/offline.html", "/static/js/offline.js", "/manifest.webmanifest",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)));
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    for (const key of await caches.keys()) if (key.startsWith("spp-shell-") && key !== CACHE) await caches.delete(key);
    await self.clients.claim();
  })());
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin) return;  // let the browser handle it
  if (url.pathname.startsWith("/api/")) return;                            // never cache private data

  if (req.mode === "navigate") {
    // Always try the network first so students get the current site; offline page as the fallback.
    event.respondWith(fetch(req).catch(() => caches.match("/static/offline.html")));
    return;
  }
  if (url.pathname.startsWith("/v/")) {
    // Versioned files never change at a given address, so the cached copy is always correct.
    event.respondWith(caches.match(req).then((hit) => hit || fetch(req)));
    return;
  }
  if (url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    // Unversioned files (icons, offline page): use the network, fall back to the cache offline.
    event.respondWith(fetch(req).catch(() => caches.match(req)));
  }
});

// Tapping a system notification opens (or focuses) the platform on the right page.
self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  const link = (event.notification.data && event.notification.data.link) || "#/notifications";
  const target = new URL("/" + (link.startsWith("#") ? link : "#/notifications"), self.location.origin).href;
  event.waitUntil((async () => {
    const wins = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const w of wins) {
      if (new URL(w.url).origin === self.location.origin) { await w.focus(); return w.navigate(target); }
    }
    return self.clients.openWindow(target);
  })());
});
