// Landscape four-seat table built as non-overlapping concentric CSS-grid bands.

import { tileBackEl, tileEl, countsToTiles, faceText } from './tiles.js';

const WINDS = ['東', '南', '西', '北'];
const SEAT_ROLES = { top: '對家', right: '下家', left: '上家' };
const phoneLayout = matchMedia('(max-width: 700px), screen and (max-width: 1000px) and (max-height: 560px) and (orientation: landscape)');

phoneLayout.addEventListener('change', () => {
  for (const identity of document.querySelectorAll('.seat-identity--opponent')) {
    if (phoneLayout.matches) identity.tabIndex = 0;
    else identity.removeAttribute('tabindex');
    identity.classList.remove('seat-identity--pressed');
  }
});

function riverEl(river = [], { position = 'bottom', highlightLast = false, newFrom = Infinity } = {}) {
  const el = document.createElement('div');
  el.className = `river river--${position}`;
  el.setAttribute('aria-label', `${position === 'bottom' ? '自家' : SEAT_ROLES[position]}牌河`);
  river.forEach((entry, index) => {
    const classes = entry.origin ? [entry.origin] : [];
    const isNew = index >= newFrom;
    if (isNew) classes.push('replay-new');
    if (highlightLast && index === river.length - 1) classes.push('cut', 'landed');
    const tile = tileEl(entry.tile, { size: 'sm', classes });
    const ordinal = index + 1;
    tile.dataset.discardNumber = String(ordinal);
    tile.setAttribute('aria-label', `${isNew ? '新增，' : ''}第${ordinal}張棄牌，${faceText(entry.tile)}`);
    el.append(tile);
  });
  return el;
}

function seatPoint(seat, viewerSeat) {
  const points = [[0, 1], [1, 0], [0, -1], [-1, 0]];
  return points[(seat - viewerSeat + 4) % 4];
}

function provenanceArrow(ownerSeat, sourceSeat, viewerSeat) {
  const [ownerX, ownerY] = seatPoint(ownerSeat, viewerSeat);
  const [sourceX, sourceY] = seatPoint(sourceSeat, viewerSeat);
  const direction = `${Math.sign(sourceX - ownerX)},${Math.sign(sourceY - ownerY)}`;
  return {
    '-1,-1': '↖', '0,-1': '↑', '1,-1': '↗',
    '-1,0': '←', '1,0': '→',
    '-1,1': '↙', '0,1': '↓', '1,1': '↘',
  }[direction] || '•';
}

function provenanceEl(detail, ownerSeat, viewerSeat) {
  if (!detail || !Number.isInteger(detail.called_from_seat) || !Number.isInteger(detail.called_from_discard_number)) return null;
  const sourceSeat = detail.called_from_seat;
  const number = detail.called_from_discard_number;
  const accessible = `${WINDS[sourceSeat]}家第${number}張棄牌所鳴`;
  const label = document.createElement('span');
  label.className = 'meld-provenance';
  label.setAttribute('aria-label', accessible);
  label.title = accessible;
  const arrow = document.createElement('span');
  arrow.setAttribute('aria-hidden', 'true');
  arrow.textContent = provenanceArrow(ownerSeat, sourceSeat, viewerSeat);
  label.append(arrow, document.createTextNode(` ${number}`));
  return label;
}

function meldGroupEl(tiles, detail, ownerSeat, viewerSeat, className) {
  const group = document.createElement('div');
  group.className = className;
  const provenance = provenanceEl(detail, ownerSeat, viewerSeat);
  if (provenance) group.append(provenance);
  const source = detail?.called_from_seat;
  const knownSource = Number.isInteger(source) && source !== ownerSeat;
  const delta = knownSource ? (source - ownerSeat + 4) % 4 : null;
  // In the owner's view: upstream = left, opposite = middle, downstream = right.
  const isKong = tiles.length === 4;
  const added = isKong && detail?.kong_type === 'added' && knownSource;
  const concealed = isKong && detail?.concealed;
  const calledSlot = knownSource && !concealed ? ({3: 0, 2: 1, 1: added ? 2 : tiles.length - 1}[delta]) : -1;
  const ordered = [...tiles];
  if (calledSlot >= 0) {
    const calledIndex = ordered.indexOf(detail.called_tile ?? detail.tile);
    if (calledIndex >= 0) ordered.splice(calledIndex, 1);
    ordered.splice(calledSlot, 0, detail.called_tile ?? detail.tile);
  }
  if (added) ordered.pop();
  group.dataset.kongType = isKong ? (detail?.kong_type || (concealed ? 'concealed' : 'open')) : '';
  ordered.forEach((tile, index) => {
    const slot = document.createElement('span');
    const called = index === calledSlot;
    slot.className = `meld-slot${called ? ' meld-slot--called' : ''}${called && added ? ' meld-slot--stacked' : ''}`;
    const faceDown = concealed && (ownerSeat !== viewerSeat || index === 0 || index === ordered.length - 1);
    slot.append(faceDown ? tileBackEl({size: 'sm'}) : tileEl(tile, {size: 'sm'}));
    if (called && added) slot.append(tileEl(tile, {size: 'sm', classes: ['added-kong-tile']}));
    group.append(slot);
  });
  return group;
}

