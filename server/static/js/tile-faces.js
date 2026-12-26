// Original tile artwork, drawn from plain shapes plus brush outlines.
// Every face is drawn once in a hidden sprite. A tile on the page is only a few
// <use> references, so a full table stays light and follows the theme variables.
// Engine indices stay 0–33; flowers use a separate, sample-only API.
import { TILE_GLYPHS } from './tile-face-glyphs.js';
export const NUMERAL_FACES = ['', '一', '二', '三', '四', '五', '六', '七', '八', '九'];
export const HONOR_FACES = ['東', '南', '西', '北', '白', '發', '中'];

export const TILE_THEMES = [
  { id: 'A', name: '瓷白', english: 'Porcelain', page: '#F3F5F7', felt: '#CCDCE5', feltHi: '#DDE8EE', feltLo: '#B8CAD5', rail: '#A9BBC8', railHi: '#D4DFE7', ink: '#203344', muted: '#475d6b', line: '#ccd7df', tableInk: '#425664', face: '#fbfaf2', edge: '#cfcabc', side: '#c8c2b1', foot: '#ada694', red: '#b72e2b', blue: '#254e83', green: '#176543', back: '#15583f', backEdge: '#0d3c2c', backHi: '#377b5f', note: '藍灰毛氈 · 象牙白牌 · 深綠牌背', detail: '沿用目前瓷白桌面色票' },
  { id: 'B', name: '茶室', english: 'Tea room', page: '#F7F2E8', felt: '#DDD5C4', feltHi: '#e9e2d3', feltLo: '#d0c6b2', rail: '#DFC6A6', railHi: '#efddc6', ink: '#4a4034', muted: '#6e5d49', line: '#dfd4c1', tableInk: '#655746', face: '#fff5df', edge: '#d5c6a8', side: '#d3c4a7', foot: '#b7a387', red: '#a73032', blue: '#334b70', green: '#38613f', back: '#802f45', backEdge: '#542334', backHi: '#ae5b6c', note: '米色織蓆 · 奶油牌 · 酒紅牌背', detail: '淡木色桌框與細緻交織紋理' },
  { id: 'C', name: '夜藍', english: 'Night blue', page: '#111e32', felt: '#203b60', feltHi: '#2a4a72', feltLo: '#172d4c', rail: '#0f2038', railHi: '#3e5471', ink: '#edf3ff', muted: '#b5c7df', line: '#3b506c', tableInk: '#c0d0e6', face: '#ffffff', edge: '#cbd5e2', side: '#c4cede', foot: '#9aaac2', red: '#bb2f3d', blue: '#204e9b', green: '#136447', back: '#2861b0', backEdge: '#173c77', backHi: '#6792d2', note: '深海軍藍毛氈 · 純白牌 · 藍色牌背', detail: '俐落的行動牌桌質感' },
  { id: 'D', name: '聯名風', english: 'Sparrow club', page: '#fff4f4', felt: '#f5dfe4', feltHi: '#fae9ed', feltLo: '#eed2da', rail: '#dba8b8', railHi: '#f5d6df', ink: '#673e50', muted: '#805465', line: '#e6c8d2', tableInk: '#875366', face: '#ffffff', edge: '#e1d7df', side: '#e3dce5', foot: '#c4b4c6', red: '#da385c', blue: '#428ac1', green: '#369866', back: '#bd6e9c', backEdge: '#935278', backHi: '#e8adce', note: '淡粉彩點 · 亮白牌 · 糖果粉牌背', detail: '原創圓麻雀與彩色花草刻線' },
];

