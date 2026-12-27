// Decision feedback: net-EV comparison, paired-ranking state, and session mix.

import { seatRole } from './table.js';
import { joined, tileEl, tileMark, tileProse } from './tiles.js';
import { withCoach } from './coach.js';
import { choiceIsUnresolved } from './stats.js';

export function publicEvidenceEl(decision) {
  const source = decision?.public_evidence;
  const position = decision?.position;
  const line = (...content) => {
    const el = document.createElement('p');
    el.append(...content);
    return el;
  };
  const section = railDetailsEl('逐家公開證據', line('只核對該家報聽後，還留在自己牌河裡的同一張牌；不代表對其他家安全。'));
  section.className += ' public-evidence';
  if (source?.complete === true && source.source === 'trainer_public_v1') {
    section.title = `公開來源 ${source.scope} · 截止 #${source.cutoff}`;
  }
  for (const opponent of position?.opponents || []) {
    const projected = source?.opponents?.find(o => o.seat === opponent.seat);
    const proven = [];
    for (const [tile, count] of (position.hand || []).entries()) {
      if (!count) continue;
      const row = projected?.candidates?.find(c => c.tile === tile);
      const e = row?.evidence;
      const isProven = source?.source === 'trainer_public_v1' && source.complete === true
        && typeof source.scope === 'string' && source.scope.length > 0
        && row?.status === 'retained_post_declaration'
        && e?.scope === source.scope && e.seat === opponent.seat && e.tile === tile
        && e.declaration_event_id === projected.declaration_event_id
        && Number.isInteger(e.declaration_event_id) && e.declaration_event_id > 0
        && Number.isInteger(e.discard_event_id) && e.discard_event_id > e.declaration_event_id
        && Number.isInteger(source.cutoff) && e.cutoff === source.cutoff
        && e.discard_event_id <= source.cutoff;
      if (isProven) {
        const proof = line(tileMark(tile), `：報聽後自己打過這張（${e.origin === 'tsumogiri' ? '摸切' : '手切'}）`);
        proof.title = `宣告 #${e.declaration_event_id} → 棄牌 #${e.discard_event_id}；截止 #${e.cutoff}`;
        proven.push(proof);
      }
    }
    const name = document.createElement('strong');
    name.textContent = seatRole(opponent.seat, position.seat);
    // What nothing proves is unknown, never safe.
    section.append(line(name, proven.length ? '：下列以外的牌無法判定' : '：無法判定'), ...proven);
  }
  return section;
}

export const VERDICT_LABELS = {
  best: '模型領先',
  good: '正確',
  inaccuracy: '小失誤',
  mistake: '失誤',
};

const FOLD_PRINCIPLES = {
  defensive_continuation_each_turn: '每巡都依當下公開資訊繼續防守',
  genbutsu_first: '報聽對手現物優先',
  minimum_conditional_loss_each_turn: '每巡依新公開資訊重算條件損失',
  preserve_safe_inventory: '保留重複安全牌，供後續巡目使用',
};

// Optional Jev concept label for a graded mistake. The server omits it when
// the decision was not a mistake, when the top pair is unresolved, or when the
// answer sat under its confidence gate, so an absent label is the normal case.
const MISTAKE_LABELS = {
  rushed_narrow_wait: '搶窄聽',
  broke_wide_shape: '拆寬型',
  ignored_danger: '忽略危險',
  over_defensive: '過度防守',
  wrong_pair_choice: '留錯雀頭',
};

function fixed(value, digits = 2) {
  return Number.isFinite(value) ? value.toFixed(digits) : '—';
}

function signed(value, digits = 2) {
  if (!Number.isFinite(value)) return '—';
  return `${value >= 0 ? '+' : ''}${value.toFixed(digits)}`;
}

// Whether an unresolved gap is known to be small, rather than unknown. The server
// checks a discard's top pair with extra simulation while the player thinks.
function gapIsSmall(grade) {
  return grade?.ranking_state === 'marginal' || Boolean(grade?.top_pair_equivalent);
}

