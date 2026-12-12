/* Service worker: lets the site open from the home screen and offline.
   Page and stock list: network first (data changes twice a day), saved copy when offline.
   Icons and manifest: saved copy first. Other sites (fonts, 3D library, sign-in) are left to the browser. */
const VERSION = '/*BUILD*/dev';
const CACHE = 'stockmap-' + VERSION;
const SHELL = ['./', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'icon-180.png'];
self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k.startsWith('stockmap-') && k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const req = e.request, url = new URL(req.url);
  if (req.method !== 'GET' || url.origin !== self.location.origin) return;
  const fresh = req.mode === 'navigate' || url.pathname.endsWith('/index.json') || url.pathname.endsWith('/fund.json') || url.pathname.endsWith('/');
  if (fresh) {
    e.respondWith(fetch(req).then(r => {
      if (r.ok) { const copy = r.clone(); caches.open(CACHE).then(c => c.put(req.mode === 'navigate' ? './' : req, copy)); }
      return r;
    }).catch(() => caches.match(req.mode === 'navigate' ? './' : req).then(r => r || caches.match('./'))));
    return;
  }
  e.respondWith(caches.match(req).then(r => r || fetch(req)));
});