// Only tile variables are installed here. Table palettes remain the app's concern.
// A is the default; setting data-table-theme on <html> updates existing SVGs.
if (!document.documentElement.hasAttribute('data-table-theme')) {
  document.documentElement.dataset.tableTheme = 'A';
}
const themeStyle = document.createElement('style');
themeStyle.dataset.tileThemes = '';
themeStyle.textContent = TILE_THEMES.map(t => {
  const colors = {
    bone: t.face, 'bone-edge': t.edge, 'tile-side': t.side, 'tile-foot': t.foot,
    'tile-ink': t.id === 'D' ? '#6276b8' : '#202d40', cinnabar: t.red,
    'tile-blue': t.blue, 'tile-green': t.green, 'tile-back': t.back,
    'tile-back-edge': t.backEdge, 'tile-back-highlight': t.backHi,
    'tile-blossom': t.id === 'D' ? 'none' : '#f8e7df',
    'tile-branch': t.id === 'D' ? '#b28b78' : '#79523c',
    'tile-orchid': t.id === 'D' ? '#9874bc' : t.blue,
    'tile-traditional-display': t.id === 'D' ? 'none' : 'inline',
    'tile-club-display': t.id === 'D' ? 'inline' : 'none',
  };
  const selector = `${t.id === 'A' ? ':root, ' : ''}[data-table-theme="${t.id}"]`;
  return `${selector} {${Object.entries(colors).map(([key, value]) => `--${key}:${value};`).join('')}}`;
}).join('\n')
  // The pale copy under the pigment. Theme D's sparrow has fixed colours, so skip it.
  + '\n.tile-lip {--bone:#fff;--tile-ink:#fff;--cinnabar:#fff;--tile-blue:#fff;--tile-green:#fff;--tile-club-display:none;}';
document.head.append(themeStyle);

const PIGMENT = Object.freeze({
  face: 'var(--bone)', edge: 'var(--bone-edge)', side: 'var(--tile-side)',
  ink: 'var(--tile-ink)', red: 'var(--cinnabar)',
  blue: 'var(--tile-blue)', green: 'var(--tile-green)', back: 'var(--tile-back)',
  backEdge: 'var(--tile-back-edge)', backHi: 'var(--tile-back-highlight)',
  blossom: 'var(--tile-blossom)', branch: 'var(--tile-branch)', orchid: 'var(--tile-orchid)',
});

function variants(traditional, club) {
  return `<g style="display:var(--tile-traditional-display)">${traditional}</g><g style="display:var(--tile-club-display)">${club}</g>`;
}

function path(d, color, width = 7) {
  return `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linecap="round" stroke-linejoin="round"/>`;
}

const round = value => Number(value.toFixed(2));

// The brush font draws these numerals lighter than the others. An outline of this
// width gives the whole row one weight.
const NUMERAL_WEIGHT = Object.freeze({ 伍: 1.4, 六: .6, 七: .5, 九: .5 });
const STRETCH = 1.2;

// Always as wide as the box, so no tile looks wider than its neighbour. The height
// follows the box as far as STRETCH allows, which keeps 一 and 二 flat.
// Centred on the actual ink rather than the font's advance or em square.
function glyph(name, color, x, y, width, height) {
  const { path: outline, bbox: [left, top, right, bottom] } = TILE_GLYPHS[name];
  const sx = width / (right - left);
  const sy = Math.min(Math.max(height / (bottom - top), sx / STRETCH), sx * STRETCH);
  const dx = x + width / 2 - (left + right) * sx / 2;
  const dy = y + height / 2 - (top + bottom) * sy / 2;
  const weight = NUMERAL_WEIGHT[name];
  const outlined = weight ? ` stroke="${color}" stroke-width="${round(weight / sx)}" stroke-linejoin="round"` : '';
  return `<path d="${outline}" fill="${color}"${outlined} transform="translate(${round(dx)} ${round(dy)}) scale(${sx.toFixed(5)} ${sy.toFixed(5)})"/>`;
}

/* ---------- faces: artwork centred on (0, 0) in an 80 × 100 box ---------- */

// The point `radius` above the centre and `side` to its right, turned clockwise.
function polar(radius, degrees, side = 0) {
  const a = degrees * Math.PI / 180;
  return `${round(side * Math.cos(a) + radius * Math.sin(a))} ${round(side * Math.sin(a) - radius * Math.cos(a))}`;
}

function petals(count, inner, outer, width, turn = 0) {
  const bulge = inner + (outer - inner) * .62;
  return Array.from({ length: count }, (_, i) => {
    const a = turn + i * 360 / count;
    return `M${polar(inner, a)}Q${polar(bulge, a, -width)} ${polar(outer, a)}Q${polar(bulge, a, width)} ${polar(inner, a)}Z`;
  }).join('');
}

