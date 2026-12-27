/**
 * Offline-first IndexedDB store for SpendGuard AI Web.
 * Persists cached receipts, products, queued offline uploads, and optimistic mutations.
 */

const DB_NAME = "spendguard_offline_v1";
const DB_VERSION = 1;

export interface QueuedUpload {
  id: string;
  filename: string;
  mime_type: string;
  doc_type: string;
  blob: ArrayBuffer;
  created_at: string;
  attempts: number;
  last_error?: string;
}

export interface QueuedMutation {
  client_mutation_id: string;
  entity_type: "receipt" | "product";
  entity_id: string;
  operation: "upsert" | "delete";
  base_version: number | null;
  payload: Record<string, unknown>;
  created_at: string;
}

function openDB(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    const req = indexedDB.open(DB_NAME, DB_VERSION);
    req.onupgradeneeded = () => {
      const db = req.result;
      if (!db.objectStoreNames.contains("receipts")) db.createObjectStore("receipts", { keyPath: "id" });
      if (!db.objectStoreNames.contains("products")) db.createObjectStore("products", { keyPath: "id" });
      if (!db.objectStoreNames.contains("upload_queue")) db.createObjectStore("upload_queue", { keyPath: "id" });
      if (!db.objectStoreNames.contains("mutation_queue")) db.createObjectStore("mutation_queue", { keyPath: "client_mutation_id" });
      if (!db.objectStoreNames.contains("meta")) db.createObjectStore("meta", { keyPath: "key" });
    };
    req.onsuccess = () => resolve(req.result);
    req.onerror = () => reject(req.error);
  });
}

async function putAll<T>(storeName: string, items: T[]): Promise<void> {
  const db = await openDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, "readwrite");
    const store = tx.objectStore(storeName);
    for (const item of items) store.put(item);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

async function getAll<T>(storeName: string): Promise<T[]> {
  const db = await openDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, "readonly");
    const req = tx.objectStore(storeName).getAll();
    req.onsuccess = () => resolve(req.result as T[]);
    req.onerror = () => reject(req.error);
  });
}

async function deleteKey(storeName: string, key: string): Promise<void> {
  const db = await openDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, "readwrite");
    tx.objectStore(storeName).delete(key);
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

async function clearStore(storeName: string): Promise<void> {
  const db = await openDB();
  return new Promise((resolve, reject) => {
    const tx = db.transaction(storeName, "readwrite");
    tx.objectStore(storeName).clear();
    tx.oncomplete = () => resolve();
    tx.onerror = () => reject(tx.error);
  });
}

export const offlineStore = {
  cacheReceipts: <T>(items: T[]) => putAll("receipts", items),
  getCachedReceipts: <T>() => getAll<T>("receipts"),
  cacheProducts: <T>(items: T[]) => putAll("products", items),
  getCachedProducts: <T>() => getAll<T>("products"),

  enqueueUpload: (item: QueuedUpload) => putAll("upload_queue", [item]),
  getQueuedUploads: () => getAll<QueuedUpload>("upload_queue"),
  removeQueuedUpload: (id: string) => deleteKey("upload_queue", id),

  enqueueMutation: (item: QueuedMutation) => putAll("mutation_queue", [item]),
  getQueuedMutations: () => getAll<QueuedMutation>("mutation_queue"),
  removeQueuedMutation: (id: string) => deleteKey("mutation_queue", id),

  async setLastSync(iso: string) {
    await putAll("meta", [{ key: "last_sync", value: iso }]);
  },
  async getLastSync(): Promise<string | null> {
    const db = await openDB();
    return new Promise((resolve) => {
      const tx = db.transaction("meta", "readonly");
      const req = tx.objectStore("meta").get("last_sync");
      req.onsuccess = () => resolve((req.result?.value as string) || null);
      req.onerror = () => resolve(null);
    });
  },

  async clearAll(): Promise<void> {
    for (const s of ["receipts", "products", "upload_queue", "mutation_queue", "meta"]) {
      await clearStore(s);
    }
  },
};
