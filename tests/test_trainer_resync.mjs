// Production trainer/API/table/evidence modules; only DOM/storage and HTTP are faked.
// Run: node --test tests/test_trainer_resync.mjs
import assert from 'node:assert/strict';
import { test } from 'node:test';

class Element {
  constructor(tag = 'div') {
    this.tagName = tag;
    this.children = [];
    this.dataset = {};
    this.style = {};
    this.attributes = {};
    this.listeners = {};
    this.className = '';
    this._text = '';
    this.classList = {
      add: (...names) => { this.className = [...new Set([...this.className.split(' '), ...names])].join(' '); },
      remove: (...names) => { this.className = this.className.split(' ').filter(n => !names.includes(n)).join(' '); },
    };
  }
  set textContent(value) { this._text = String(value); this.children = []; }
  get textContent() { return this._text + this.children.map(c => c.textContent).join(''); }
  set innerHTML(value) {
    this.textContent = value;
    // Tile SVG markup is irrelevant to state synchronization assertions.
    if (this.tagName === 'template') this.content = { firstElementChild: new Element('svg') };
  }
  append(...nodes) { this.children.push(...nodes.map(n => typeof n === 'string' ? Object.assign(new Element('#text'), { textContent: n }) : n)); }
  prepend(...nodes) { this.children.unshift(...nodes); }
  replaceChildren(...nodes) { this._text = ''; this.children = []; this.append(...nodes); }
  setAttribute(key, value) { this.attributes[key] = String(value); }
  getAttribute(key) { return this.attributes[key] ?? null; }
  hasAttribute(key) { return key in this.attributes; }
  hasChildNodes() { return this.children.length > 0 || this._text.length > 0; }
  removeAttribute(key) { delete this.attributes[key]; }
  addEventListener(type, listener) { (this.listeners[type] ??= []).push(listener); }
  click() { for (const listener of this.listeners.click || []) listener({}); }
  contains(node) { return node === this || this.children.some(c => c.contains(node)); }
  focus() { document.activeElement = this; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 0, height: 0 }; }
  querySelector(selector) { return this.querySelectorAll(selector)[0] ?? null; }
  querySelectorAll(selector) {
    const matches = node => selector.startsWith('.') ? node.className.split(' ').includes(selector.slice(1)) : node.tagName === selector;
    return this.children.flatMap(c => [...(matches(c) ? [c] : []), ...c.querySelectorAll(selector)]);
  }
}
const storage = () => {
  const values = new Map();
  return { getItem: k => values.get(k) ?? null, setItem: (k, v) => values.set(k, String(v)), removeItem: k => values.delete(k) };
};
const toast = new Element();
globalThis.document = {
  createElement: tag => new Element(tag),
  createElementNS: (_namespace, tag) => new Element(tag),
  createTextNode: text => Object.assign(new Element('#text'), { textContent: text }),
  documentElement: new Element('html'), head: new Element('head'), body: new Element('body'),
  getElementById: () => toast,
  querySelectorAll: () => [], activeElement: null,
};
globalThis.matchMedia = () => ({ matches: false, addEventListener() {} });
// Reduced motion: the next decision appears at once (tests/test_motion.mjs covers the turns).
let leave = null; // the current screen's hashchange listener
globalThis.window = { scrollTo() {}, addEventListener(_type, listener) { leave = listener; },
  location: { hash: '#/trainer' }, matchMedia: () => ({ matches: true }) };
globalThis.localStorage = storage();
globalThis.sessionStorage = storage();
const { trainerScreen } = await import('../server/static/js/trainer.js');