function disc(r, color) { return `<circle r="${round(r)}" fill="${color}"/>`; }
function ring(r, width, color = PIGMENT.face) { return `<circle r="${round(r)}" fill="none" stroke="${color}" stroke-width="${round(width)}"/>`; }

function dot(x, y, r, color) {
  return `<g transform="translate(${x} ${y})">${disc(r, color)}${ring(r * .75, r * .12)}<path d="${petals(8, r * .13, r * .57, r * .16)}" fill="${PIGMENT.face}"/></g>`;
}

function medallion() {
  const { face, blue, green, red } = PIGMENT;
  return disc(38, blue) + ring(33.2, 1.7)
    + `<path d="${petals(20, 21.5, 31, 3.1)}" fill="${face}"/>`
    + disc(20.6, face) + disc(18.8, green) + ring(16, 1.2)
    + disc(12.6, face) + disc(11.6, red)
    + `<path d="${petals(8, 2.6, 9.6, 2.7)}" fill="${face}"/>`;
}

// One bamboo cane: two jointed lengths, each with a knot at both ends. A slanted
// cane is a single length, which stays readable on a small tile.
function cane(x, y, length, width, color, angle = 0) {
  const knot = width * .36, end = width / 2 - knot / 2, shaft = width * .37, waist = width * .27;
  const joint = (top, bottom) => {
    const a = top + knot, b = bottom - knot, middle = (a + b) / 2;
    const arc = `a${round(knot / 2)} ${round(knot / 2)} 0 0 1 0 `;
    return `M${round(-end)} ${round(top)}H${round(end)}${arc}${round(knot)}L${round(shaft)} ${round(a)}Q${round(waist)} ${round(middle)} ${round(shaft)} ${round(b)}`
      + `L${round(end)} ${round(b)}${arc}${round(knot)}H${round(-end)}${arc}${round(-knot)}L${round(-shaft)} ${round(b)}Q${round(-waist)} ${round(middle)} ${round(-shaft)} ${round(a)}L${round(-end)} ${round(a)}${arc}${round(-knot)}Z`;
  };
  const half = length / 2;
  const lengths = angle ? [[-half, half]] : [[-half, -.5], [.5, half]];
  const shine = lengths.map(([top, bottom]) => `M${round(-width * .1)} ${round(top + knot + 1.6)}V${round(bottom - knot - 1.6)}`).join('');
  return `<g transform="translate(${x} ${y})${angle ? ` rotate(${angle})` : ''}"><path d="${lengths.map(([top, bottom]) => joint(top, bottom)).join('')}" fill="${color}"/>${path(shine, PIGMENT.face, round(width * .14))}</g>`;
}

// Full patterns share one width per suit: about 75 for dots, 70 to 74 for bamboo.
export const DOT_LAYOUTS = Object.freeze({
  2: [22.5, [[0, -26, 'green'], [0, 26, 'blue']]],
  3: [16, [[-21.5, -32, 'blue'], [0, 0, 'red'], [21.5, 32, 'green']]],
  4: [17.5, [[-20, -27.5, 'blue'], [20, -27.5, 'green'], [-20, 27.5, 'green'], [20, 27.5, 'blue']]],
  5: [15.2, [[-22.4, -32.5, 'blue'], [22.4, -32.5, 'green'], [0, 0, 'red'], [-22.4, 32.5, 'green'], [22.4, 32.5, 'blue']]],
  6: [15, [[-20.5, -35, 'green'], [20.5, -35, 'green'], ...[3, 35].flatMap(y => [[-20.5, y, 'red'], [20.5, y, 'red']])]],
  7: [12.4, [[-25, -38, 'green'], [0, -28.5, 'green'], [25, -19, 'green'], ...[11.5, 38].flatMap(y => [[-17.5, y, 'red'], [17.5, y, 'red']])]],
  8: [12.4, [-39, -13, 13, 39].flatMap(y => [[-20, y, 'blue'], [20, y, 'blue']])],
  9: [11.9, [[-33, 'green'], [0, 'red'], [33, 'blue']].flatMap(([y, color]) => [-25.4, 0, 25.4].map(x => [x, y, color]))],
});

