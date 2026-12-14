// «Мои активы»: работа без интернета на сайте (GitHub Pages).
// Страница и prices.json — сначала из сети (так всегда свежая версия), без сети — из кэша.
// Иконки и шрифты — из кэша. Фото монет не кэшируем: их сотни, они чужие и тяжёлые.
const CACHE = 'aktivy-v2';   // обновляем также стратегию кэширования рыночных данных
const CORE = ['./', 'manifest.webmanifest', 'icons/icon-180.png', 'icons/icon-192.png', 'icons/icon-512.png'];
const FONTS = /^https:\/\/fonts\.(googleapis|gstatic)\.com\//;

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(CORE)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(caches.keys()
    .then(keys => Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k))))
    .then(() => self.clients.claim()));
});

// из сети, но не дольше ms; при ошибке или долгом ответе — из кэша
async function networkFirst(req, key, ms) {
  const cache = await caches.open(CACHE);
  const net = fetch(req).then(r => { if (r.ok) cache.put(key, r.clone()); return r; });
  net.catch(() => {});
  const cached = () => cache.match(key);
  try {
    return await Promise.race([net, new Promise((_, no) => setTimeout(no, ms))]);
  } catch (e) {
    return (await cached()) || net;      // в кэше нет — ждём сеть до конца
  }
}

async function cacheFirst(req) {
  const cache = await caches.open(CACHE);
  const hit = await cache.match(req);
  if (hit) return hit;
  const r = await fetch(req);
  if (r.ok) cache.put(req, r.clone());
  return r;
}

self.addEventListener('fetch', e => {
  const req = e.request;
  if (req.method !== 'GET') return;
  const url = new URL(req.url);
  if (req.mode === 'navigate') return e.respondWith(networkFirst(req, './', 4000));
  if (url.origin === location.origin) {
    if (url.pathname.endsWith('/prices.json')) return e.respondWith(networkFirst(req, 'prices.json', 6000));
    if (/\/(market|history)\//.test(url.pathname)) return e.respondWith(networkFirst(req, req, 6000));
    return e.respondWith(cacheFirst(req));
  }
  if (FONTS.test(req.url)) return e.respondWith(cacheFirst(req));
});
