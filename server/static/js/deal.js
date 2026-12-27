// How the next new table is dealt: who deals first, and optionally which
// numbered deal. Chosen in the lobby settings, read when 開桌 starts a hand.

import { randomSeed } from './api.js';

const DEALER_KEY = 'mj-dealer';
const SEED_KEY = 'mj-next-seed'; // sessionStorage: one deal, then random again

// Play order from you, counter-clockwise.
const SEATS = ['你', '下家', '對家', '上家'];

function read(store, key) {
  try { return window[store].getItem(key); } catch (_) { return null; }
}

function write(store, key, value) {
  try {
    if (value === '') window[store].removeItem(key);
    else window[store].setItem(key, value);
  } catch (_) { /* a blocked store deals the default table */ }
}

function currentDealer() {
  const stored = Number(read('localStorage', DEALER_KEY));
  return SEATS[stored] ? stored : 0;
}

// When seat d deals, you sit (4 - d) % 4 after the dealer: the server's human_seat.
export function nextDeal() {
  const seed = read('sessionStorage', SEED_KEY);
  return { seed: seed ? Number(seed) : randomSeed(), humanSeat: (4 - currentDealer()) % 4 };
}

export function clearNextSeed() {
  write('sessionStorage', SEED_KEY, '');
}

function field(text, control) {
  const label = document.createElement('label');
  label.className = 'theme-control';
  label.append(text, control);
  return label;
}

export function dealControls() {
  const dealer = document.createElement('select');
  SEATS.forEach((name, index) => dealer.add(new Option(name, String(index))));
  dealer.value = String(currentDealer());
  dealer.addEventListener('change', () => write('localStorage', DEALER_KEY, dealer.value));

  const seed = document.createElement('input');
  seed.type = 'text';
  seed.inputMode = 'numeric';
  seed.maxLength = 9;
  seed.autocomplete = 'off';
  seed.placeholder = '隨機';
  seed.value = read('sessionStorage', SEED_KEY) || '';
  seed.addEventListener('input', () => {
    seed.value = seed.value.replace(/\D/g, '');
    write('sessionStorage', SEED_KEY, seed.value);
  });

  const note = document.createElement('p');
  note.className = 'note';
  note.textContent = '莊家和編號在整場開新桌時才會用到；編號只用一次。上一局還沒結束時，會先接著打。';
  return [field('整場誰先做莊', dealer), field('指定牌局編號', seed), note];
}