export const BAMBOO_LAYOUTS = Object.freeze({
  2: [47, 18, [[0, -25], [0, 25]]],
  3: [47, 17, [[0, -25], [-22.5, 25], [22.5, 25]]],
  4: [47, 17, [[-22.5, -25], [22.5, -25], [-22.5, 25], [22.5, 25]]],
  5: [46, 15.5, [[-27.2, -26], [27.2, -26], [0, 0, 'red'], [-27.2, 26], [27.2, 26]]],
  6: [47, 15.5, [-25, 25].flatMap(y => [-27.2, 0, 27.2].map(x => [x, y]))],
  7: [31, 14.5, [[0, -34.5, 'red'], ...[0, 34.5].flatMap(y => [-27.5, 0, 27.5].map(x => [x, y]))]],
  // The classic W over M: upright canes outside, a peak and a valley between them.
  8: [44, 13, [-1, 1].flatMap(half => [
    [-30.5, half * 26], [-11.8, half * 21.2, 'green', half * -26, 32],
    [11.8, half * 21.2, 'green', half * 26, 32], [30.5, half * 26],
  ])],
  9: [31, 14.5, [-34.5, 0, 34.5].flatMap(y => [[-27.5, y], [0, y, 'red'], [27.5, y]])],
});

// Original sparrow: one continuous round head/body, short pointed beak,
// oval wings and three tail feathers. No ears, whiskers, bow, or cat features.
function sparrow() {
  const outline = '#946c57';
  const body = '#d9b594';
  return `<g stroke="${outline}" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round">
    <path d="M39 89L32 108L46 101L53 110L58 92" fill="${'#9c6c51'}"/>
    <path d="M51 25Q74 22 77 48Q89 60 80 81Q72 99 48 97Q24 96 18 77Q10 59 24 45Q25 27 44 25Q39 20 43 19Q51 20 54 25" fill="${body}"/>
    <path d="M27 38Q33 23 51 26Q68 24 73 41Q61 34 52 38Q39 32 27 38Z" fill="${'#a8795d'}" stroke="none"/>
    <path d="M25 61Q48 48 70 61Q78 86 52 91Q29 91 25 61" fill="${'#fff5e4'}" stroke="none"/>
    <path d="M24 65Q38 60 42 72Q36 81 23 77M71 65Q61 63 59 74Q68 83 77 76" fill="${'#ad7e5d'}"/>
    <path d="M43 51L54 55L45 60Z" fill="#ecb04b" stroke="#bb8438" stroke-width="1.5"/>
    <path d="M43 63Q49 67 55 62Q54 73 48 71Z" fill="#79513f" stroke="none"/>
    <circle cx="34" cy="47" r="2.6" fill="#3b3e48" stroke="none"/><circle cx="64" cy="47" r="2.6" fill="#3b3e48" stroke="none"/>
    <path d="M37 96L35 101M64 95L66 101" stroke="#bb8438"/>
    <ellipse cx="28" cy="57" rx="4" ry="2.5" fill="#ec9da8" stroke="none"/><ellipse cx="69" cy="57" rx="4" ry="2.5" fill="#ec9da8" stroke="none"/>
  </g>`;
}

// The bird on its branch from the first version of this table, kept by request.
function bird() {
  const { face, red, blue, green } = PIGMENT;
  return `<g stroke-linecap="round" stroke-linejoin="round">
    ${path('M21 104Q37 87 43 72M27 109L48 77', green, 3)}
    <path d="M32 71Q18 48 38 38Q38 19 56 20Q72 21 70 37L82 41L69 46Q70 65 59 77Q42 87 32 71Z" fill="${green}"/>
    <path d="M40 42Q61 46 58 68Q44 73 34 59" fill="${blue}" stroke="${face}" stroke-width="1.3"/>
    <path d="M42 48L54 58M39 55L50 65" stroke="${face}" stroke-width="1.4"/>
    <path d="M55 21Q65 22 68 33L54 32Z" fill="${red}"/><circle cx="61" cy="33" r="2" fill="${face}"/>
    ${path('M47 78L47 89L38 91M58 76L61 87L69 88M21 110Q40 104 75 108', red, 2.4)}
    ${path('M70 106L73 95L79 91', green, 2)}
  </g>`;
}

