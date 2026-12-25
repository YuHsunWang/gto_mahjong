// Dependency-free DOM contract tests; run with node --experimental-default-type=module.
import assert from 'node:assert/strict';
import { test } from 'node:test';


class Element {
  constructor() { this.children = []; this.textContent = ''; this.dataset = {}; this.classList = { add() {} }; }
  append(...children) { this.children.push(...children); }
  prepend() {}
  setAttribute() {}
  // The drawing has no text; each drawn tile keeps its name beside it.
  get content() { return { firstElementChild: new Element() }; }
}
globalThis.document = {
  createElement: () => new Element(),
  documentElement: { hasAttribute: () => false, dataset: {} },
  head: new Element(),
  body: new Element(),
};
const feedback = await import('../server/static/js/feedback.js');
const { evDetailsEl } = feedback;

test('trainer per-opponent evidence is scoped and old or incomplete data abstains', () => {
  assert.equal(typeof feedback.publicEvidenceEl, 'function');
  const decision = { position: { seat: 1, hand: [0, 0, 0, 1],
    opponents: [{ seat: 0 }, { seat: 2 }, { seat: 3 }] },
    public_evidence: { source: 'trainer_public_v1', scope: 'hand-a', complete: true,
      cutoff: 7, opponents: [{ seat: 0, declaration_event_id: 1, candidates: [
        { tile: 3, status: 'retained_post_declaration', evidence: {
          scope: 'hand-a', seat: 0, tile: 3, declaration_event_id: 1,
          discard_event_id: 7, cutoff: 7, origin: 'tsumogiri', discard_number: 2,
        } },
      ] }] } };
  const rendered = text(feedback.publicEvidenceEl(decision));
  assert.match(rendered, /上家/);
  assert.match(rendered, /報聽後本人牌河證據/);
  assert.match(rendered, /宣告 #1.*棄牌 #7.*截止 #7/);
  assert.match(rendered, /下家：無法判定/);
  assert.match(rendered, /下列以外的牌無法判定.*四萬/, 'a proven tile must not vouch for the others');
  assert.match(rendered, /不代表對其他家安全/);
  for (const alter of [
    d => { delete d.public_evidence; },
    d => { d.public_evidence.complete = false; },
    d => { d.public_evidence.opponents[0].candidates[0].evidence.seat = 2; },
    d => { d.public_evidence.opponents[0].candidates[0].evidence.discard_event_id = 1; },
    d => { d.public_evidence.opponents[0].candidates[0].evidence.discard_event_id = 8; },
  ]) {
    const bad = structuredClone(decision); alter(bad);
    const result = text(feedback.publicEvidenceEl(bad));
    assert.match(result, /無法判定/);
    assert.doesNotMatch(result, /報聽後本人牌河證據/);
  }
});
const text = (node) => (typeof node === 'string' ? node : node.textContent + node.children.map(text).join(''));

test('safe inventory explains evidence limits, not general safety', () => {
  const render = (safe_inventory) => text(evDetailsEl([{
    is_fold: true, net_ev: 0,
    action_plan: { first_discard: 0, safe_inventory, principles: [] },
  }]));
  assert.match(render([]), /目前沒有可由報聽資訊確認的安全牌庫存/);
  assert.match(render([]), /不代表其他牌已確認安全/);
  assert.match(render([0]), /對每一家已報聽對手均有報聽後牌河證據/);
  assert.match(render([0]), /不代表對未報聽對手安全/);
});

test('analysis scope states actual coverage and limits the ranking', () => {
  assert.equal(typeof feedback.candidateScopeText, 'function');
  const screened = feedback.candidateScopeText({
    exhaustive: false, evaluated_discard_count: 6, legal_discard_count: 12,
  });
  assert.match(screened, /已正式評估 6\/12 種合法打牌/);
  assert.match(screened, /僅在已評估候選中排名/);
  assert.match(screened, /pilot 信賴界篩選後.*倖存候選.*點估計前 K/);
  assert.match(screened, /不足 K 時.*全部候選.*點估計前 K/);
  assert.match(screened, /防守首打/);
  assert.match(screened, /不含另列防守策略/);
  assert.match(screened, /可勾選「評估全部合法打牌」/);
  const full = feedback.candidateScopeText({
    exhaustive: true, evaluated_discard_count: 12, legal_discard_count: 12,
  });
  assert.match(full, /已正式評估 12\/12 種合法打牌/);
  assert.match(full, /全部合法打牌/);
});

for (const [evaluated, legal] of [[1, 1], [5, 5], [12, 12]]) {
  test(`non-exhaustive full coverage ${evaluated}/${legal} has no unevaluated warning`, () => {
    const scope = feedback.candidateScopeText({
      exhaustive: false, evaluated_discard_count: evaluated, legal_discard_count: legal,
      selection_method: 'all_legal_discards', candidate_scope: 'confidence_bound_screened',
    });
    assert.match(scope, /全部合法打牌/);
    assert.doesNotMatch(scope, /未評估牌|可勾選|信賴界|pilot/);
  });
}