function meldsEl(melds = [], details = [], ownerSeat, viewerSeat) {
  const el = document.createElement('div');
  el.className = 'seat-melds';
  melds.forEach((meld, index) => {
    const detail = details[index] || null;
    el.append(meldGroupEl(detail?.tiles || meld, detail, ownerSeat, viewerSeat, 'seat-meld'));
  });
  return el;
}

function identityEl(seat, {
  role = '', declared = false, isDealer = false, streak = 0, you = false,
  handCount = null, exposedTileCount = 0, score = null,
} = {}) {
  const identity = document.createElement('div');
  identity.className = 'seat-identity';
  const wind = document.createElement('b');
  wind.textContent = WINDS[seat] ?? '—';
  identity.append(wind);
  if (you || role) identity.append(document.createTextNode(` ${you ? '你' : role}`));
  if (isDealer) {
    const dealer = document.createElement('span');
    dealer.className = 'dealer-chip';
    dealer.textContent = streak ? `莊 · 連${streak}` : '莊';
    identity.append(dealer);
  }
  const details = you ? identity : document.createElement('span');
  if (Number.isInteger(handCount)) {
    const count = document.createElement('span');
    count.textContent = `暗手 ${handCount}`;
    details.append(count);
  }
  if (exposedTileCount) {
    const count = document.createElement('span');
    count.textContent = `明牌 ${exposedTileCount} 張`;
    details.append(count);
  }
  const lamp = declared ? document.createElement('span') : null;
  if (lamp) {
    lamp.className = 'declared';
    lamp.textContent = '報聽';
    identity.append(lamp);
  }
  if (Number.isFinite(score)) {
    const scoreEl = document.createElement('span');
    scoreEl.className = 'seat-score';
    scoreEl.textContent = `分數 ${score}`;
    details.append(scoreEl);
  }
  if (!you && details.hasChildNodes()) {
    details.className = 'seat-details';
    identity.insertBefore(details, lamp);
    identity.classList.add('seat-identity--opponent');
    if (phoneLayout.matches) identity.tabIndex = 0;
    const labels = [...identity.childNodes].flatMap(node => node === details ? [...details.children] : [node]);
    identity.setAttribute('role', 'group');
    identity.setAttribute('aria-label', labels.map(node => node.textContent.trim()).join('，'));
    identity.addEventListener('pointerdown', event => {
      if (!phoneLayout.matches || !event.isPrimary || event.button !== 0) return;
      event.preventDefault();
      // Let a finger sliding off the tag trigger pointerleave.
      // Touch gives implicit capture to the hit child (wind, chip, lamp), not identity.
      const { target } = event;
      if (target.hasPointerCapture?.(event.pointerId)) target.releasePointerCapture(event.pointerId);
      identity.classList.add('seat-identity--pressed');
    });
    for (const type of ['pointerup', 'pointercancel', 'pointerleave']) {
      identity.addEventListener(type, () => identity.classList.remove('seat-identity--pressed'));
    }
    identity.addEventListener('contextmenu', event => event.preventDefault());
  }
  return identity;
}

function concealedHandEl(count, orientation) {
  const hand = document.createElement('div');
  hand.className = `concealed-hand concealed-hand--${orientation}`;
  if (!Number.isInteger(count) || count < 0) {
    hand.classList.add('concealed-hand--unknown');
    hand.textContent = '暗手張數未提供';
    return hand;
  }
  hand.setAttribute('aria-label', `${count}張覆蓋牌`);
  for (let index = 0; index < count; index += 1) {
    hand.append(tileBackEl({ orientation, size: 'sm' }));
  }
  return hand;
}