function whiteFrame() {
  const { blue } = PIGMENT;
  const plaque = (x, y, notch) => `M${-x + notch} ${-y}H${x - notch}A${notch} ${notch} 0 0 0 ${x} ${-y + notch}V${y - notch}A${notch} ${notch} 0 0 0 ${x - notch} ${y}H${-x + notch}A${notch} ${notch} 0 0 0 ${-x} ${y - notch}V${-y + notch}A${notch} ${notch} 0 0 0 ${-x + notch} ${-y}Z`;
  const studs = [[-31, -42], [31, -42], [-31, 42], [31, 42]].map(([x, y]) => `<circle cx="${x}" cy="${y}" r="3.6" fill="${blue}"/>`).join('');
  return path(plaque(31, 42, 9), blue, 5) + path(plaque(24, 35, 7), blue, 1.7) + studs;
}

function faceArt(tile) {
  const { ink, red, green } = PIGMENT;
  const rank = tile % 9 + 1;
  if (tile < 9) return glyph(rank === 5 ? '伍' : NUMERAL_FACES[rank], ink, -26, -48, 52, 41) + glyph('萬', red, -26, -2, 52, 51);
  if (tile === 9) return medallion();
  if (tile === 18) return variants(`<g transform="translate(-51 -64.5)">${bird()}</g>`, `<g transform="translate(-48 -61)">${sparrow()}</g>`);
  if (tile < 18) {
    const [radius, spots] = DOT_LAYOUTS[rank];
    return spots.map(([x, y, color]) => dot(x, y, radius, PIGMENT[color])).join('');
  }
  if (tile < 27) {
    const [length, width, canes] = BAMBOO_LAYOUTS[rank];
    return canes.map(([x, y, color = 'green', angle, own = length]) => cane(x, y, own, width, PIGMENT[color], angle)).join('');
  }
  if (tile === 31) return whiteFrame();
  return glyph(HONOR_FACES[tile - 27], tile === 32 ? green : tile === 33 ? red : ink, -35, -37, 70, 74);
}

/* ---------- flowers: sample sheets only, drawn in tile coordinates ---------- */

export const FLOWER_FACES = ['春', '夏', '秋', '冬', '梅', '蘭', '菊', '竹'];

