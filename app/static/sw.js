/* Service worker: офлайн-оболочка приложения (см. ТЗ 14.6 — работа при нестабильной связи). */
const CACHE = 'milk-supply-v1';
const SHELL = [
    '/static/css/app.css',
    '/static/css/theme.css',
    '/static/js/app.js',
    '/static/vendor/bootstrap.min.css',
    '/static/vendor/bootstrap-icons.min.css',
    '/static/vendor/bootstrap.bundle.min.js',
    '/static/manifest.webmanifest',
];

self.addEventListener('install', (event) => {
    event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', (event) => {
    event.waitUntil(
        caches.keys().then((keys) => Promise.all(keys.filter((key) => key !== CACHE).map((key) => caches.delete(key))))
            .then(() => self.clients.claim())
    );
});

self.addEventListener('fetch', (event) => {
    const request = event.request;
    if (request.method !== 'GET') { return; }

    const url = new URL(request.url);
    if (url.origin !== self.location.origin) { return; }
    if (url.pathname.startsWith('/api/') || url.pathname === '/metrics') { return; }

    // Статика — из кэша, страницы — сеть с подстановкой кэша при сбое
    if (url.pathname.startsWith('/static/')) {
        event.respondWith(caches.match(request).then((cached) => cached || fetch(request)));
        return;
    }

    event.respondWith(
        fetch(request)
            .then((response) => {
                const copy = response.clone();
                caches.open(CACHE).then((cache) => cache.put(request, copy)).catch(() => {});
                return response;
            })
            .catch(() => caches.match(request))
    );
});
