// Service worker: installable PWA plus Web Push. No offline caching.
self.addEventListener('install', () => self.skipWaiting());
self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));

self.addEventListener('push', (e) => {
  const d = e.data ? e.data.json() : {};
  e.waitUntil(
    (async () => {
      if (typeof d.badge === 'number' && self.navigator.setAppBadge) {
        try {
          if (d.badge) await self.navigator.setAppBadge(d.badge);
          else await self.navigator.clearAppBadge();
        } catch {}
      }
      await self.registration.showNotification(d.title || 'Agent Hub', {
        body: d.body || '',
        tag: d.tag,
        icon: '/icon-192.png',
        badge: '/icon-192.png',
        data: { url: d.url || '/' },
      });
    })(),
  );
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || '/';
  e.waitUntil(
    (async () => {
      const wins = await self.clients.matchAll({ type: 'window', includeUncontrolled: true });
      for (const w of wins) {
        if ('focus' in w) {
          w.postMessage({ open: url });
          return w.focus();
        }
      }
      return self.clients.openWindow(url);
    })(),
  );
});