function flowerArt(t, name) {
  if (name === '梅') {
    const blossom = (x, y, size) => `<g transform="translate(${x} ${y}) scale(${size})" fill="${t.blossom}" stroke="${t.red}" stroke-width="2">${[0, 72, 144, 216, 288].map(angle => `<ellipse cx="0" cy="-8" rx="5" ry="7" transform="rotate(${angle})"/>`).join('')}<circle r="3" fill="#d0a34c" stroke="none"/></g>`;
    return path('M28 104Q48 79 46 45M40 83L68 62M37 88L24 69', t.branch, 2.3) + blossom(45, 49, 1) + blossom(66, 68, .85) + blossom(25, 72, .7) + path('M38 98Q56 85 65 88Q51 101 38 98', t.green, 1.7);
  }
  if (name === '蘭') {
    return path('M41 105Q35 80 29 63Q53 76 48 105M47 105Q70 72 76 83Q63 101 47 105M43 103Q45 78 55 61', t.green, 2.2) + `<g transform="translate(55 54)" fill="none" stroke="${t.orchid}" stroke-width="2.1"><path d="M0 0Q-20-21-22-8Q-20 1 0 0Q-6-26 5-24Q16-17 0 0Q27-16 28-3Q19 8 0 0Q18 20 6 21Q-4 16 0 0Q-22 20-23 8Q-17 0 0 0Z"/><path d="M-5 1Q1-7 7 2L1 9Z" fill="#e9be67" stroke="#c79840" stroke-width="1.4"/></g>`;
  }
  if (name === '春') return path('M47 108Q50 80 46 42 M47 77Q23 80 23 56Q46 53 47 77 M48 63Q69 65 74 42Q50 40 48 63 M46 96Q65 96 75 78Q54 76 46 96', t.green, 2.4);
  if (name === '夏') {
    return path('M48 105V77 M48 80Q23 77 19 55Q33 54 48 70Q39 49 48 37Q60 49 48 70Q63 53 78 55Q74 77 48 80Z', t.red, 2.2)
      + path('M21 103Q39 86 78 100Q58 112 21 103Z M48 104L68 100', t.green, 2);
  }
  if (name === '秋') return path('M47 108L50 67 M50 91L25 77L32 69L18 56L38 59L39 41L50 53L64 34L65 58L82 53L74 70L81 76L50 91Z M50 88L50 58 M50 81L34 68 M50 76L67 64', t.red, 2.2);
  if (name === '冬') {
    return path('M42 108L54 47 M47 90L23 71 M49 80L75 62 M52 63L34 49', t.branch, 2.4)
      + [[23, 68], [73, 60], [35, 46], [55, 43]].map(([x, y]) => path(`M${x - 12} ${y + 6}L${x} ${y - 7}L${x + 12} ${y + 6} M${x - 11} ${y + 1}L${x + 11} ${y + 1} M${x} ${y - 7}V${y + 8}`, t.green, 1.8)).join('');
  }
  if (name === '菊') {
    return path('M46 107L50 67 M48 91Q24 76 23 89Q30 101 46 99 M47 101Q65 80 76 88Q68 102 47 101', t.green, 2)
      + `<g transform="translate(50 56)" fill="none" stroke="${t.red}" stroke-width="1.7">${Array.from({ length: 12 }, (_, i) => `<ellipse cx="0" cy="-12" rx="4" ry="13" transform="rotate(${i * 30})"/>`).join('')}<circle r="6" fill="#e9be67"/></g>`;
  }
  return cane(42, 76, 62, 11, t.green) + cane(64, 82, 46, 11, t.green)
    + path('M42 67Q22 40 20 58Q26 70 42 67 M43 53Q57 32 66 39Q59 54 43 53 M64 85Q77 61 82 69Q81 85 64 85 M41 94Q24 78 20 86Q27 99 41 94', t.green, 2);
}

function flower(t, name) {
  const color = name === '蘭' ? t.orchid : ['夏', '秋', '梅', '菊'].includes(name) ? t.red : t.green;
  const number = FLOWER_FACES.indexOf(name) % 4 + 1;
  const art = flowerArt(t, name);
  return glyph(name, color, 12, 8, 20, 20) + `<text x="78" y="24" text-anchor="middle" fill="${color}" font-family="Georgia, serif" font-size="16">${number}</text>`
    + `<g class="tile-lip" transform="translate(.9 1.4)">${art}</g>${art}`;
}

/* ---------- bodies ---------- */

const DEPTH = 19; // how much of a lying tile's near side is in view

// A tile lying on the table: its upper face, then the two layers of its side.
function slab(w, h, face, edge, upper, lower, shine, light) {
  const top = h - DEPTH;
  return `<rect width="${w}" height="${h}" rx="11" fill="${lower}"/><rect y="${top}" width="${w}" height="${DEPTH}" rx="11" fill="url(#tile-foot-shade)"/>`
    + `<rect width="${w}" height="${top + 9}" rx="11" fill="${upper}"/>`
    + `<rect x=".6" y=".6" width="${w - 1.2}" height="${top - .6}" rx="10.5" fill="${face}" stroke="${edge}" stroke-width="1.2"/>`
    + `<rect x="1.2" y="1.2" width="${w - 2.4}" height="${top - 1.8}" rx="10" fill="url(#tile-${light})"/>`
    + path(`M3.2 ${top - 14}V13Q3.2 3.2 13 3.2H${w - 14}`, shine, 1.7);
}

