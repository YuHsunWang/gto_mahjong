// Landscape four-seat table. Each seat keeps its hand along its own edge with its
// exposed sets at its own right hand, and the rivers surround the centre card.
// Every tile that is not in the viewer's hand has the same size.

import { tileBackEl, tileEl, countsToTiles, faceText } from './tiles.js';

const WINDS = ['東', '南', '西', '北'];
const SEAT_ROLES = { bottom: '自家', right: '下家', top: '對家', left: '上家' };
const SEAT_POSITIONS = ['bottom', 'right', 'top', 'left']; // turn order from the viewer
const SEAT_TURNS = { bottom: 0, right: 270, top: 180, left: 90 }; // clockwise degrees
const RIVER_ROW = 6;

function seatPosition(seat, viewerSeat) {
  return SEAT_POSITIONS[(seat - viewerSeat + 4) % 4] || 'bottom';
}

// The server lists opponents by seat number, which is not their order around the
// table unless the viewer sits in seat 0.
function opponentsBySide(position) {
  return Object.fromEntries((position.opponents || []).map((opponent) => (
    [seatPosition(opponent.seat, position.seat), opponent])));
}

export function seatRole(seat, viewerSeat) {
  return SEAT_ROLES[seatPosition(seat, viewerSeat)];
}

// The first discard lies nearest the centre at its owner's left hand, and every
// further row lies closer to the owner. Returns the cell as [row, column].
function riverCell(position, index, total) {
  const line = Math.floor(index / RIVER_ROW) + 1;
  const back = Math.ceil(total / RIVER_ROW) + 1 - line;
  const place = index % RIVER_ROW + 1;
  const mirrored = RIVER_ROW + 1 - place;
  return { bottom: [line, place], top: [back, mirrored], left: [place, back], right: [mirrored, line] }[position];
}

function riverEl(river = [], {
  position = 'bottom', highlightLast = false, newFrom = Infinity, lastClasses = [],
} = {}) {
  const el = document.createElement('div');
  el.className = `river river--${position}`;
  el.setAttribute('aria-label', `${SEAT_ROLES[position]}牌河`);
  river.forEach((entry, index) => {
    const classes = entry.origin ? [entry.origin] : [];
    const isNew = index >= newFrom;
    if (isNew) classes.push('replay-new');
    if (index === river.length - 1) classes.push(...lastClasses, ...(highlightLast ? ['cut', 'landed'] : []));
    const tile = tileEl(entry.tile, { size: 'sm', classes, turn: SEAT_TURNS[position] });
    const [row, column] = riverCell(position, index, river.length);
    tile.style.gridRow = String(row);
    tile.style.gridColumn = String(column);
    // Rows touch, so each nearer tile covers the side of the tile behind it.
    tile.style.zIndex = String(row);
    const ordinal = index + 1;
    tile.dataset.discardNumber = String(ordinal);
    tile.setAttribute('aria-label', `${isNew ? '新增，' : ''}第${ordinal}張棄牌，${faceText(entry.tile)}`);
    el.append(tile);
  });
  return el;
}

function meldName(tiles, detail) {
  if (tiles.length < 4) return tiles.every((tile) => tile === tiles[0]) ? '碰' : '吃';
  return detail?.concealed ? '暗槓' : detail?.kong_type === 'added' ? '加槓' : '明槓';
}

