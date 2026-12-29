// 整場 (trainer): play a full hand with per-decision EV feedback and a
// persistent scorecard. Sessions live server-side; the session id is kept in
// sessionStorage so a page reload resumes the same hand.

import { post, get, showError } from './api.js';
import { portraitEl } from './coach.js';
import { clearNextSeed, nextDeal } from './deal.js';
import {
  afterDiscard, dropDrawnTile, flyOpponentDiscard, flyOwnDiscard, reducedMotion, turnFrames, TURN_MS,
} from './motion.js';
import { joined, taiName, tileEl, tileMark } from './tiles.js';
import { feltEl, handEl, computingEl, DISCARD_HINT, seatRole } from './table.js';
import { reviewRailEl, TIE_LABEL, tileScores, VERDICT_LABELS, publicEvidenceEl } from './feedback.js';
import { record, recordOutcome, summary, handSummary, choiceIsUnresolved } from './stats.js';
import { schemeParams } from './scheme.js';
import { read, write } from './storage.js';

const SESSION_KEY = 'mj-trainer-sid';
const HISTORY_KEY = 'mj-trainer-history';
const SEAT_LABELS = { 0: '莊家', 1: '莊的下家', 2: '莊的對家', 3: '莊的上家' };

const CALL_LABELS = { chi: '吃', pon: '碰', kong: '大明槓' };

function callLabel(option) {
  return CALL_LABELS[option.kind];
}

// The labels below are lists of text and drawn tiles, ready for append().
function kongLabel(option) {
  return [option.kind === 'concealed' ? '暗槓 ' : '加槓 ', tileMark(option.tile)];
}

function optionLabel(decision, choice) {
  const isCall = decision.type === 'call';
  if (choice === null) return [isCall ? '過' : '不槓'];
  const option = decision.options[choice];
  if (!isCall) return kongLabel(option);
  // One tile names a 大明槓 too, as for 暗槓 and 加槓: four overran the phone rail.
  const tiles = option.kind === 'kong' ? option.meld.slice(0, 1) : option.meld;
  return [`${callLabel(option)} `, ...tiles.map(tileMark)];
}

function choiceLabel(decision, feedback) {
  if (feedback.kind === 'discard') return ['你打 ', tileMark(feedback.chosen_tile)];
  return ['你選 ', ...optionLabel(decision, feedback.choice)];
}

function recommendationLabel(decision, grade) {
  const ranked = (grade.ranking_state || 'clear') === 'clear';
  if (grade.kind === 'discard') {
    const pair = grade.top1_vs_top2;
    const tiles = !ranked && pair ? [pair.top_discard, pair.runner_up_discard] : [grade.best.discard];
    return joined(tiles.map((tile) => [tileMark(tile)]), ' ≈ ');
  }
  const tied = grade.indistinguishable_indices;
  const choices = !ranked && tied?.length > 1 ? tied : [grade.best_index];
  return joined(choices.map((choice) => optionLabel(decision, choice)), ' ≈ ');
}

// Same branch order as the server's TrainerOutcome.headline, shortened.
function outcomeTitle(decision) {
  if (decision.outcome === 'draw') return '流局';
  if (decision.human_won) return decision.outcome === 'tsumo' ? '自摸' : '胡牌';
  if (decision.human_dealt_in) return decision.robbed_kong ? '被搶槓' : '放槍';
  return decision.outcome === 'tsumo' ? '對手自摸' : '別家胡牌';
}

