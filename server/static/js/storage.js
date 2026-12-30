// Browser storage that may be blocked or full: a value it refuses is kept here
// until the page closes, so what the player picked is still what is used.
// `store` is 'localStorage' or 'sessionStorage'; an empty value removes the key.

const refused = new Map();

export function read(store, key) {
  if (refused.has(store + key)) return refused.get(store + key);
  try { return globalThis[store].getItem(key); } catch (_) { return null; }
}

export function write(store, key, value) {
  try {
    if (value === '') globalThis[store].removeItem(key);
    else globalThis[store].setItem(key, value);
    refused.delete(store + key);
  } catch (_) {
    refused.set(store + key, value === '' ? null : String(value));
  }
}