function opponentSeatEl(positionName, opponent, viewerSeat, seatScores) {
  const section = document.createElement('section');
  section.className = `seat-band seat--${positionName}`;
  section.setAttribute('aria-label', `${SEAT_ROLES[positionName]}區域`);
  if (!opponent) {
    section.append(identityEl(0, { role: SEAT_ROLES[positionName] }));
    return section;
  }
  let melds = opponent.melds || [];
  let details = opponent.meld_details || [];
  const kongs = opponent.kong_details || [];
  // Quiz/trainer retain legacy danger triplets for open kongs only (an
  // opponent's concealed kong has no triplet and a null tile, #128); the
  // additive kong list supplies display metadata. Attack/defense already
  // includes four-tile kong details.
  if (kongs.length && !details.some(detail => detail.kind === 'kong')) {
    const keep = melds.length - kongs.filter(kong => !kong.concealed).length;
    melds = melds.slice(0, keep).concat(kongs.map(kong => Array(4).fill(kong.tile)));
    details = details.slice(0, keep).concat(kongs.map(kong => ({...kong, tiles: Array(4).fill(kong.tile)})));
  }
  const meldTileCount = (details.length ? details : melds)
    .reduce((sum, meld) => sum + (meld.tiles || meld).length, 0);
  section.dataset.seat = String(opponent.seat);
  section.append(identityEl(opponent.seat, {
    role: SEAT_ROLES[positionName],
    declared: opponent.declared,
    isDealer: opponent.is_dealer,
    streak: opponent.dealer_streak,
    handCount: opponent.hand_count,
    exposedTileCount: meldTileCount,
    score: seatScores?.[opponent.seat],
  }));
  const orientation = positionName === 'top' ? 'portrait' : 'landscape';
  section.append(concealedHandEl(opponent.hand_count, orientation));
  if (melds.length) {
    section.append(meldsEl(melds, details, opponent.seat, viewerSeat));
  }
  return section;
}

function wallStackEl(tileCount) {
  const stack = document.createElement('div');
  stack.className = `wall-stack${tileCount === 1 ? ' wall-stack--half' : ''}`;
  stack.dataset.tiles = String(tileCount);
  stack.setAttribute('aria-label', tileCount === 1 ? '一墩剩一張' : '一墩兩張');
  for (let index = 0; index < tileCount; index += 1) {
    const tile = document.createElement('span');
    tile.className = 'wall-tile';
    tile.setAttribute('aria-hidden', 'true');
    stack.append(tile);
  }
  return stack;
}

function remainingWallStacks(wallRemaining) {
  if (!Number.isInteger(wallRemaining) || wallRemaining < 0) return null;
  const stacks = [];
  for (let remaining = wallRemaining; remaining > 0; remaining -= 2) {
    stacks.push(Math.min(2, remaining));
  }
  const sides = [[], [], [], []];
  stacks.forEach((tileCount, index) => sides[index % sides.length].push(tileCount));
  return sides;
}

function wallBandEl(positionName, stacks) {
  const band = document.createElement('div');
  band.className = `wall-band wall-band--${positionName}`;
  if (stacks === null) {
    band.classList.add('wall-band--unknown');
    band.textContent = '牌牆資料未提供';
    return band;
  }
  const tiles = stacks.reduce((sum, count) => sum + count, 0);
  band.dataset.stackCount = String(stacks.length);
  band.dataset.tileCount = String(tiles);
  band.setAttribute('aria-hidden', 'true');
  stacks.forEach((tileCount) => band.append(wallStackEl(tileCount)));
  return band;
}