export function trainerScreen(root) {
  let state = null; // last server session payload
  let phase = 'boot'; // boot | failed | awaiting | acting | feedback | turns | review
  let frozen = null; // decision being shown during acting/feedback/review
  let feedback = null;
  let history = []; // this hand's graded decisions: { step, decision, feedback }
  let reviewIndex = null;
  let retry = null; // what 再試一次 repeats after a failed start or resume
  // A reply that lands after leaving must not draw over the next screen.
  let left = false;
  window.addEventListener('hashchange', () => {
    left = true;
    // Once the result was on screen this table is over: 開桌 deals the next one.
    // A result still behind the last move's feedback waits for the player.
    if (state?.decision.type === 'outcome' && phase !== 'feedback') write('sessionStorage', SESSION_KEY, '');
  }, { once: true });

  // Kept beside the session id so a reload on the result screen keeps the review.
  function saveHistory() {
    write('sessionStorage', HISTORY_KEY, JSON.stringify({ id: state.session_id, items: history }));
  }

  // A reply can land after the player left and came back, so another screen may
  // have saved decisions of this hand, or started the next one, in the meantime.
  function addToHistory(item) {
    if (read('sessionStorage', SESSION_KEY) !== state.session_id) return;
    const known = [...loadHistory(state.session_id), ...history, item];
    history = [...new Map(known.map((entry) => [entry.step, entry])).values()].sort((a, b) => a.step - b.step);
    saveHistory();
  }

  function loadHistory(sessionId) {
    try {
      const saved = JSON.parse(read('sessionStorage', HISTORY_KEY));
      return saved?.id === sessionId ? saved.items : [];
    } catch {
      return [];
    }
  }

  function header() {
    const bar = document.createElement('div');
    bar.className = 'topbar';
    const back = document.createElement('a');
    back.className = 'back';
    back.href = '#/';
    back.textContent = '‹ 大廳';
    const heading = document.createElement('h1');
    heading.textContent = '整場實戰';
    bar.append(back, heading);
    return bar;
  }

  async function openTable() {
    const { seed, humanSeat } = nextDeal();
    if (await start(seed, humanSeat, 0)) clearNextSeed();
    else retry = openTable; // still holds the chosen number, and clears it once dealt
  }

  // Returns whether this screen now shows the new hand.
  async function start(seed, humanSeat, dealerStreak) {
    phase = 'boot';
    render();
    try {
      state = await post('/api/trainer/new', {
        seed, human_seat: humanSeat, dealer_streak: dealerStreak, ...schemeParams(),
      });
      if (left) return false;
      write('sessionStorage', SESSION_KEY, state.session_id);
      history = [];
      saveHistory();
      if (state.decision.type === 'outcome') recordHand(); // over before your first turn
    } catch (error) {
      if (left) return false;
      showError(error);
      phase = 'failed';
      retry = () => start(seed, humanSeat, dealerStreak);
      render();
      return false;
    }
    playTurns(0);
    return true;
  }

  // The hand's own loss goes in with its result, so an abandoned hand never
  // counts. A lost reply or another tab can leave decisions out of this tab's
  // record; then the loss is unknown and stays out of the average.
  function recordHand() {
    const complete = history.length === state.scorecard?.decisions;
    recordOutcome('trainer', state.session_id, state.scheme.id,
      complete ? handSummary(history.map((item) => item.feedback)).loss : null);
  }

  async function resume() {
    const sessionId = read('sessionStorage', SESSION_KEY);
    if (!sessionId) {
      await openTable();
      return;
    }
    try {
      state = await get(`/api/trainer/${sessionId}`);
      history = loadHistory(state.session_id);
      if (state.decision.type === 'outcome') {
        recordHand();
      }
      // A resumed server decision replaces any rejected in-flight snapshot.
      frozen = null;
      feedback = null;
      phase = 'awaiting';
    } catch (error) {
      if (left) return;
      if (error.status === 404) { // the server no longer has this hand
        write('sessionStorage', SESSION_KEY, '');
        await openTable();
        return;
      }
      showError(error);
      phase = 'failed';
      retry = resume;
    }
    render();
  }

  // Show the opponents' discards since public event `since`, then the decision.
  async function playTurns(since) {
    if (left) return;
    frozen = null;
    feedback = null;
    const frames = reducedMotion() ? [] : turnFrames(state.decision, since);
    if (frames.length) {
      phase = 'turns';
      let skipped = false;
      let wake = null;
      const board = document.createElement('section');
      board.className = 'table-board';
      const controls = document.createElement('div');
      controls.className = 'controls';
      const skip = document.createElement('button');
      skip.className = 'btn';
      skip.textContent = '跳過 ▶';
      skip.addEventListener('click', () => { skipped = true; wake?.(); });
      controls.append(skip);
      for (const [index, { seat, position }] of frames.entries()) {
        const river = position.opponents.find((opponent) => opponent.seat === seat).river;
        const table = feltEl(position, { newRiverFrom: new Map([[seat, river.length - 1]]) });
        board.replaceChildren(table, controls);
        if (index === 0) root.replaceChildren(header(), workspace(board));
        flyOpponentDiscard(table, seat);
        await new Promise((resolve) => { wake = resolve; setTimeout(resolve, TURN_MS); });
        if (left) return;
        if (skipped) break;
      }
    }
    phase = 'awaiting';
    render();
    if (frames.length) dropDrawnTile(root);
  }

  // `from` is where a discarded tile was in the hand.
  async function act(move, computingText, from = null) {
    frozen = state.decision;
    const { step } = state;
    phase = 'acting';
    render(computingText, move);
    flyOwnDiscard(root, from);
    try {
      state = await post(`/api/trainer/${state.session_id}/act`, {
        step, ...move, ...schemeParams(state.scheme.id),
      });
      feedback = state.feedback;
      // 胡／過, and a 大明槓 the model cannot settle, are not graded (no
      // feedback), so they skip the feedback screen.
      if (feedback) {
        record('trainer', feedback, state.scheme.id);
        addToHistory({ step, decision: frozen, feedback });
      }
      if (state.decision.type === 'outcome') {
        recordHand();
      }
      if (!feedback) {
        playTurns(frozen.public_evidence.cutoff);
        return;
      }
      phase = 'feedback';
    } catch (error) {
      showError(error);
      if (error.status === 409) {
        // stale step (e.g. double-tap or another tab advanced): resync
        await resume();
        return;
      }
      phase = 'awaiting';
      frozen = null;
    }
    render();
  }

  function advance() {
    playTurns(frozen.public_evidence?.cutoff ?? 0);
  }

  function review(index) {
    ({ decision: frozen, feedback } = history[index]);
    reviewIndex = index;
    phase = 'review';
    render();
    window.scrollTo(0, 0);
  }

  function handReviewEl() {
    if (!history.length) return null; // hand started before this tab kept a record
    const section = document.createElement('section');
    section.className = 'hand-review';
    section.setAttribute('aria-labelledby', 'hand-review-title');
    const title = document.createElement('h2');
    title.id = 'hand-review-title';
    title.textContent = '本局牌譜';
    const hand = handSummary(history.map((item) => item.feedback));

    const stat = (name, value) => {
      const strong = document.createElement('strong');
      strong.dataset.stat = name;
      strong.textContent = String(value);
      return strong;
    };
    const summaryLine = document.createElement('p');
    summaryLine.className = 'hand-review-summary';
    summaryLine.append(
      '決策 ', stat('decisions', hand.decisions), '｜可排名 ', stat('separable', hand.separable),
      '｜領先或正確 ', stat('leading', hand.counts.best + hand.counts.good),
      '｜品質 ', stat('score', hand.qualityScore === null ? '—' : `${hand.qualityScore}%`),
      '｜預期損失 ', stat('loss', hand.loss.toFixed(2)), ' 分',
    );

    const tally = document.createElement('ul');
    tally.className = 'hand-tally';
    tally.setAttribute('aria-label', '各種評等的次數');
    [
      ['best', VERDICT_LABELS.best, hand.counts.best],
      ['good', VERDICT_LABELS.good, hand.counts.good],
      ['inaccuracy', VERDICT_LABELS.inaccuracy, hand.counts.inaccuracy],
      ['mistake', VERDICT_LABELS.mistake, hand.counts.mistake],
      ['unresolved', '≈ 不計分', hand.unresolved],
    ].forEach(([key, label, count]) => {
      const item = document.createElement('li');
      item.dataset.verdict = key;
      const number = document.createElement('span');
      number.className = `tally-count ${key}`;
      number.textContent = String(count);
      item.append(number, label);
      tally.append(item);
    });

    section.append(title, summaryLine, tally, handReplayEl());
    return section;
  }

  function handReplayEl() {
    let frame = reviewIndex ?? 0;
    let timer = null;
    const last = history.length - 1;
    const replay = document.createElement('div');
    replay.className = 'hand-replay';
    const layout = document.createElement('div');
    layout.className = 'replay-layout';
    const board = document.createElement('div');
    board.className = 'replay-board';
    const card = document.createElement('div');
    card.className = 'replay-card';
    const details = document.createElement('div');
    details.className = 'replay-details';
    details.setAttribute('aria-live', 'polite');
    const progress = document.createElement('p');
    progress.className = 'replay-progress';
    const pill = document.createElement('span');
    const choice = document.createElement('p');
    choice.className = 'replay-choice';
    const recommendation = document.createElement('p');
    recommendation.className = 'replay-recommendation';
    details.append(progress, pill, choice, recommendation);

    function replayButton(label, onClick) {
      const button = document.createElement('button');
      button.type = 'button';
      button.className = 'btn';
      button.textContent = label;
      button.addEventListener('click', onClick);
      return button;
    }

    const explain = replayButton('看解說', () => {
      pause();
      review(frame);
    });
    explain.classList.add('replay-explain');
    card.append(details);
    layout.append(board, card);

    const controls = document.createElement('div');
    controls.className = 'controls replay-controls';
    const prev = replayButton('上一手', () => jump(frame - 1));
    const next = replayButton('下一手', () => jump(frame + 1));
    const play = replayButton('播放', () => {
      if (timer !== null) {
        pause();
        return;
      }
      if (frame === last) return;
      play.textContent = '暫停';
      timer = setInterval(() => {
        if (!replay.isConnected) {
          pause();
          return;
        }
        showFrame(frame + 1);
      }, 1500);
    });
    controls.append(prev, play, next, explain);

    const timeline = document.createElement('div');
    timeline.className = 'replay-timeline';
    timeline.setAttribute('role', 'group');
    timeline.setAttribute('aria-label', '牌譜時間軸');
    const verdicts = history.map(({ feedback: grade }) => choiceIsUnresolved(grade) ? 'unresolved' : grade.verdict);
    const verdictText = (index) => (verdicts[index] === 'unresolved'
      ? TIE_LABEL : VERDICT_LABELS[verdicts[index]] || verdicts[index]);
    const cells = verdicts.map((verdict, index) => {
      const cell = replayButton(String(index + 1), () => jump(index));
      cell.className = `replay-cell ${verdict}`;
      cell.setAttribute('aria-label', `第 ${index + 1} 手，${verdictText(index)}`);
      return cell;
    });
    timeline.append(...cells);
    replay.append(layout, controls, timeline);
    replay.addEventListener('keydown', (event) => {
      if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
      event.preventDefault();
      jump(frame + (event.key === 'ArrowLeft' ? -1 : 1));
    });

    function pause() {
      clearInterval(timer);
      timer = null;
      play.textContent = '播放';
    }

    function jump(index) {
      if (index < 0 || index > last) return;
      pause();
      if (index !== frame) showFrame(index);
    }

    function showFrame(index) {
      cells[frame].removeAttribute('aria-current');
      frame = index;
      cells[frame].setAttribute('aria-current', 'step');
      const { decision, feedback: grade } = history[frame];
      const previous = frame > 0 ? history[frame - 1].decision.position : null;
      // A claimed discard is popped from its river (_apply_call), so a seat's
      // river can shrink and regrow; new tiles start where it stops matching.
      // ponytail: a claimed tile replaced by an identical tile reads as old.
      const current = new Map((decision.position.opponents || []).map(({ seat, river }) => [seat, river || []]));
      const newRiverFrom = new Map(previous
        ? (previous.opponents || []).map(({ seat, river = [] }) => {
          const now = current.get(seat) || [];
          let same = 0;
          while (same < river.length && same < now.length
            && river[same].tile === now[same].tile && river[same].origin === now[same].origin) same += 1;
          return [seat, same];
        })
        : []);
      const isCall = grade.kind === 'call';
      const cut = grade.kind === 'discard' ? grade.chosen_tile
        : grade.kind === 'kong' ? decision.options[grade.choice]?.tile : null;
      const table = feltEl(decision.position, {
        offeredFrom: isCall ? decision.discarder : null,
        offeredTileChosen: isCall && grade.choice !== null,
        newRiverFrom,
        handOptions: { drawnTile: isCall ? null : decision.position.drawn_tile, marks: { cut } },
      });
      const focused = board.contains(document.activeElement);
      board.replaceChildren(table);
      if (focused) table.focus({ preventScroll: true });
      const verdict = verdicts[frame];
      progress.textContent = `第 ${frame + 1} / ${history.length} 手`;
      pill.className = `replay-pill ${verdict}`;
      pill.textContent = verdictText(frame);
      choice.replaceChildren(...choiceLabel(decision, grade));
      recommendation.replaceChildren('模型建議：', ...recommendationLabel(decision, grade));
      prev.setAttribute('aria-disabled', String(frame === 0));
      next.setAttribute('aria-disabled', String(frame === last));
      play.setAttribute('aria-disabled', String(frame === last));
      if (frame === last) pause();
    }

    showFrame(frame);
    return replay;
  }

  function workspace(board, grade = null, choiceText = null, answers = null) {
    const shell = document.createElement('div');
    shell.className = 'table-workspace';
    const rail = reviewRailEl({
      grade,
      session: summary('trainer', state.scheme.id),
      chosenTile: grade?.chosen_tile ?? grade?.chosen?.discard ?? null,
      choiceText,
      answers,
      seed: state.seed,
      metadata: state,
    });
    // The record already holds every discard, so it waits until the last one is shown.
    if (phase !== 'turns') {
      rail.querySelector('.rail-folds').append(publicEvidenceEl(frozen || state.decision));
    }
    shell.append(board, rail);
    return shell;
  }

  function failedScreen() {
    const wrap = document.createElement('div');
    wrap.className = 'controls';
    const button = document.createElement('button');
    button.className = 'btn primary';
    button.textContent = '再試一次';
    button.addEventListener('click', () => retry());
    wrap.append('牌局載入失敗', button);
    return wrap;
  }

  function optionButtons(decision, ...question) {
    const bar = document.createElement('div');
    bar.className = 'callbar';
    const prompt = document.createElement('p');
    prompt.append(...question);
    bar.append(prompt);
    const isCall = decision.type === 'call';
    decision.options.forEach((option, index) => {
      const button = document.createElement('button');
      button.className = 'call-btn';
      const name = document.createElement('span');
      name.append(...(isCall ? [callLabel(option)] : kongLabel(option)));
      button.append(name);
      if (isCall) {
        const preview = document.createElement('span');
        preview.className = 'preview';
        option.meld.forEach((tile) => preview.append(tileEl(tile, { size: 'sm' })));
        button.append(preview);
      }
      button.addEventListener('click', () => act(
        { action: decision.type, option: index },
        '評分中…',
      ));
      bar.append(button);
    });
    const pass = document.createElement('button');
    pass.className = 'call-btn pass';
    pass.textContent = isCall ? '過' : '不槓';
    pass.addEventListener('click', () => act(
      { action: decision.type, option: null },
      '評分中…',
    ));
    bar.append(pass);
    return bar;
  }

  // 胡／過 (#136). The pass button's price is stated because it cannot be taken back.
  function winButtons(decision) {
    const bar = document.createElement('div');
    bar.className = 'callbar';
    const prompt = document.createElement('p');
    prompt.append(`${seatRole(decision.discarder, decision.position.seat)}打出 `, tileMark(decision.offered_tile));
    bar.append(prompt);
    [['胡', 0, 'call-btn'], ['過', null, 'call-btn pass']].forEach(([label, option, cls]) => {
      const button = document.createElement('button');
      button.className = cls;
      button.textContent = label;
      button.addEventListener('click', () => act({ action: 'win', option }, option === 0 ? '胡牌中…' : '繼續中…'));
      bar.append(button);
    });
    const rule = document.createElement('small');
    rule.className = 'callbar-note';
    rule.textContent = '過水後，下次出牌前不能胡這張';
    bar.append(rule);
    return bar;
  }

  // The choices of a call or kong for the coach, highest estimate first. An
  // offered 大明槓 the player did not take has no estimate and no row.
  function answerRows(decision) {
    return [null, ...decision.options.keys()].map((index) => ({
      index,
      ev: index === null ? feedback.pass_ev : feedback.option_evs[index],
      label: () => optionLabel(decision, index),
    })).filter(({ ev }) => ev !== null).sort((a, b) => b.ev - a.ev);
  }

  function outcomeScreen(decision) {
    const wrap = document.createElement('section');
    wrap.className = 'outcome';
    const body = document.createElement('div');
    body.className = 'outcome-body';
    const head = document.createElement('div');
    head.className = 'outcome-head';
    const headline = document.createElement('h2');
    headline.className = 'headline';
    headline.textContent = outcomeTitle(decision);
    const points = decision.point_delta;
    const delta = document.createElement('span');
    delta.className = `delta ${points > 0 ? 'win' : points < 0 ? 'lose' : ''}`;
    delta.textContent = `${points > 0 ? '+' : points < 0 ? '−' : ''}${Math.abs(points)} 分`;
    head.append(headline, delta);

    // Seats named from the player's chair: play order runs 你, 下家, 對家, 上家.
    const seatName = (seat) => ['你', '下家', '對家', '上家'][(seat - state.human_seat + 4) % 4];
    const story = document.createElement('p');
    story.className = 'outcome-line';
    if (decision.winning_tile == null) {
      story.textContent = `${seatName(decision.winner)}胡牌`;
    } else if (decision.outcome === 'tsumo') {
      story.append(`${seatName(decision.winner)}自摸`, tileMark(decision.winning_tile));
    } else {
      story.append(`${seatName(decision.winner)}胡${seatName(decision.discarder)}${
        decision.robbed_kong ? '加槓' : '打'}的`, tileMark(decision.winning_tile));
    }
    if (decision.winner != null) head.append(story);
    body.append(head);

    const facts = [];
    if (decision.winner_hand && decision.score) {
      body.append(handEl(decision.winner_hand, {
        drawnTile: decision.winning_tile,
        melds: decision.winner_melds,
        meldDetails: decision.winner_meld_details,
        kongDetails: decision.winner_kong_details,
        ownerSeat: decision.winner,
        viewerSeat: state.human_seat,
      }));
      const items = decision.score.items.map((item) => `${taiName(item.name)} ${item.tai} 台`);
      if (items.length) facts.push(items.join('、'));
      facts.push(`共 ${decision.score.total_tai} 台，牌值 ${decision.score.value} 分`);
    }
    if (state.migi_declared) facts.push('已報聽');
    if (decision.dealer_streak_in) facts.push(`本局連 ${decision.dealer_streak_in}`);
    if (decision.next_human_seat !== state.human_seat) {
      facts.push(`下局你是${SEAT_LABELS[decision.next_human_seat]}`);
    } else if (decision.next_dealer_streak) {
      facts.push(`下局連 ${decision.next_dealer_streak} 拉 ${decision.next_dealer_streak}`);
    } else {
      facts.push('下局連莊歸零');
    }
    const next = document.createElement('p');
    next.className = 'nexthand';
    next.textContent = facts.join('｜');
    body.append(next);

    const controls = document.createElement('div');
    controls.className = 'controls';
    const again = document.createElement('button');
    again.className = 'btn primary slab';
    again.textContent = '再來一局';
    again.addEventListener('click', () => start(state.seed + 1, decision.next_human_seat, decision.next_dealer_streak));
    const quit = document.createElement('button');
    quit.className = 'btn';
    quit.textContent = '結束';
    quit.addEventListener('click', () => {
      write('sessionStorage', SESSION_KEY, '');
      window.location.hash = '#/';
    });
    controls.append(again, quit);
    // She smiles for the player's own win only.
    wrap.append(portraitEl(decision.human_won ? 'best' : 'good'), body, controls);
    return wrap;
  }

  function decisionScreen(decision) {
    const board = document.createElement('section');
    board.className = 'table-board';
    if (decision.type === 'discard') {
      const hint = document.createElement('div');
      hint.className = 'hand-hint';
      hint.textContent = DISCARD_HINT;
      board.append(feltEl(decision.position, {
        handOptions: {
          onDiscard: (tile, from) => act({ action: 'discard', tile }, ['你打 ', tileMark(tile), '，評分中…'], from),
        },
      }), hint);
    } else if (decision.type === 'kong') {
      board.append(feltEl(decision.position), optionButtons(decision));
    } else if (decision.type === 'win') {
      board.append(feltEl(decision.position, {
        offeredFrom: decision.discarder,
        handOptions: { drawnTile: null },
      }), winButtons(decision));
    } else if (decision.type === 'call') {
      board.append(feltEl(decision.position, {
        offeredFrom: decision.discarder,
        handOptions: { drawnTile: null },
      }), optionButtons(decision, `${seatRole(decision.discarder, decision.position.seat)}打出 `, tileMark(decision.offered_tile)));
    }
    return workspace(board);
  }

  function feedbackScreen() {
    const decision = frozen;
    const board = document.createElement('section');
    board.className = 'table-board';
    const choiceText = choiceLabel(decision, feedback);
    if (phase === 'review') choiceText.unshift(`第 ${reviewIndex + 1} 手，`);

    if (feedback.kind === 'discard') {
      const state = feedback.ranking_state || 'clear';
      const topGap = feedback.top1_vs_top2;
      board.append(feltEl(decision.position, {
        handOptions: {
          marks: {
            cut: feedback.chosen_tile,
            modelLeader: state === 'clear' ? feedback.best.discard : null,
            indistinguishable: state === 'clear' || !topGap
              ? []
              : [topGap.top_discard, topGap.runner_up_discard],
            scores: tileScores(feedback, feedback.chosen_tile),
          },
        },
      }));
    } else {
      const isCall = feedback.kind === 'call';
      board.append(feltEl(decision.position, {
        offeredFrom: isCall ? decision.discarder : null,
        handOptions: { drawnTile: isCall ? null : decision.position.drawn_tile },
      }));
    }

    if (phase === 'feedback' && state.migi_declared) {
      const notice = document.createElement('div');
      notice.className = 'hand-hint';
      notice.setAttribute('role', 'status');
      notice.textContent = '已自動報聽，之後摸切';
      board.append(notice);
    }
    const controls = document.createElement('div');
    controls.className = 'controls';
    const next = document.createElement('button');
    next.className = 'btn primary';
    if (phase === 'review') next.textContent = '‹ 回結果';
    else next.textContent = state.decision.type === 'outcome' ? '看結果 ▶' : '下一手 ▶';
    next.addEventListener('click', advance);
    controls.append(next);
    board.append(controls);
    return workspace(board, feedback, choiceText, feedback.kind === 'discard' ? null : answerRows(decision));
  }

  // Grading usually finishes while the player is still thinking, so the
  // coach only appears if the wait outlasts a short delay (no flash).
  function thinkingEl(text) {
    const el = computingEl(text);
    el.prepend(portraitEl('thinking'));
    el.classList.add('computing--coach');
    return el;
  }

  function render(computingText, move) {
    if (left) return;
    root.replaceChildren(header());
    if (phase === 'boot') {
      root.append(computingEl('載入中…'));
      return;
    }
    if (phase === 'failed') {
      root.append(failedScreen());
      return;
    }
    if (phase === 'acting') {
      const decision = frozen;
      const board = document.createElement('section');
      board.className = 'table-board';
      const offered = decision.type === 'call' || decision.type === 'win';
      const table = move?.action === 'discard' ? afterDiscard(decision.position, move.tile) : decision.position;
      board.append(feltEl(table, {
        offeredFrom: offered ? decision.discarder : null,
        handOptions: { drawnTile: offered ? null : table.drawn_tile },
      }), thinkingEl(computingText || '評分中…'));
      root.append(workspace(board));
      return;
    }
    if (phase === 'feedback' || phase === 'review') {
      root.append(feedbackScreen());
      return;
    }
    // awaiting: render the server's current decision (or the outcome)
    if (state.decision.type === 'outcome') {
      root.append(outcomeScreen(state.decision));
      const handReview = handReviewEl();
      if (handReview) root.append(handReview);
      if (reviewIndex !== null) root.querySelector('.replay-explain')?.focus();
      reviewIndex = null;
    } else {
      root.append(decisionScreen(state.decision));
    }
  }

  resume();
}
