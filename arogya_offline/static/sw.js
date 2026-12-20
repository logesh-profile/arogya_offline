const CACHE_NAME = 'arogya-offline-pwa-v7';
const CORE_ASSETS = [
  '/',
  '/login',
  '/analytics',
  '/monitor',
  '/static/manifest.json',
  '/static/fonts/fonts.css',
  '/static/css/style.css?v=5.4.0',
  '/static/css/login.css?v=2.1.0',
  '/static/css/analytics.css?v=5.4.0',
  '/static/assets/icon-192.png',
  '/static/assets/icon-512.png',
  '/static/assets/companion_login.svg',
  '/static/assets/companion_signup.svg',
  '/static/i18n.js'
];

self.addEventListener('install', (event) => {
  self.skipWaiting();
  event.waitUntil(
    caches.open(CACHE_NAME).then((cache) => cache.addAll(CORE_ASSETS).catch(() => {}))
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(keys.filter((k) => k !== CACHE_NAME).map((k) => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (event) => {
  const req = event.request;
  const url = new URL(req.url);
  if (req.method !== 'GET' || url.pathname.startsWith('/api/') || url.pathname.startsWith('/audio/')) {
    return;
  }
  event.respondWith(
    fetch(req)
      .then((res) => {
        if (res && res.status === 200) {
          const copy = res.clone();
          caches.open(CACHE_NAME).then((cache) => cache.put(req, copy));
        }
        return res;
      })
      .catch(() => caches.match(req).then((cached) => cached || caches.match('/')))
  );
});
