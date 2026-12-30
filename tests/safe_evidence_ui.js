import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { text } from './analysis_dom.js';
import { publicEvidenceEl } from '../server/static/js/feedback.js';
import { faceText } from '../server/static/js/tiles.js';

const [fixture, decision, expectedProofs] = JSON.parse(readFileSync(0, 'utf8'));
const { after_discards: cutoff, pending_seat: viewer } = fixture.as_of;
const events = decision.public_evidence.events;
const visible = events.slice();
Object.defineProperty(events, events.length, { get() { assert.fail('read beyond the decision'); } });
const section = publicEvidenceEl(decision);
assert.equal(section.title, `公開來源 ${decision.public_evidence.scope} · 截止 #${cutoff}`);
assert.match(text(section), /不代表對其他家安全/);
const rows = section.children.slice(2);
for (const label of fixture.expected) {
  const role = ['自家', '下家', '對家', '上家'][(label.seat - viewer + 4) % 4];
  const heading = text(rows.shift());
  const proofs = [];
  while (rows[0]?.title) proofs.push(rows.shift());
  assert.equal(heading, role + (proofs.length ? '：下列以外的牌無法判定' : '：無法判定'));
  const expected = visible.filter(e => e.seat === label.seat && expectedProofs.includes(e.event_id));
  assert.deepEqual(proofs.map(text).sort(),
    expected.map(e => faceText(e.tile) + '：報聽後自己打過這張（摸切）').sort());
  const matches = proofs.filter(row => text(row).includes(faceText(fixture.candidate)));
  assert.equal(matches.length, label.source ? 1 : 0, role);
  if (label.source) {
    assert.equal(text(matches[0]), faceText(fixture.candidate) + '：報聽後自己打過這張（摸切）');
    assert.equal(matches[0].title,
      `宣告 #${label.declaration_event} → 棄牌 #${label.source.discard_event}；截止 #${cutoff}`);
  }
}
assert.deepEqual(rows, []);