// A tile standing up, seen from slightly above: its two-layer top, then a front.
function upright(near, far, edge, shine, light) {
  return `<rect width="96" height="60" rx="11" fill="${far}"/><rect width="96" height="60" rx="11" fill="url(#tile-top-light)"/>`
    + `<rect y="8" width="96" height="60" rx="10" fill="${near}"/><rect y="8" width="96" height="60" rx="10" fill="${shine}" opacity=".55"/>`
    + `<rect x=".6" y="14.6" width="94.8" height="116.8" rx="10" fill="${near}" stroke="${edge}" stroke-width="1.2"/>`
    + `<rect x="1.2" y="15.2" width="93.6" height="115.6" rx="9.5" fill="url(#tile-${light})"/>`
    + path('M3.4 118V26Q3.4 17.4 13 17.4H82', shine, 1.7);
}

// One tile of a side seat's hand: its two-layer top, then its back leaning into
// view. The next tile stands `step` further down and covers the rest, so only the
// last one shows its near side. style.css repeats these numbers for .seat-hand.
const EDGE = Object.freeze({ width: 90, height: 98, step: 62 });

function standing() {
  const { face, edge, side, back, backEdge, backHi } = PIGMENT;
  const { width: w, height: h, step } = EDGE;
  const bone = 36, top = 52, lean = w - top, drop = h - step, r = 3;
  // Drawn `r` smaller, then outlined in its own colour: that rounds every corner.
  const shape = (points, fill) => `<path d="M${points.map(point => point.join(' ')).join('L')}Z" fill="${fill}" stroke="${fill}" stroke-width="${2 * r}" stroke-linejoin="round"/>`;
  const line = (d, color, width) => `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" stroke-linecap="round"/>`;
  return shape([[r, step - 8], [bone, step - 8], [bone + lean, h - r], [lean + r, h - r]], side)
    + shape([[bone + r, step - 8], [top, step - 8], [w - r, h - r - 2], [bone + lean, h - r]], backEdge)
    + shape([[top - r, r + 1], [w - r, drop + r + 1], [w - r, h - r - 3], [top - r, step - r]], back)
    + `<path d="M${top} 0L${w} ${drop}V${h}L${top} ${step}Z" fill="url(#tile-back-lean)"/>`
    + line(`M${top + 1} ${step - 1}L${w - 1.5} ${h - 4}`, backEdge, 2)
    + shape([[r, r], [top - r, r], [top - r, step - r], [r, step - r]], backHi)
    + shape([[r, r], [bone - r, r], [bone - r, step - r], [r, step - r]], face)
    + line(`M${bone} 1.5V${step - 1.5}`, backEdge, 1)
    + line(`M4 ${step - .8}H${bone - 2}`, edge, 1.8) + line(`M${bone + 1} ${step - .8}H${top - 2}`, backEdge, 1.8);
}

const GRADIENTS = `
  <linearGradient id="tile-sheen" x1="0" y1="0" x2=".3" y2="1"><stop stop-color="#fff" stop-opacity=".7"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#2b2a33" stop-opacity=".07"/></linearGradient>
  <linearGradient id="tile-lacquer" x1="0" y1="0" x2=".3" y2="1"><stop stop-color="#fff" stop-opacity=".16"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".16"/></linearGradient>
  <linearGradient id="tile-back-lean" x1="0" y1="0" x2="1" y2=".25"><stop stop-color="#fff" stop-opacity=".1"/><stop offset=".45" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".22"/></linearGradient>
  <linearGradient id="tile-foot-shade" x1="0" y1="0" x2="0" y2="1"><stop offset=".5" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".3"/></linearGradient>
  <linearGradient id="tile-top-light" x1="0" y1="0" x2="0" y2="1"><stop stop-color="#fff" stop-opacity=".32"/><stop offset=".14" stop-color="#fff" stop-opacity="0"/></linearGradient>`;

// Theme D prints its little sparrow on every back.
function crest(x, y) {
  return variants('', `<path d="M9 2Q21 0 20 11L25 14L20 16Q22 25 11 25Q1 25 1 17Q0 10 6 8Q4 4 9 2ZM5 22L1 29L11 25Z" fill="#fff0f6" opacity=".85" transform="translate(${x} ${y}) scale(1.6) translate(-12 -14)"/>`);
}

