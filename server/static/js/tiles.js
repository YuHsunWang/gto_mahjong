// Inline SVG tile components, preserving the engine's 0-33 tile contract.

import { HONOR_FACES, NUMERAL_FACES, tileBackSvg, tileFaceSvg } from './tile-faces.js';

const SUIT_CHARS = '萬筒條';

export function faceText(tile) {
  if (tile < 27) return NUMERAL_FACES[(tile % 9) + 1] + SUIT_CHARS[Math.floor(tile / 9)];
  return HONOR_FACES[tile - 27];
}

export function compactText(tile) {
  if (tile < 27) return `${(tile % 9) + 1}${'mps'[Math.floor(tile / 9)]}`;
  return `${tile - 26}z`;
}

// size: 'lg' stands in a hand, 'sm' lies on the table; as: 'div' | 'button'.
// turn: clockwise degrees that make the face look towards its owner's seat.
export function tileEl(tile, { size = 'lg', classes = [], as = 'div', turn = 0 } = {}) {
  const el = document.createElement(as);
  el.className = ['tile', size, ...(turn % 180 ? ['wide'] : []), ...classes].join(' ');
  el.title = faceText(tile);
  el.setAttribute('aria-label', faceText(tile));
  if (as === 'button') {
    el.type = 'button';
  } else {
    el.setAttribute('role', 'img');
  }
  el.append(tileFaceSvg(tile, { stance: size === 'lg' ? 'upright' : 'flat', turn }));
  return el;
}

// view: see tileBackSvg.
export function tileBackEl({ view = 'upright', size = 'sm', classes = [] } = {}) {
  const el = document.createElement('div');
  el.className = ['tile', 'tile-back', size, ...(view === 'flat-wide' ? ['wide'] : []), ...classes].join(' ');
  el.setAttribute('role', 'img');
  el.setAttribute('aria-label', '覆蓋的牌');
  el.append(tileBackSvg(view));
  return el;
}

// A tile drawn inside running text. Its name stays in the DOM, visually hidden,
// for screen readers, copying and text search.
export function tileMark(tile) {
  const el = document.createElement('span');
  el.className = 'tile-mark';
  el.title = faceText(tile);
  const name = document.createElement('span');
  name.className = 'visually-hidden';
  name.textContent = faceText(tile);
  el.append(tileFaceSvg(tile), name);
  return el;
}

// Groups of nodes with a separator in between: joined([[a], [b, c]], '、').
export function joined(groups, separator) {
  return groups.flatMap((group, index) => (index ? [separator, ...group] : group));
}

// Prose with its tile names drawn: 九萬, 四五六條, 4555678 條, 東風 and the engine's 3m.
const NAMED_TILES = /([一二三四五六七八九]+|[1-9]+) ?([萬筒條])|([東南西北])風|\b([1-9][mpsz])\b/g;
export function tileProse(text) {
  const parts = [];
  let end = 0;
  for (const match of text.matchAll(NAMED_TILES)) {
    const [name, ranks, suit, wind, compact] = match;
    parts.push(text.slice(end, match.index));
    if (compact) parts.push(...parseCompact(compact).map(tileMark));
    else if (wind) parts.push(tileMark(27 + HONOR_FACES.indexOf(wind)));
    else {
      for (const rank of ranks) {
        parts.push(tileMark(SUIT_CHARS.indexOf(suit) * 9 + (Number(rank) || NUMERAL_FACES.indexOf(rank)) - 1));
      }
    }
    end = match.index + name.length;
  }
  return [...parts, text.slice(end)].filter((part) => part !== '');
}

// Expand a 34-count array into a sorted list of tile indices.
export function countsToTiles(counts) {
  const tiles = [];
  counts.forEach((count, tile) => {
    for (let i = 0; i < count; i += 1) tiles.push(tile);
  });
  return tiles;
}

// Parse compact notation ("123m55z") into tile indices; returns null on junk.
// Client-side preview only — the server re-validates on submit.
export function parseCompact(text) {
  const tiles = [];
  const pattern = /(\d+)([mpsz])/g;
  const cleaned = text.trim();
  if (!cleaned) return [];
  let consumed = 0;
  let match;
  while ((match = pattern.exec(cleaned)) !== null) {
    consumed += match[0].length;
    const offset = { m: 0, p: 9, s: 18, z: 27 }[match[2]];
    for (const digit of match[1]) {
      const rank = Number(digit);
      if (rank < 1 || (match[2] === 'z' && rank > 7) || rank > 9) return null;
      tiles.push(offset + rank - 1);
    }
  }
  return consumed === cleaned.replace(/\s/g, '').length ? tiles : null;
}

// The engine names a scoring item in both languages: "dealer streak x2 (連莊拉莊)".
export function taiName(name) {
  const chinese = name.match(/[（(]([^（()）]+)[）)]/);
  const times = name.match(/ x(\d+) /);
  return chinese ? chinese[1] + (times ? ` ×${times[1]}` : '') : name;
}