// The words for a pick that gets ≈ instead of a verdict.
export function tieLabel(grade) {
  return gapIsSmall(grade) ? '都可以' : '無法區分';
}

function topPairContains(grade, tile) {
  const gap = grade?.top1_vs_top2;
  return gap && (tile === gap.top_discard || tile === gap.runner_up_discard);
}

export function verdictEl(verdict, marginal, evDelta, text, {
  rankingState = 'clear',
  chosenInTopPair = false,
  tie = '無法區分',
} = {}) {
  const unresolvedChoice = rankingState !== 'clear' && chosenInTopPair;
  const visualState = unresolvedChoice ? 'unresolved' : verdict;
  const el = document.createElement('div');
  el.className = `verdict ${visualState}`;
  const badge = document.createElement('span');
  badge.className = 'badge';
  if (unresolvedChoice) {
    badge.textContent = `≈ ${tie}`;
  } else {
    badge.textContent = VERDICT_LABELS[verdict] || verdict;
    if (marginal && rankingState === 'clear') badge.textContent += '（邊緣）';
  }
  const body = document.createElement('span');
  body.className = 'text';
  body.textContent = text;
  const delta = document.createElement('span');
  delta.className = 'delta';
  delta.textContent = unresolvedChoice ? '不計排名獎懲' : `預期淨得分差 ${fixed(evDelta)}`;
  el.append(badge, body, delta);
  return el;
}

// The verdict line for one graded decision; a pick inside an unresolved top
// pair shows as unranked, the same way the live feedback does.
export function gradeVerdictEl(grade, text) {
  return verdictEl(grade.verdict, grade.marginal, grade.ev_delta, text, {
    rankingState: grade.ranking_state || 'clear',
    chosenInTopPair: choiceIsUnresolved(grade),
    tie: tieLabel(grade),
  });
}

function mistakeLabelEl(grade) {
  const label = grade?.mistake_label;
  const text = label && MISTAKE_LABELS[label.label];
  if (!text) return null;
  const el = document.createElement('div');
  el.className = 'note mistake-label';
  const name = document.createElement('b');
  name.textContent = `觀念判讀：${text}`;
  const rest = document.createElement('span');
  rest.textContent = `（信心 ${fixed(label.confidence)}）——概念分類供參考，排名與預期淨得分仍以模型估計為準。`;
  el.append(name, rest);
  return el;
}

function lessonLinkEl(grade) {
  const lesson = grade?.matched_lesson;
  if (!lesson) return null;
  const el = document.createElement('div');
  el.className = 'note lesson-link';
  const link = document.createElement('a');
  link.href = `#/lessons/${encodeURIComponent(lesson.id)}`;
  link.textContent = `去看這一課：${lesson.title}`;
  el.append(link);
  return el;
}