// `position` is the edge the set lies along. It can differ from the owner's seat:
// the result screen shows every winner's hand along the bottom.
function meldGroupEl(tiles, detail, { ownerSeat, viewerSeat, position, className }) {
  const group = document.createElement('div');
  group.className = className;
  group.setAttribute('role', 'group');
  const source = detail?.called_from_seat;
  const knownSource = Number.isInteger(source) && source !== ownerSeat;
  let name = meldName(tiles, detail);
  if (knownSource && Number.isInteger(detail.called_from_discard_number)) {
    name += `，取自${seatRole(source, viewerSeat)}第${detail.called_from_discard_number}張棄牌`;
  }
  group.title = name;
  group.setAttribute('aria-label', name);

  // The tile lying sideways tells who discarded it. In the owner's view:
  // upstream = left, opposite = middle, downstream = right.
  const isKong = tiles.length === 4;
  const added = isKong && detail?.kong_type === 'added' && knownSource;
  const concealed = isKong && detail?.concealed;
  const delta = (source - ownerSeat + 4) % 4;
  const calledSlot = knownSource && !concealed ? ({3: 0, 2: 1, 1: added ? 2 : tiles.length - 1}[delta]) : -1;
  const ordered = [...tiles];
  if (calledSlot >= 0) {
    const calledIndex = ordered.indexOf(detail.called_tile ?? detail.tile);
    if (calledIndex >= 0) ordered.splice(calledIndex, 1);
    ordered.splice(calledSlot, 0, detail.called_tile ?? detail.tile);
  }
  if (added) ordered.pop();
  group.dataset.kongType = isKong ? (detail?.kong_type || (concealed ? 'concealed' : 'open')) : '';
  const slots = ordered.map((tile, index) => {
    const slot = document.createElement('span');
    const called = index === calledSlot;
    slot.className = `meld-slot${called ? ' meld-slot--called' : ''}${called && added ? ' meld-slot--stacked' : ''}`;
    const faceDown = concealed && (ownerSeat !== viewerSeat || index === 0 || index === ordered.length - 1);
    const turn = (SEAT_TURNS[position] + (called ? 90 : 0)) % 360;
    slot.append(faceDown ? tileBackEl({view: turn % 180 ? 'flat-wide' : 'flat'}) : tileEl(tile, {size: 'sm', turn}));
    if (called && added) {
      // The fourth tile lies beside the called one, on the side of the table's centre.
      const fourth = tileEl(tile, {size: 'sm', classes: ['added-kong-tile'], turn});
      if (position === 'bottom' || position === 'right') slot.prepend(fourth);
      else slot.append(fourth);
    }
    return slot;
  });
  // Screen order: these two seats have their left hand on our right or at our bottom.
  if (position === 'top' || position === 'right') slots.reverse();
  group.append(...slots);
  return group;
}

// Quiz and trainer keep legacy danger triplets for open kongs only (an opponent's
// concealed kong has no triplet and a null tile, #128); the additive kong list
// supplies display metadata. Attack/defense already includes four-tile kong details.
function exposedSets(opponent) {
  const melds = opponent.melds || [];
  const details = opponent.meld_details || [];
  const kongs = opponent.kong_details || [];
  const sets = melds.map((meld, index) => ({ tiles: details[index]?.tiles || meld, detail: details[index] || null }));
  if (!kongs.length || details.some((detail) => detail.kind === 'kong')) return sets;
  const keep = melds.length - kongs.filter((kong) => !kong.concealed).length;
  return sets.slice(0, keep).concat(kongs.map((detail) => ({ tiles: Array(4).fill(detail.tile), detail })));
}

function opponentSeatEl(position, opponent, viewerSeat) {
  const section = document.createElement('section');
  section.className = `seat-band seat--${position}`;
  section.setAttribute('aria-label', `${SEAT_ROLES[position]}區域`);
  if (!opponent) return section;
  section.dataset.seat = String(opponent.seat);
  const hand = document.createElement('div');
  hand.className = 'concealed-hand';
  const count = opponent.hand_count || 0;
  hand.setAttribute('role', 'group');
  hand.setAttribute('aria-label', `${count}張覆蓋牌`);
  for (let index = 0; index < count; index += 1) {
    hand.append(tileBackEl({ view: position === 'top' ? 'upright' : position }));
  }
  section.append(hand);
  const sets = exposedSets(opponent);
  if (sets.length) {
    const melds = document.createElement('div');
    melds.className = 'seat-melds';
    melds.append(...sets.map(({ tiles, detail }) => meldGroupEl(tiles, detail, {
      ownerSeat: opponent.seat, viewerSeat, position, className: 'seat-meld',
    })));
    section.append(melds);
  }
  return section;
}

