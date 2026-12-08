importScripts('./share-store.js');
const scope = new URL(self.registration.scope);
const shareTarget = new URL('share-target', scope);
self.addEventListener('install', event => event.waitUntil(self.skipWaiting()));
self.addEventListener('activate', event => event.waitUntil(self.clients.claim()));
self.addEventListener('fetch', event => {
  const url = new URL(event.request.url);
  if (url.origin !== scope.origin || url.pathname !== shareTarget.pathname || event.request.method !== 'POST') return;
  event.respondWith((async () => {
    try {
      const form = await event.request.formData();
      const files = form.getAll('files').filter(f => f instanceof File && f.name);
      if (!files.length) throw new Error('No files');
      const id = crypto.randomUUID();
      await saveShared(id, files);
      return Response.redirect(new URL('?share=' + id, scope), 303);
    } catch (e) {
      return Response.redirect(new URL('?share=error', scope), 303);
    }
  })());
});