function centerBox(position, { offeredTile = null, offeredTileChosen = false, offeredLabel = '可鳴' } = {}) {
  const box = document.createElement('div');
  box.className = 'center-box';
  const stats = document.createElement('div');
  stats.className = 'center-stats';
  [
    [position.turn, '巡'],
    [position.wall_remaining, '餘牌'],
    [position.draws_remaining, '約摸'],
  ].forEach(([value, label]) => {
    const stat = document.createElement('span');
    const strong = document.createElement('strong');
    strong.textContent = Number.isFinite(value) ? String(value) : '—';
    const caption = document.createElement('small');
    caption.textContent = label;
    stat.append(strong, caption);
    stats.append(stat);
  });
  box.append(stats);
  if (position.dealer_streak) {
    const streak = document.createElement('div');
    streak.className = 'center-note';
    streak.textContent = `莊家連 ${position.dealer_streak} 拉 ${position.dealer_streak}`;
    box.append(streak);
  }
  if (offeredTile !== null) {
    const offered = document.createElement('div');
    offered.className = 'offered';
    const label = document.createElement('span');
    label.textContent = offeredLabel;
    offered.append(label, tileEl(offeredTile, { size: 'sm', classes: [offeredTileChosen ? 'cut' : 'drawn'] }));
    box.append(offered);
  }
  const noflower = document.createElement('div');
  noflower.className = 'noflower';
  noflower.textContent = '本桌無花牌';
  box.append(noflower);
  if (Number.isInteger(position.wall_remaining)) {
    const wallNote = document.createElement('div');
    wallNote.className = 'center-note';
    wallNote.textContent = '餘墩依總餘牌示意環繞';
    box.append(wallNote);
  }
  return box;
}

function coreEl(position, options) {
  const [right, top, left] = position.opponents || [];
  const core = document.createElement('div');
  core.className = 'table-core';
  core.append(
    riverEl(top?.river, { position: 'top', newFrom: options.newRiverFrom?.get(top?.seat) }),
    riverEl(left?.river, { position: 'left', newFrom: options.newRiverFrom?.get(left?.seat) }),
    centerBox(position, options),
    riverEl(right?.river, { position: 'right', newFrom: options.newRiverFrom?.get(right?.seat) }),
    riverEl(position.own_river, { position: 'bottom', highlightLast: options.ownRiverHighlight }),
  );
  return core;
}

function ownSeatEl(position, handOptions) {
  const section = document.createElement('section');
  section.className = 'seat-band seat--bottom';
  section.dataset.seat = String(position.seat);
  section.setAttribute('aria-label', '自家手牌區域');
  const concealedCount = Array.isArray(position.hand)
    ? position.hand.reduce((sum, count) => sum + count, 0)
    : null;
  const meldTileCount = (position.own_meld_details || position.own_melds || [])
    .reduce((sum, meld) => sum + (meld.tiles || meld).length, 0)
    + (position.own_kong_details || []).length * 4;
  section.append(identityEl(position.seat, {
    you: true,
    declared: position.migi_declared,
    isDealer: position.is_dealer,
    streak: position.is_dealer ? position.dealer_streak : 0,
    handCount: concealedCount,
    exposedTileCount: meldTileCount,
    score: position.seat_scores?.[position.seat],
  }));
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

// handOptions configures the live hand embedded in the bottom band.
export function feltEl(position, {
  offeredTile = null,
  offeredTileChosen = false,
  offeredLabel = '可鳴',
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
  const [right, top, left] = position.opponents || [];
  felt.append(
    opponentSeatEl('top', top, position.seat, position.seat_scores),
    opponentSeatEl('left', left, position.seat, position.seat_scores),
    opponentSeatEl('right', right, position.seat, position.seat_scores),
    ownSeatEl(position, handOptions),
  );

  const wallSides = remainingWallStacks(position.wall_remaining);
  felt.append(
    wallBandEl('top', wallSides?.[0] ?? wallSides),
    wallBandEl('right', wallSides?.[1] ?? wallSides),
    wallBandEl('bottom', wallSides?.[2] ?? wallSides),
    wallBandEl('left', wallSides?.[3] ?? wallSides),
    coreEl(position, { offeredTile, offeredTileChosen, offeredLabel, ownRiverHighlight, newRiverFrom }),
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
    melds.forEach((meld, index) => {
      const detail = meldDetails[index] || null;
      rack.append(meldGroupEl(
        detail?.tiles || meld, detail, ownerSeat, viewerSeat, 'hand-meld',
      ));
    });
    kongDetails.forEach((detail) => {
      rack.append(meldGroupEl(
        Array(4).fill(detail.tile), detail, ownerSeat, viewerSeat, 'hand-meld hand-kong',
      ));
    });
    row.append(rack);
  }
  return row;
}

export function computingEl(text) {
  const el = document.createElement('div');
  el.className = 'computing';
  const spinner = document.createElement('div');
  spinner.className = 'spin';
  const label = document.createElement('span');
  label.textContent = text;
  el.append(spinner, label);
  return el;
}

export { faceText };