function cell(text, tag = 'td') {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

export function evTableEl(entries, {
  chosenTile = null,
  bestTile = null,
  rankingState = null,
  topGap = null,
} = {}) {
  const wrap = document.createElement('div');
  wrap.className = 'evtable-wrap';
  const table = document.createElement('table');
  table.className = 'evtable';
  const head = document.createElement('tr');
  ['打牌', '預期淨得分', '95% 信賴區間', 'P(胡牌)', 'P(流局)', '平均胡牌值', '樣本'].forEach((label) => head.append(cell(label, 'th')));
  table.append(head);
  const resolvedRankingState = rankingState || topGap?.wording || 'clear';
  entries.filter((entry) => !entry.is_fold).forEach((entry) => {
    const row = document.createElement('tr');
    const indistinguishable = resolvedRankingState !== 'clear'
      && topGap
      && (entry.discard === topGap.top_discard || entry.discard === topGap.runner_up_discard);
    if (entry.discard === chosenTile) row.classList.add('chosen-row');
    if (resolvedRankingState === 'clear' && entry.discard === bestTile) row.classList.add('model-leader-row');
    if (indistinguishable) row.classList.add('indistinguishable-row');
    const discard = cell(indistinguishable ? '≈ ' : '');
    discard.append(tileMark(entry.discard));
    row.append(discard);
    row.append(cell(fixed(entry.net_ev)));
    row.append(cell(entry.ci95 ? `[${fixed(entry.ci95[0])}, ${fixed(entry.ci95[1])}]` : '—'));
    row.append(cell(fixed(entry.p_win, 3)));
    row.append(cell(fixed(entry.p_draw, 3)));
    row.append(cell(entry.mean_win_value === null ? '—' : fixed(entry.mean_win_value)));
    row.append(cell(String(entry.sample_count ?? '—')));
    table.append(row);
  });
  wrap.append(table);
  return wrap;
}

function defensePlanEl(entry) {
  const plan = entry?.action_plan;
  if (!plan) return null;
  const box = document.createElement('div');
  box.className = 'note defense-plan';
  const title = document.createElement('b');
  title.append('多巡防守策略：第一張切 ', tileMark(plan.first_discard), `（預期淨得分 ${fixed(entry.net_ev)}）`);
  const list = document.createElement('ul');
  (plan.principles || []).forEach((principle) => {
    const item = document.createElement('li');
    item.textContent = FOLD_PRINCIPLES[principle] || principle;
    list.append(item);
  });
  const safe = document.createElement('div');
  const inventory = Array.isArray(plan.safe_inventory) ? plan.safe_inventory : [];
  if (inventory.length) {
    safe.append('對每一家已報聽對手均有報聽後牌河證據的安全牌庫存：',
      ...joined(inventory.map((tile) => [tileMark(tile)]), '、'), '（不代表對未報聽對手安全）');
  } else {
    safe.textContent = '目前沒有可由報聽資訊確認的安全牌庫存；不代表其他牌已確認安全。';
  }
  box.append(title, list, safe);
  return box;
}

function localizeExplain(explain) {
  const wind = (seat) => `${'東南西北'[seat]}家`;
  return explain
    .replace('Discard  Net EV  P(win)  E[win value]  E[loss]', '打牌  預期淨得分  P(胡牌)  平均胡牌值  預期損失')
    .replace(/^Best (.+?): /gm, '模型領先牌 $1：')
    .replace(/^Chosen (.+?): /gm, '你打的牌 $1：')
    .replace('Chosen matches the only legal discard.', '你打的牌就是唯一能打的牌。')
    .replace('only legal discard.', '唯一能打的牌。')
    .replace(/(higher|lower) win EV by ([\d.]+) tai than the next-ranked choice\./g,
      (_, direction, amount) => `胡牌預期得分比下一順位${direction === 'higher' ? '高' : '低'} ${amount} 台。`)
    .replace(/matches the best's (higher|lower) win-EV component\./g,
      (_, direction) => `胡牌預期得分與模型領先牌同樣較${direction === 'higher' ? '高' : '低'}。`)
    .replace(/SAFE\(declared\) vs Opponent (\d+) compared with the next-ranked choice\./g,
      (_, seat) => `相較下一順位，${wind(seat)}已報聽的資訊顯示這張牌安全。`)
    .replace(/matches the best's SAFE\(declared\) read vs Opponent (\d+)\./g,
      (_, seat) => `你打的牌也符合${wind(seat)}已報聽的安全牌資訊。`)
    .replace(/(higher|lower) expected loss vs Opponent (\d+) by ([\d.]+) tai than the next-ranked choice\./g,
      (_, direction, seat, amount) => `相較下一順位，${wind(seat)}造成的預期損失${direction === 'higher' ? '多' : '少'} ${amount} 台。`)
    .replace(/matches the best's (higher|lower)-loss component vs Opponent (\d+)\./g,
      (_, direction, seat) => `${wind(seat)}造成的預期損失也與模型領先牌同樣較${direction === 'higher' ? '高' : '低'}。`)
    .replace(/(higher|lower) win EV by ([\d.]+) tai, (offset by safety|but weaker overall safety)\./g,
      (_, direction, amount, safety) => `胡牌預期得分${direction === 'higher' ? '高' : '低'} ${amount} 台，${safety === 'offset by safety' ? '但由安全性抵消' : '但整體安全性較弱'}。`)
    .replace(/(higher|lower) win EV by ([\d.]+) tai\./g,
      (_, direction, amount) => `胡牌預期得分${direction === 'higher' ? '高' : '低'} ${amount} 台。`)
    .replace(/SAFE\(declared\) vs Opponent (\d+)\./g,
      (_, seat) => `${wind(seat)}已報聽的資訊顯示這張牌安全。`)
    .replace(/(higher|lower) expected loss vs Opponent (\d+) by ([\d.]+) tai\./g,
      (_, direction, seat, amount) => `${wind(seat)}造成的預期損失${direction === 'higher' ? '多' : '少'} ${amount} 台。`);
}

export function evDetailsEl(entries, {
  chosenTile = null,
  bestTile = null,
  explain = null,
  open = false,
  topGap = null,
  rankingState = null,
} = {}) {
  const details = document.createElement('details');
  details.className = 'evwrap';
  details.open = open;
  const summary = document.createElement('summary');
  summary.textContent = '估計值與抽樣證據';
  const resolvedRankingState = rankingState || topGap?.wording || 'clear';
  details.append(summary, evTableEl(entries, {
    chosenTile, bestTile, rankingState: resolvedRankingState, topGap,
  }));
  const defense = defensePlanEl(entries.find((entry) => entry.is_fold));
  if (defense) details.append(defense);
  if (topGap) {
    const interval = topGap.descriptive_interval95 ?? topGap.ci95 ?? null;
    const uncertainty = document.createElement('div');
    uncertainty.className = 'note';
    const stateText = {
      clear: '差異可解析',
      marginal: '差異很小',
      uncertain: '描述區間跨過 0，排名無法解析',
    }[resolvedRankingState] || '排名狀態未提供';
    uncertainty.textContent = `同批模擬下，前兩選項的預期淨得分差 ${signed(topGap.mean)}`
      + (interval ? `，差值的參考區間 [${signed(interval[0])}, ${signed(interval[1])}]` : '')
      + `；${stateText}；樣本 ${topGap.n ?? '—'}。`;
    details.append(uncertainty);
    if (topGap.interval_note) {
      const caveat = document.createElement('div');
      caveat.className = 'note';
      caveat.textContent = topGap.interval_note === 'Paired descriptive interval after selecting the top two; not a selection-adjusted 95% confidence interval.'
        ? '這個範圍是在選出前兩項後，用同批模擬結果算的；未考慮先挑選選項的影響，不能解讀為 95% 信賴區間。'
        : topGap.interval_note;
      details.append(caveat);
    }
  }
  if (explain) {
    const pre = document.createElement('div');
    pre.className = 'explain';
    pre.append(...tileProse(localizeExplain(explain)));
    details.append(pre);
  }
  return details;
}

// The rows below it carry the ≈; the measured gap is in evDetailsEl.
export function rankingBannerEl(grade) {
  const state = grade?.ranking_state || 'clear';
  if (state === 'clear') return null;
  const banner = document.createElement('p');
  banner.className = `ranking-banner ranking-banner--${state}`;
  banner.textContent = gapIsSmall(grade)
    ? '標 ≈ 的選擇差距很小，選哪個都可以。'
    : '標 ≈ 的選擇，目前的模擬次數還分不出高下。';
  return banner;
}

export function bestLineEl(...content) {
  const el = document.createElement('div');
  el.className = 'bestline';
  el.append(...content);
  return el;
}

export function candidateScopeText(metadata) {
  const coverage = `已正式評估 ${metadata.evaluated_discard_count}/${metadata.legal_discard_count} 種合法打牌`;
  const partial = metadata.evaluated_discard_count < metadata.legal_discard_count;
  const selection = metadata.exhaustive || !partial
    ? '全部合法打牌'
    : 'pilot 信賴界篩選後取倖存候選的點估計前 K（不足 K 時改取全部候選的點估計前 K），必要時加防守首打';
  const warning = partial
    ? '；僅在已評估候選中排名，未評估牌可能更高；可勾選「評估全部合法打牌」重算'
    : '';
  return `${coverage}；${selection}${warning}（不含另列防守策略）。`;
}

export function modelScopeEl(metadata = null) {
  const el = document.createElement('div');
  el.className = 'note model-scope';
  const calibration = metadata?.fallback_used
    ? '校準資料缺失，改用簡化估計'
    : metadata ? '校準資料來自內建機器人' : '校準資料來自內建機器人，缺表時改用簡化估計';
  const scheme = metadata?.scheme
    ? `底${metadata.scheme.base_units}／台${metadata.scheme.tai_units}`
    : '目前底台設定';
  el.textContent = `模型範圍：${scheme}；所有選項只以模型模擬到牌局結束的預期淨得分比較；`
    + `P(胡牌)、P(流局)與胡牌值僅供解讀；${calibration}，不代表真人牌局。`;
  if (metadata?.calibration_id) el.title = `校準資料識別碼：${metadata.calibration_id}`;
  return el;
}

function qualityRow(label, count, className) {
  const row = document.createElement('div');
  row.className = 'quality-row';
  const swatch = document.createElement('span');
  swatch.className = `quality-swatch ${className}`;
  const name = document.createElement('b');
  name.textContent = label;
  const value = document.createElement('span');
  value.className = 'quality-count';
  value.textContent = String(count);
  row.append(swatch, name, value);
  return row;
}

export function qualitySummaryEl(session, metadata, { playsHands = true } = {}) {
  const section = document.createElement('div');
  section.className = 'quality-summary';
  const headline = document.createElement('div');
  headline.className = 'quality-headline';
  const score = document.createElement('div');
  score.className = 'quality-score-card';
  const value = document.createElement('strong');
  value.textContent = session.qualityScore === null ? '—' : `${session.qualityScore}%`;
  const label = document.createElement('span');
  label.textContent = '品質分數：分得出高下的決策中，模型領先或正確的比例';
  score.append(value, label);
  const minis = document.createElement('div');
  minis.className = 'quality-minis';
  const amounts = playsHands
    ? [['已完成局數', session.hands], ['決策次數', session.decisions]]
    : [['作答次數', session.decisions]];
  amounts.forEach(([name, amount]) => {
    const card = document.createElement('div');
    const strong = document.createElement('strong');
    strong.textContent = String(amount);
    const small = document.createElement('span');
    small.textContent = name;
    card.append(strong, small);
    minis.append(card);
  });
  headline.append(score, minis);
  section.append(headline);

  const bar = document.createElement('div');
  bar.className = 'quality-bar';
  bar.setAttribute('role', 'img');
  bar.setAttribute('aria-label', '決策品質比例');
  [
    ['q-best', session.counts.best],
    ['q-correct', session.counts.good],
    ['q-inaccuracy', session.counts.inaccuracy],
    ['q-wrong', session.counts.mistake],
    ['q-unresolved', session.unresolved],
  ].forEach(([className, count]) => {
    if (!count) return;
    const segment = document.createElement('i');
    segment.className = className;
    segment.style.flex = String(count);
    bar.append(segment);
  });
  section.append(bar);
  section.append(
    qualityRow(VERDICT_LABELS.best, session.counts.best, 'q-best'),
    qualityRow(VERDICT_LABELS.good, session.counts.good, 'q-correct'),
    qualityRow(VERDICT_LABELS.inaccuracy, session.counts.inaccuracy, 'q-inaccuracy'),
    qualityRow(VERDICT_LABELS.mistake, session.counts.mistake, 'q-wrong'),
    qualityRow('≈ 不計分', session.unresolved, 'q-unresolved'),
  );
  const note = document.createElement('p');
  note.className = 'quality-note';
  note.textContent = `${session.unresolved} 次標 ≈ 的選擇不計入品質分數。`;
  if (session.legacy) note.textContent += ` ${session.legacy} 筆舊紀錄缺少完整分類。`;
  section.append(note);

  if (playsHands) {
    const loss = document.createElement('div');
    loss.className = 'loss-card';
    const lossValue = document.createElement('strong');
    lossValue.textContent = session.avgLossPerHand === null ? '—' : fixed(session.avgLossPerHand);
    const lossText = document.createElement('span');
    lossText.textContent = session.avgLossPerHand !== null
      ? `每局平均預期淨得分損失 · ${metadata?.scheme?.id || '目前方案'}`
      : '完成一局練習後顯示每局平均預期淨得分損失';
    loss.append(lossValue, lossText);
    section.append(loss);
  }
  return section;
}

function currentEvidenceEl(grade) {
  if (!grade?.chosen) return null;
  const unresolvedTopPair = choiceIsUnresolved(grade);
  const evidence = document.createElement('div');
  evidence.className = 'current-evidence';
  [
    ['所選牌的預期淨得分', fixed(grade.chosen.net_ev)],
    ['與點估計領先值差', fixed(grade.ev_delta)],
    ['原始預期淨得分損失', fixed(grade.ev_loss)],
    ['顯示名次', unresolvedTopPair ? '≈ 無法排序' : (grade.rank_position ? `#${grade.rank_position}` : '—')],
    ['精算模擬', String(grade.refined_sims ?? '—')],
  ].forEach(([name, value]) => {
    const item = document.createElement('div');
    const label = document.createElement('span');
    label.textContent = name;
    const strong = document.createElement('b');
    strong.textContent = value;
    item.append(label, strong);
    evidence.append(item);
  });
  return evidence;
}

// Same cut-offs as the server's verdict_for_delta, already scaled to the scheme.
function optionBand(gap, thresholds) {
  if (gap <= 0) return ['q-best', '模型領先'];
  if (gap < thresholds.good) return ['q-correct', '正確'];
  if (gap < thresholds.inaccuracy) return ['q-inaccuracy', '小失誤'];
  return ['q-wrong', '失誤'];
}

const VERDICT_BANDS = {
  best: 'q-best',
  good: 'q-correct',
  inaccuracy: 'q-inaccuracy',
  mistake: 'q-wrong',
};

const gapText = (gap) => (gap <= 0 ? '領先' : `−${gap.toFixed(gap < 10 ? 2 : 1)}`);

// Score badges for the graded hand, keyed by tile: each evaluated discard's
// net-EV gap to the point leader. The chosen tile follows the verdict so its
// badge agrees with the headline; an unresolved top pair is never ranked.
export function tileScores(grade, chosenTile) {
  const entries = (grade?.ranked || []).filter((entry) => !entry.is_fold);
  if (!entries.length) return {};
  const pointLeader = entries[0].net_ev;
  const unresolved = (grade.ranking_state || 'clear') !== 'clear';
  const scores = {};
  entries.forEach((entry) => {
    const mine = entry.discard === chosenTile;
    if (unresolved && topPairContains(grade, entry.discard)) {
      scores[entry.discard] = { text: '≈', band: 'q-unresolved', mine };
      return;
    }
    const gap = mine ? grade.ev_delta : pointLeader - entry.net_ev;
    scores[entry.discard] = {
      text: gapText(gap),
      band: mine ? VERDICT_BANDS[grade.verdict] : optionBand(gap, grade.verdict_thresholds)[0],
      mine,
    };
  });
  return scores;
}

const BAND_LABELS = Object.fromEntries(
  Object.entries(VERDICT_BANDS).map(([verdict, band]) => [band, VERDICT_LABELS[verdict]]),
);

// The rail's headline: a verdict seal, the choice, and the gap to the leader.
// A pick inside an unresolved top pair gets ≈ and no number, as in verdictEl.
function headlineEl(grade, content) {
  const state = grade.ranking_state || 'clear';
  const unresolved = choiceIsUnresolved(grade);
  const el = document.createElement('div');
  el.className = `verdict verdict--seal ${unresolved ? 'unresolved' : grade.verdict}`;
  const seal = document.createElement('span');
  seal.className = 'seal';
  seal.textContent = unresolved ? '≈' : (VERDICT_LABELS[grade.verdict] || grade.verdict);
  const body = document.createElement('div');
  body.className = 'verdict-body';
  const title = document.createElement('h2');
  title.className = 'text';
  title.append(...[content].flat());
  const line = document.createElement('p');
  line.className = 'delta';
  if (unresolved) {
    const both = gapIsSmall(grade) && grade.top1_vs_top2 ? '這兩張都可以，' : '';
    line.textContent = `${both}這一手不計分`;
  } else {
    line.textContent = `預期淨得分差 ${fixed(grade.ev_delta)}`
      + (grade.marginal && state === 'clear' ? '（邊緣）' : '');
  }
  body.append(title, line);
  el.append(seal, body);
  return withCoach(el, unresolved ? 'unresolved' : grade.verdict, body);
}

// The choices with their gap to the leader, best first. Each row is
// { label: nodes, score: { text, band, mine }, tile }.
function optionListEl(grade, title, mineText, rows) {
  if (!rows.length) return null;
  const section = document.createElement('section');
  section.className = 'option-list';
  const heading = document.createElement('h3');
  heading.textContent = title;
  const list = document.createElement('ol');
  rows.forEach(({ label, score, tile }) => {
    const row = document.createElement('li');
    row.className = `option-row ${score.band}${score.mine ? ' chosen' : ''}`;
    if (tile !== undefined) row.dataset.tile = String(tile);
    const name = document.createElement('span');
    name.className = 'option-name';
    name.append(...label);
    const mine = document.createElement('span');
    mine.className = 'option-mine';
    if (score.mine) mine.textContent = mineText;
    const gap = document.createElement('span');
    gap.className = 'option-gap';
    gap.textContent = score.text;
    const pill = document.createElement('span');
    pill.className = `option-pill ${score.band}`;
    pill.textContent = score.band === 'q-unresolved'
      ? tieLabel(grade)
      : BAND_LABELS[score.band] || '';
    row.append(name, mine, gap, pill);
    list.append(row);
  });
  section.append(heading, list);
  return section;
}

// Text and colour come from tileScores, so a row always matches the score badge on
// that tile in the hand.
function discardListEl(grade, chosenTile) {
  const scores = tileScores(grade, chosenTile);
  return optionListEl(grade, '每張牌和模型領先的差距', '你打的',
    (grade.ranked || []).filter((entry) => !entry.is_fold).map(({ discard }) => (
      { label: [tileEl(discard, { size: 'sm' })], score: scores[discard], tile: discard })));
}

// Answers to a call or kong. The server sends no cut-offs for these, so only the
// leader and the player's own answer carry a verdict.
function answerListEl(grade, answers) {
  const unresolved = (grade.ranking_state || 'clear') !== 'clear';
  return optionListEl(grade, '每個選擇和模型領先的差距', '你選的', answers.map(({ index, label, ev }) => {
    const mine = index === grade.choice;
    if (unresolved && grade.indistinguishable_indices?.includes(index)) {
      return { label: label(), score: { text: '≈', band: 'q-unresolved', mine } };
    }
    const gap = mine ? grade.ev_delta : answers[0].ev - ev;
    const band = mine ? VERDICT_BANDS[grade.verdict] : gap <= 0 ? 'q-best' : '';
    return { label: label(), score: { text: gapText(gap), band, mine } };
  }));
}

function answerTableEl(answers) {
  const table = document.createElement('table');
  table.className = 'evtable';
  const head = document.createElement('tr');
  head.append(cell('選擇', 'th'), cell('預期淨得分', 'th'));
  table.append(head, ...answers.map(({ label, ev }) => {
    const row = document.createElement('tr');
    const name = cell('');
    name.append(...label());
    row.append(name, cell(fixed(ev)));
    return row;
  }));
  return table;
}

export function railDetailsEl(title, ...children) {
  const details = document.createElement('details');
  details.className = 'rail-details';
  const summary = document.createElement('summary');
  summary.textContent = title;
  details.append(summary, ...children);
  return details;
}

export function reviewRailEl({
  grade = null,
  session,
  chosenTile = null,
  choiceText = null, // text, or a list mixing text with drawn tiles
  answers = null, // a call's or kong's choices, best first: { index, ev, label() }
  seed = null,
  metadata = null,
  playsHands = true,
  graded = true, // false for 胡／過, which gets no review
} = {}) {
  const rail = document.createElement('aside');
  rail.className = `review-rail${grade ? ' graded' : ''}`;
  rail.setAttribute('aria-label', '這一手的講評');

  const folds = document.createElement('div');
  folds.className = 'rail-folds';
  // An opened section can start below the fold of the rail's own scroller.
  folds.addEventListener('toggle', ({ target }) => {
    if (target.open && target.parentElement === folds) rail.scrollTop = target.offsetTop;
  }, true);

  if (grade) {
    const effectiveChosen = chosenTile ?? grade.chosen?.discard ?? null;
    const current = document.createElement('div');
    current.className = 'current-decision';
    current.append(headlineEl(
      grade,
      choiceText || (effectiveChosen === null ? '本次選擇' : ['你打 ', tileMark(effectiveChosen)]),
    ));
    const mistake = mistakeLabelEl(grade);
    if (mistake) current.append(mistake);
    const lesson = lessonLinkEl(grade);
    if (lesson) current.append(lesson);
    rail.append(current);
    const banner = rankingBannerEl(grade);
    if (banner) rail.append(banner);
    const options = answers ? answerListEl(grade, answers) : discardListEl(grade, effectiveChosen);
    if (options) rail.append(options);

    // Everything the old 摘要 / 選項格 tabs showed, one click away.
    const numbers = answers ? [answerTableEl(answers)] : [];
    if ((grade.ranking_state || 'clear') === 'clear' && grade.best?.discard !== undefined) {
      numbers.push(bestLineEl('模型領先選項：', tileMark(grade.best.discard), `（預期淨得分 ${fixed(grade.best.net_ev)}）`));
    }
    const currentEvidence = currentEvidenceEl(grade);
    if (currentEvidence) numbers.push(currentEvidence);
    if (grade.ranked?.length) {
      const entries = grade.defense_policy
        ? [...grade.ranked, grade.defense_policy]
        : grade.ranked;
      numbers.push(evDetailsEl(entries, {
        chosenTile,
        bestTile: (grade.ranking_state || 'clear') === 'clear' ? grade.best?.discard : null,
        explain: grade.explain,
        open: true,
        topGap: grade.top1_vs_top2,
        rankingState: grade.ranking_state || 'clear',
      }));
      if (grade.top_pair_equivalent) {
        const extra = document.createElement('div');
        extra.className = 'note';
        extra.textContent = `等你出牌時另外多跑了模擬：前兩名的差距小於 ${fixed(grade.verdict_thresholds.good)} 分，不到算失誤的程度。`;
        numbers.push(extra);
      }
    }
    if (numbers.length) folds.append(railDetailsEl('詳細數字', ...numbers));
  } else if (graded) {
    const empty = document.createElement('p');
    empty.className = 'review-empty';
    empty.textContent = '出牌後看講評。';
    rail.append(empty);
  }

  const scope = [modelScopeEl(metadata)];
  if (seed !== null) {
    const deal = document.createElement('div');
    deal.className = 'note';
    deal.textContent = `這副牌的編號：${seed}`;
    scope.push(deal);
  }
  const flowers = document.createElement('div');
  flowers.className = 'note';
  flowers.textContent = '本桌無花牌。';
  scope.push(flowers);
  folds.append(
    railDetailsEl('近期練習統計', qualitySummaryEl(session, metadata, { playsHands })),
    railDetailsEl('分數是怎麼算的', ...scope),
  );
  rail.append(folds);
  return rail;
}

export function scorebarEl(score) {
  const el = document.createElement('div');
  el.className = 'scorebar';
  el.innerHTML = `<span>本局已評決策 <b>${score.decisions || 0}</b></span>`
    + `<span>伺服器累計預期淨得分損失 <b>${(score.loss || 0).toFixed(2)}</b></span>`;
  return el;
}
