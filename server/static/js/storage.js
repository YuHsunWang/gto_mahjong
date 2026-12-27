// Browser storage that may be blocked: then reads are empty, writes are dropped,
// and every screen still works with its defaults. `store` is 'localStorage' or
// 'sessionStorage'.

export function read(store, key) {
  try { return globalThis[store].getItem(key); } catch (_) { return null; }
}

export function write(store, key, value) {
  try {
    if (value === '') globalThis[store].removeItem(key);
    else globalThis[store].setItem(key, value);
  } catch (_) { /* blocked or full */ }
}