// The table's only label: each seat's wind on its own side, who deals, who has
// declared, the turn and the tiles left to draw.
function centerBox(position) {
  const box = document.createElement('div');
  box.className = 'center-box';
  const { right, top, left } = opponentsBySide(position);
  const own = {
    seat: position.seat, declared: position.migi_declared,
    is_dealer: position.is_dealer, dealer_streak: position.dealer_streak,
  };
  Object.entries({ top, left, right, bottom: own }).forEach(([side, seat]) => {
    if (!seat) return;
    const label = document.createElement('div');
    label.className = `seat-wind seat-wind--${side}${seat.is_dealer ? ' seat-wind--dealer' : ''}`;
    const wind = document.createElement('b');
    wind.textContent = WINDS[seat.seat] ?? '—';
    label.append(wind);
    const spoken = [SEAT_ROLES[side], `${wind.textContent}家`];
    if (seat.is_dealer) {
      const dealer = document.createElement('span');
      dealer.className = 'dealer-chip';
      dealer.textContent = seat.dealer_streak ? `莊 連${seat.dealer_streak}` : '莊';
      label.append(dealer);
      spoken.push('莊家', ...(seat.dealer_streak ? [`連${seat.dealer_streak}`] : []));
    }
    if (seat.declared) {
      const declared = document.createElement('span');
      declared.className = 'declared';
      declared.textContent = '聽';
      label.append(declared);
      spoken.push('報聽');
    }
    label.setAttribute('role', 'img');
    label.setAttribute('aria-label', spoken.join('，'));
    box.append(label);
  });
  const stats = document.createElement('div');
  stats.className = 'center-stats';
  [['第', position.turn, '巡'], ['剩', position.wall_remaining, '張']].forEach(([before, value, after]) => {
    const line = document.createElement('span');
    const strong = document.createElement('strong');
    strong.textContent = Number.isFinite(value) ? String(value) : '—';
    line.append(`${before} `, strong, ` ${after}`);
    stats.append(line);
  });
  box.append(stats);
  return box;
}

function coreEl(position, { offeredFrom = null, offeredTileChosen = false, ownRiverHighlight = false, newRiverFrom = null }) {
  const { right, top, left } = opponentsBySide(position);
  const core = document.createElement('div');
  core.className = 'table-core';
  const river = (side, opponent) => riverEl(opponent?.river, {
    position: side,
    newFrom: newRiverFrom?.get(opponent?.seat),
    // A discard waiting for an answer is always the last one in its river.
    lastClasses: opponent && opponent.seat === offeredFrom ? ['offered', ...(offeredTileChosen ? ['cut'] : [])] : [],
  });
  core.append(
    river('top', top),
    river('left', left),
    centerBox(position),
    river('right', right),
    riverEl(position.own_river, { position: 'bottom', highlightLast: ownRiverHighlight }),
  );
  return core;
}

function ownSeatEl(position, handOptions) {
  const section = document.createElement('section');
  section.className = 'seat-band seat--bottom';
  section.dataset.seat = String(position.seat);
  section.setAttribute('aria-label', '自家手牌區域');
  section.append(handEl(position.hand, {
    drawnTile: position.drawn_tile,
    melds: position.own_melds,
    meldDetails: position.own_meld_details,
    kongDetails: position.own_kong_details,
    ownerSeat: position.seat,
    viewerSeat: position.seat,
    ...handOptions,
    embedded: true,
  }));
  return section;
}

// How many tile widths the tallest columns need: a side seat's hand with its sets,
// and the facing hand with both rivers and the card. style.css divides the height it
// has by these, so a crowded table shrinks as a whole and nothing overlaps.
function seatUnits(seat) {
  const count = (name) => seat.querySelectorAll(name).length;
  const backs = seat.querySelector('.concealed-hand')?.children.length || 0;
  return .4 + .65 * backs + .81 * count('.meld-slot') + .38 * count('.meld-slot--called') + .45 * count('.seat-meld');
}

function coreUnits(...rivers) {
  const rows = rivers.map((river) => Math.max(2, Math.ceil((river?.length || 0) / RIVER_ROW)));
  return 6.9 + 1.18 * (rows[0] + rows[1]);
}

// handOptions configures the live hand embedded in the bottom band. offeredFrom is
// the seat whose last discard may be claimed.
export function feltEl(position, {
  offeredFrom = null,
  offeredTileChosen = false,
  ownRiverHighlight = false,
  newRiverFrom = null,
  handOptions = {},
} = {}) {
  const scroll = document.createElement('div');
  scroll.className = 'table-scroll';
  scroll.setAttribute('role', 'region');
  scroll.setAttribute('aria-label', '四人麻將牌桌');
  scroll.tabIndex = 0;

  const felt = document.createElement('div');
  // Score badges need headroom above the hand; see .felt--scored.
  const scored = Object.keys(handOptions.marks?.scores || {}).length > 0;
  felt.className = `felt${scored ? ' felt--scored' : ''}`;
  const { right, top, left } = opponentsBySide(position);
  const sides = [opponentSeatEl('left', left, position.seat), opponentSeatEl('right', right, position.seat)];
  const units = { side: Math.max(...sides.map(seatUnits)), core: coreUnits(top?.river, position.own_river) };
  felt.setAttribute('style', `--side-units: ${units.side.toFixed(2)}; --core-units: ${units.core.toFixed(2)}`);
  felt.append(
    opponentSeatEl('top', top, position.seat),
    ...sides,
    coreEl(position, { offeredFrom, offeredTileChosen, ownRiverHighlight, newRiverFrom }),
    ownSeatEl(position, handOptions),
  );
  scroll.append(felt);
  return scroll;
}

