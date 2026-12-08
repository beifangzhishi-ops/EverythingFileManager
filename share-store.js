// Shared by the service worker and page; each incoming batch is independent.
function shareDB() {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open('efm-shares', 1);
    req.onupgradeneeded = () => req.result.createObjectStore('batches');
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}
async function shareStore(mode, action) {
  const db = await shareDB();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('batches', mode);
      const req = action(tx.objectStore('batches'));
      tx.oncomplete = () => resolve(req.result);
      tx.onabort = tx.onerror = () => reject(tx.error || req.error);
    });
  } finally { db.close(); }
}
const saveShared = (id, files) => shareStore('readwrite', s => s.put(files, id));
const loadShared = id => shareStore('readonly', s => s.get(id));
const removeShared = id => shareStore('readwrite', s => s.delete(id));
