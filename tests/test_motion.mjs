// The turns shown between two decisions must be the turns that were played.
import assert from 'node:assert/strict';
import test from 'node:test';

import { afterDiscard, turnFrames } from '../server/static/js/motion.js';

const hand = (...tiles) => Array.from({ length: 34 }, (_, tile) => tiles.filter((item) => item === tile).length);
const event = (event_id, seat, tile, discard_number, retained = true, declared = false) => (
  { event_id, seat, tile, origin: 'tedashi', discard_number, declared, retained });
const opponent = (seat, river, extra = {}) => ({
  seat, river: river.map((tile) => ({ tile, origin: 'tedashi' })),
  melds: [], meld_details: [], kong_details: [], hand_count: 16, declared: false, ...extra,
});
const tiles = (river) => river.map(({ tile }) => tile);

// Seat 0 (the viewer) discards 9; seat 1 discards 20, which seat 3 pons and then
// discards 5; the viewer draws 1.
const decision = {
  type: 'discard',
  public_evidence: {
    complete: true,
    events: [event(1, 0, 9, 1), event(2, 1, 20, 1, false), event(3, 3, 5, 1, true, true)],
  },
  position: {
    seat: 0, hand: hand(1, 2, 3), drawn_tile: 1, wall_remaining: 50,
    own_river: [{ tile: 9, origin: 'tedashi' }],
    opponents: [
      opponent(1, []), opponent(2, []),
      opponent(3, [5], {
        hand_count: 13, declared: true, melds: [[20, 20, 20]],
        meld_details: [{ tiles: [20, 20, 20], called_from_seat: 1, called_from_discard_number: 1 }],
      }),
    ],
  },
};

test('each opponent discard is one step, in the order played', () => {
  const frames = turnFrames(decision, 1);
  assert.deepEqual(frames.map(({ seat }) => seat), [1, 3], 'a claim skips seat 2');
});

test('a claimed discard is seen in the river before it becomes a set', () => {
  const [before, after] = turnFrames(decision, 1).map(({ position }) => position.opponents);
  assert.deepEqual(tiles(before[0].river), [20]);
  assert.deepEqual([before[2].melds.length, before[2].hand_count], [0, 16]);
  assert.deepEqual(tiles(after[0].river), []);
  assert.deepEqual([after[2].melds.length, after[2].hand_count], [1, 13]);
});

test('a step gives away nothing that comes later', () => {
  const [first] = turnFrames(decision, 1);
  assert.deepEqual(first.position.hand, hand(2, 3), 'the tile drawn at the end is not in the hand yet');
  assert.equal(first.position.drawn_tile, null);
  assert.deepEqual(tiles(first.position.opponents[2].river), []);
  assert.equal(first.position.opponents[2].declared, false);
});

test('the wall counts down with real draws only', () => {
  // Seat 3 claimed, so only the viewer's draw is left after either step.
  assert.deepEqual(turnFrames(decision, 1).map(({ position }) => position.wall_remaining), [51, 51]);
});

test('an incomplete record shows no invented turns', () => {
  assert.deepEqual(turnFrames({ ...decision, public_evidence: { complete: false, events: [] } }, 0), []);
  assert.deepEqual(turnFrames({ type: 'outcome' }, 0), []);
});

test('the viewer\'s own discard leaves the hand for the river', () => {
  const played = afterDiscard(decision.position, 3);
  assert.deepEqual(played.hand, hand(1, 2));
  assert.deepEqual(played.own_river.at(-1), { tile: 3, origin: 'tedashi' });
  assert.equal(afterDiscard(decision.position, 1).own_river.at(-1).origin, 'tsumogiri');
  assert.deepEqual(decision.position.hand, hand(1, 2, 3), 'the decision itself is unchanged');
});