// Deliberately synthetic snapshots, not legal engine replay fixtures.
function decision(cutoff, tile) {
  const hand = Array(34).fill(0); hand[tile] = 1;
  return {
    type: 'discard',
    position: { seat: 0, hand, turn: cutoff, wall_remaining: 20,
      own_river: [], opponents: [1, 2, 3].map(seat => ({ seat, river: [{ tile, origin: 'tsumogiri' }] })) },
    public_evidence: { source: 'trainer_public_v1', complete: true, scope: 'resync-hand', cutoff,
      opponents: [{ seat: 1, declaration_event_id: 1, candidates: [{ tile,
        status: 'retained_post_declaration', evidence: { scope: 'resync-hand', seat: 1, tile,
          declaration_event_id: 1, discard_event_id: cutoff, cutoff, origin: 'tsumogiri' } }] }] },
  };
}
const before = decision(7, 0);
const after = decision(11, 3);
const payload = (step, d, extra = {}) => ({ session_id: 'resync-session', seed: 142,
  human_seat: 0, scheme: { id: '3-1' }, step, decision: d, ...extra });
const grade = { kind: 'discard', chosen_tile: 0, chosen: { discard: 0 },
  best: { discard: 0, net_ev: 0 }, verdict: 'best', ev_delta: 0, ev_loss: 0 };
const outcome = { type: 'outcome', outcome: 'draw', point_delta: 0, winner: null,
  next_human_seat: 0, next_dealer_streak: 0 };