function bodies() {
  const { face, edge, side, back, backEdge, backHi } = PIGMENT;
  return {
    'face-flat': slab(96, 132, face, edge, side, back, '#fff', 'sheen'),
    'face-flat-wide': slab(132, 96, face, edge, side, back, '#fff', 'sheen'),
    'face-upright': upright(face, back, edge, '#fff', 'sheen'),
    'back-flat': slab(96, 132, back, backEdge, backEdge, face, backHi, 'lacquer') + crest(48, 57),
    'back-flat-wide': slab(132, 96, back, backEdge, backEdge, face, backHi, 'lacquer') + crest(66, 39),
    'back-upright': upright(back, face, backEdge, backHi, 'lacquer') + crest(48, 73),
    'back-edge': standing(),
  };
}

const NS = 'xmlns="http://www.w3.org/2000/svg"';

function svgNode(markup) {
  const template = document.createElement('template');
  template.innerHTML = markup.trim();
  return template.content.firstElementChild;
}

// Rendered but zero-sized: gradients inside a display:none tree do not paint.
let spriteReady = false;
function ensureSprite() {
  if (spriteReady) return;
  spriteReady = true;
  const group = (id, art) => `<g id="tile-${id}">${art}</g>`;
  document.body.prepend(svgNode(`<svg ${NS} class="tile-sprite" width="0" height="0" aria-hidden="true" focusable="false" style="position:absolute"><defs>${GRADIENTS}
    ${Object.entries(bodies()).map(([id, art]) => group(id, art)).join('')}
    ${Array.from({ length: 34 }, (_, tile) => group(`art-${tile}`, faceArt(tile))).join('')}
  </defs></svg>`));
}

function frame(w, h, kind, content) {
  ensureSprite();
  return svgNode(`<svg ${NS} viewBox="0 0 ${w} ${h}" class="tile-art tile-${kind}-art" aria-hidden="true" focusable="false">${content}</svg>`);
}

// `stance`: 'flat' on the table, or 'upright' in a hand.
// `turn`: clockwise quarter turns of the artwork. The body never turns, so light
// and thickness stay the same for all four seats.
export function tileFaceSvg(tile, { stance = 'flat', turn = 0 } = {}) {
  if (!Number.isInteger(tile) || tile < 0 || tile > 33) throw new RangeError('Tile index must be 0–33');
  const wide = turn % 180 !== 0;
  const upright = stance === 'upright';
  const [w, h] = wide ? [132, 96] : [96, 132];
  const y = upright ? 73 : (h - DEPTH) / 2 + .3;
  const scale = wide ? '.87 .98' : upright ? '1.03' : '1';
  const art = (dx, dy, lip) => `<use href="#tile-art-${tile}"${lip} transform="translate(${w / 2 + dx} ${round(y + dy)}) rotate(${turn}) scale(${scale})"/>`;
  // A pale lip under the pigment makes the artwork look carved into the face.
  return frame(w, h, 'face', `<use href="#tile-face-${upright ? 'upright' : wide ? 'flat-wide' : 'flat'}"/>${art(.9, 1.4, ' class="tile-lip"')}${art(0, 0, '')}`);
}

export function flowerFaceSvg(name) {
  if (!FLOWER_FACES.includes(name)) throw new RangeError('Unknown flower');
  return frame(96, 132, 'face', `<use href="#tile-face-flat"/>${flower(PIGMENT, name)}`);
}

// 'upright' is a hand seen from behind, 'left' and 'right' stand in the side
// seats' hands, and 'flat' or 'flat-wide' lie face down.
export function tileBackSvg(view = 'upright') {
  if (view === 'left' || view === 'right') {
    const mirror = view === 'right' ? ` transform="matrix(-1 0 0 1 ${EDGE.width} 0)"` : '';
    return frame(EDGE.width, EDGE.height, 'back', `<use href="#tile-back-edge"${mirror}/>`);
  }
  return view === 'flat-wide' ? frame(132, 96, 'back', '<use href="#tile-back-flat-wide"/>')
    : frame(96, 132, 'back', `<use href="#tile-back-${view}"/>`);
}