// The live or standalone hand. marks supports cut, modelLeader, an array of
// indistinguishable tile indices, and scores ({ tile: { text, band, mine } });
// only one physical copy gets each marker.
export function handEl(handCounts, {
  drawnTile = null,
  onDiscard = null,
  marks = {},
  melds = [],
  meldDetails = [],
  kongDetails = [],
  ownerSeat = null,
  viewerSeat = ownerSeat,
  embedded = false,
} = {}) {
  const row = document.createElement('div');
  row.className = `handrow${embedded ? ' table-hand' : ''}`;
  const counts = [...handCounts];
  const hasDrawnTile = Number.isInteger(drawnTile) && counts[drawnTile] > 0;
  if (hasDrawnTile) counts[drawnTile] -= 1;
  const tiles = countsToTiles(counts);
  if (hasDrawnTile) tiles.push('gap', drawnTile);

  let lifted = null;
  let cutMarked = false;
  let leaderMarked = false;
  const indistinguishable = new Set(marks.indistinguishable || []);
  const indistinguishableMarked = new Set();
  const scores = marks.scores || {};
  const scored = new Set();
  const oneTap = localStorage.getItem('mj-onetap') === '1';

  tiles.forEach((tile, index) => {
    if (tile === 'gap') {
      const gap = document.createElement('div');
      gap.className = 'gap';
      gap.setAttribute('aria-hidden', 'true');
      row.append(gap);
      return;
    }
    const classes = [];
    const isDrawnSlot = hasDrawnTile && index === tiles.length - 1;
    if (isDrawnSlot) classes.push('drawn');
    if (marks.cut === tile && !cutMarked) {
      classes.push('cut');
      cutMarked = true;
    }
    if (marks.modelLeader === tile && !leaderMarked && marks.modelLeader !== null && marks.modelLeader !== undefined) {
      classes.push('model-leader-mark');
      leaderMarked = true;
    }
    if (indistinguishable.has(tile) && !indistinguishableMarked.has(tile)) {
      classes.push('indistinguishable-mark');
      indistinguishableMarked.add(tile);
    }
    const el = tileEl(tile, { size: 'lg', classes, as: onDiscard ? 'button' : 'div' });
    el.dataset.tile = String(tile);
    const score = scores[tile];
    if (score && !scored.has(tile)) {
      scored.add(tile);
      row.classList.add('has-scores');
      const badge = document.createElement('span');
      badge.className = `tile-score ${score.band}`;
      badge.textContent = score.text;
      el.append(badge);
      if (score.mine) {
        const mine = document.createElement('span');
        mine.className = 'tile-mine';
        mine.textContent = '我';
        el.append(mine);
      }
      el.setAttribute('aria-label', `${faceText(tile)} ${score.text}${score.mine ? ' 我' : ''}`);
    }
    if (onDiscard) {
      el.addEventListener('click', () => {
        if (oneTap || lifted === el) {
          onDiscard(tile);
          return;
        }
        if (lifted) lifted.classList.remove('lifted');
        lifted = el;
        el.classList.add('lifted');
      });
    }
    row.append(el);
  });

  if (melds.length || kongDetails.length) {
    const rack = document.createElement('div');
    rack.className = 'hand-melds';
    const seat = { ownerSeat, viewerSeat, position: 'bottom' };
    melds.forEach((meld, index) => {
      const detail = meldDetails[index] || null;
      rack.append(meldGroupEl(detail?.tiles || meld, detail, { ...seat, className: 'hand-meld' }));
    });
    kongDetails.forEach((detail) => {
      rack.append(meldGroupEl(Array(4).fill(detail.tile), detail, { ...seat, className: 'hand-meld hand-kong' }));
    });
    row.append(rack);
  }
  return row;
}

export function discardHint() {
  return localStorage.getItem('mj-onetap') === '1' ? '點一張牌打出' : '點一張牌，再點一次打出';
}

// `content` is text, or a list mixing text with drawn tiles.
export function computingEl(content) {
  const el = document.createElement('div');
  el.className = 'computing';
  const spinner = document.createElement('div');
  spinner.className = 'spin';
  const label = document.createElement('span');
  label.append(...[content].flat());
  el.append(spinner, label);
  return el;
}