const settle = () => new Promise(resolve => setImmediate(resolve));
function expectFrame(root, cutoff, tile) {
  const board = root.querySelector('.table-board');
  const evidence = root.querySelector('.public-evidence');
  assert.ok(board, 'expected a playable or frozen board');
  assert.ok(evidence, 'expected the public-evidence rail');
  assert.equal(board.querySelector('.center-stats').querySelector('strong').textContent, String(cutoff), 'board snapshot');
  assert.equal(board.querySelector('.river--right').children[0].getAttribute('aria-label'), `第1張棄牌，${tile === 0 ? '一萬' : '四萬'}`);
  assert.match(evidence.title, new RegExp(`公開來源 resync-hand · 截止 #${cutoff}(?!\\d)`), 'rail must use the board decision, not stale frozen state');
  assert.match(evidence.textContent, new RegExp(`${tile === 0 ? '一萬' : '四萬'}：報聽後自己打過這張`), 'rail candidates must come from the same hand');
  assert.doesNotMatch(evidence.textContent, /#\d/, 'event numbers stay out of the visible text');
}
function setup(responses) {
  globalThis.localStorage = storage();
  globalThis.sessionStorage = storage();
  sessionStorage.setItem('mj-trainer-sid', 'resync-session');
  const requests = [];
  globalThis.fetch = async (url, options) => {
    requests.push({ url, method: options?.method || 'GET', body: options?.body && JSON.parse(options.body) });
    const response = responses.shift();
    assert.ok(response, `unexpected request ${url}`);
    return { ok: response.status === 200, status: response.status, json: async () => structuredClone(response.body) };
  };
  const root = new Element('main');
  trainerScreen(root);
  return { root, requests };
}
function discard(root) {
  const tile = root.querySelector('.table-hand').querySelector('button');
  assert.ok(tile, 'awaiting decision must be interactive');
  tile.click(); tile.click(); // Production UI requires confirmation by a second click.
}
function clickText(root, text) {
  const button = root.querySelectorAll('button').find(b => b.textContent === text);
  assert.ok(button, `missing button ${text}`);
  button.click();
}

test('stale act → 409 → GET aligns board, candidates and evidence with refreshed decision', async () => {
  const { root, requests } = setup([
    { status: 200, body: payload(1, before) },
    { status: 409, body: { detail: 'stale step' } },
    { status: 200, body: payload(2, after) },
  ]);
  await settle(); expectFrame(root, 7, 0);
  discard(root);
  expectFrame(root, 7, 0); // Acting still displays the decision submitted.
  await settle();
  // The actual ApiError/showError path is exercised; no trainer code is stubbed.
  assert.match(toast.textContent, /stale step/);
  assert.deepEqual(requests.map(r => [r.method, r.url]), [
    ['GET', '/api/trainer/resync-session'], ['POST', '/api/trainer/resync-session/act'], ['GET', '/api/trainer/resync-session'],
  ]);
  assert.equal(requests[1].body.step, 1);
  assert.equal(requests[1].body.tile, 0);
  assert.equal(root.querySelector('.current-decision'), null, '409 must not create a grade');
  assert.equal(sessionStorage.getItem('mj-trainer-history'), null, '409 must not append a rejected decision');
  assert.equal(localStorage.getItem('mj-stats-v3'), null, '409 must not record rejected choice');
  expectFrame(root, 11, 3);
});

test('successful act keeps frozen board and evidence during feedback, then advances together', async () => {
  const { root } = setup([
    { status: 200, body: payload(1, before) },
    { status: 200, body: payload(2, after, { feedback: grade }) },
  ]);
  await settle(); discard(root); await settle();
  expectFrame(root, 7, 0);
  assert.ok(root.querySelector('.current-decision'));
  clickText(root, '下一手 ▶');
  expectFrame(root, 11, 3);
  assert.equal(root.querySelector('.current-decision'), null);
});

// 連莊 changes every payment to and from the dealer and no screen lets the player set
// it, so the next hand has to take it, and the seat, from the result.
test('the next hand carries the dealer streak and the seat from the result', async () => {
  const { root, requests } = setup([
    { status: 200, body: payload(2, { ...outcome, next_human_seat: 3, next_dealer_streak: 2 }) },
    { status: 200, body: payload(0, before) },
  ]);
  await settle();
  clickText(root, '再來一局');
  await settle();
  assert.equal(requests[1].url, '/api/trainer/new');
  assert.deepEqual(requests[1].body, { seed: 143, human_seat: 3, dealer_streak: 2, scheme: '3-1' });
});

// 開桌 resumes the stored hand, so a finished one must not stay stored: it would
// show the old result again and keep a chosen deal number waiting.
test('leaving a seen result ends that table; an unseen one or an open hand is kept', async () => {
  const stored = () => sessionStorage.getItem('mj-trainer-sid');
  setup([{ status: 200, body: payload(2, outcome) }]);
  await settle();
  assert.equal(stored(), 'resync-session', 'a reload on the result keeps it');
  leave();
  assert.equal(stored(), null);

  setup([{ status: 200, body: payload(1, before) }]);
  await settle(); leave();
  assert.equal(stored(), 'resync-session', 'an unfinished hand is resumed');

  const { root } = setup([
    { status: 200, body: payload(1, before) },
    { status: 200, body: payload(2, outcome, { feedback: grade }) },
  ]);
  await settle(); discard(root); await settle(); leave();
  assert.equal(stored(), 'resync-session', 'the result was not shown yet');
});

test('hand replay explanation keeps the historical board and evidence rather than outcome state', async () => {
  const { root } = setup([
    { status: 200, body: payload(1, before) },
    { status: 200, body: payload(2, outcome, { feedback: grade }) },
  ]);
  await settle(); discard(root); await settle();
  expectFrame(root, 7, 0);
  clickText(root, '看結果 ▶');
  clickText(root, '看解說');
  expectFrame(root, 7, 0);
  assert.match(root.querySelector('.current-decision').textContent, /第 1 手/);
  clickText(root, '‹ 回結果');
  assert.ok(root.querySelector('.outcome'));
});

test('a discard offer names each call by what it does, 大明槓 included', async () => {
  const offer = { ...before, type: 'call', offered_tile: 0, discarder: 1, options: [
    { kind: 'kong', meld: [0, 0, 0, 0], consumed: [0, 0, 0] },
    { kind: 'pon', meld: [0, 0, 0], consumed: [0, 0] },
    { kind: 'chi', meld: [0, 1, 2], consumed: [1, 2] },
  ] };
  const { root } = setup([{ status: 200, body: payload(1, offer) }]);
  await settle();
  const names = root.querySelectorAll('.call-btn').map(b => b.children[0]?.textContent || b.textContent);
  assert.deepEqual(names.slice(0, 3), ['大明槓', '碰', '吃']);
});

const kongOffer = { ...before, type: 'call', offered_tile: 0, discarder: 1, options: [
  { kind: 'kong', meld: [0, 0, 0, 0], consumed: [0, 0, 0] },
  { kind: 'pon', meld: [0, 0, 0], consumed: [0, 0] },
] };

test('an ungraded 大明槓 goes straight on and adds nothing to the record', async () => {
  const { root } = setup([
    { status: 200, body: payload(1, kongOffer) },
    { status: 200, body: payload(2, before, { feedback: null }) },
  ]);
  await settle();
  root.querySelectorAll('.call-btn')[0].click();
  await settle();
  assert.equal(root.querySelector('.current-decision'), null);
  assert.doesNotMatch(root.textContent, /差不多/);
  const { summary } = await import('../server/static/js/stats.js');
  assert.equal(summary('trainer', '3-1').decisions, 0);
});

test('a 大明槓 that was offered but not taken has no row in the grade', async () => {
  const passed = { kind: 'call', choice: null, verdict: 'best', ev_delta: 0, ev_loss: 0, best_index: null,
    pass_ev: 1, option_evs: [null, 0.5], ranking_state: 'clear', indistinguishable_indices: [] };
  const { root } = setup([
    { status: 200, body: payload(1, kongOffer) },
    { status: 200, body: payload(2, before, { feedback: passed }) },
  ]);
  await settle();
  root.querySelectorAll('.call-btn')[2].click();
  await settle();
  const list = root.querySelector('.option-list').textContent;
  assert.match(list, /碰/);
  assert.doesNotMatch(list, /大明槓/);
});

test('the average loss per hand leaves out a hand that was never finished', async () => {
  const lossy = { ...grade, verdict: 'mistake', ev_loss: 2 };
  const { root } = setup([
    { status: 200, body: payload(1, before) },
    { status: 200, body: payload(2, outcome, { feedback: lossy, scorecard: { decisions: 1 } }) },
  ]);
  const { record, summary } = await import('../server/static/js/stats.js');
  record('trainer', { ...lossy, ev_loss: 9 }, '3-1');
  await settle(); discard(root); await settle();
  assert.equal(summary('trainer', '3-1').loss, 11);
  assert.equal(summary('trainer', '3-1').hands, 1);
  assert.equal(summary('trainer', '3-1').avgLossPerHand, 2);
});

test('a hand with a decision this tab never saw stays out of the average loss', async () => {
  const lossy = { ...grade, verdict: 'mistake', ev_loss: 1 };
  const { root } = setup([
    { status: 200, body: payload(1, before) },
    { status: 200, body: payload(2, after, { feedback: lossy, scorecard: { decisions: 1 } }) },
    { status: 409, body: { detail: 'stale step' } }, // another tab played on to the end
    { status: 200, body: payload(9, outcome, { scorecard: { decisions: 5 } }) },
  ]);
  await settle(); discard(root); await settle();
  clickText(root, '下一手 ▶');
  discard(root); await settle();
  const { summary } = await import('../server/static/js/stats.js');
  assert.equal(summary('trainer', '3-1').hands, 1);
  assert.equal(summary('trainer', '3-1').avgLossPerHand, null, 'a partial loss must not pass for the whole hand');
});

test('a numbered deal is used once, also when only the retry succeeds', async () => {
  const { requests } = setup([{ status: 200, body: payload(1, before) }]);
  await settle();
  globalThis.sessionStorage = storage();
  globalThis.window.sessionStorage = sessionStorage;
  sessionStorage.setItem('mj-next-seed', '77');
  const replies = [{ status: 500, body: { detail: 'down' } }, { status: 200, body: payload(0, before) }];
  globalThis.fetch = async (url, options) => {
    requests.push({ url, body: JSON.parse(options.body) });
    const reply = replies.shift();
    return { ok: reply.status === 200, status: reply.status, json: async () => structuredClone(reply.body) };
  };
  const root = new Element('main');
  trainerScreen(root);
  await settle();
  clickText(root, '再試一次');
  await settle();
  assert.deepEqual(requests.slice(1).map((r) => r.body.seed), [77, 77], 'the retry deals the chosen number');
  assert.equal(sessionStorage.getItem('mj-next-seed'), null, 'and the next table is random again');
});

// The act reply waits for the grade, so the player can be back at the table, and
// one decision further, before it lands.
test('a reply that lands after coming back adds its decision instead of replacing the newer one', async () => {
  const { root: first } = setup([{ status: 200, body: payload(1, before) }]);
  await settle();
  let land;
  const late = new Promise((resolve) => { land = resolve; });
  const reply = (body) => ({ ok: true, status: 200, json: async () => structuredClone(body) });
  const replies = [
    late.then(() => reply(payload(2, after, { feedback: { ...grade, tag: 'first' } }))),
    reply(payload(2, after)),
    reply(payload(3, decision(15, 0), { feedback: { ...grade, tag: 'second' } })),
  ];
  globalThis.fetch = async () => replies.shift();
  discard(first); leave();
  const second = new Element('main');
  trainerScreen(second);
  await settle(); discard(second); await settle();
  const saved = () => JSON.parse(sessionStorage.getItem('mj-trainer-history')).items.map((item) => item.feedback.tag);
  assert.deepEqual(saved(), ['second']);
  land(); await settle();
  assert.deepEqual(saved(), ['first', 'second']);
});

test('decisions saved before entries carried a step survive the next grade', async () => {
  const { root } = setup([
    { status: 200, body: payload(3, before) },
    { status: 200, body: payload(4, after, { feedback: { ...grade, tag: 'new' } }) },
  ]);
  const old = (tag, cutoff) => ({ decision: decision(cutoff, 0), feedback: { ...grade, tag } });
  sessionStorage.setItem('mj-trainer-history', JSON.stringify({ id: 'resync-session', items: [old('old-1', 3), old('old-2', 5)] }));
  await settle();
  discard(root); await settle();
  const saved = JSON.parse(sessionStorage.getItem('mj-trainer-history')).items.map((item) => item.feedback.tag);
  assert.deepEqual(saved, ['old-1', 'old-2', 'new']);
});

test('a late reply of the last hand leaves the next hand\'s record alone', async () => {
  const { root } = setup([{ status: 200, body: payload(1, before) }, { status: 200, body: payload(2, outcome, { feedback: grade }) }]);
  await settle(); discard(root); leave();
  sessionStorage.setItem('mj-trainer-sid', 'next-session');
  sessionStorage.setItem('mj-trainer-history', '{"id":"next-session","items":[]}');
  await settle();
  assert.equal(sessionStorage.getItem('mj-trainer-history'), '{"id":"next-session","items":[]}');
});

test('a hand that ends before the first turn counts as finished', async () => {
  const { requests } = setup([
    { status: 404, body: { detail: 'unknown trainer session' } }, // so a new hand is dealt
    { status: 200, body: payload(0, outcome, { scorecard: { decisions: 0 } }) },
  ]);
  await settle();
  const { summary } = await import('../server/static/js/stats.js');
  assert.equal(requests[1].url, '/api/trainer/new');
  assert.equal(summary('trainer', '3-1').hands, 1);
});

test('with storage blocked the payout scheme picked is the one sent', async () => {
  const { schemeParams, setScheme } = await import('../server/static/js/scheme.js');
  const blocked = () => { throw new Error('blocked'); };
  globalThis.localStorage = { getItem: blocked, setItem: blocked, removeItem: blocked };
  assert.deepEqual(schemeParams(), { scheme: '3-1' });
  setScheme('5-2');
  assert.deepEqual(schemeParams(), { scheme: '5-2' });
  globalThis.localStorage = storage();
  setScheme('3-1'); // stored again, so the page's own copy is dropped
  assert.equal(localStorage.getItem('mj-scheme'), '3-1');
  assert.deepEqual(schemeParams(), { scheme: '3-1' });
});
