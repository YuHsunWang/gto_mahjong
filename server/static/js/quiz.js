// 單手 (quiz) and 殘局 (endgame): one seeded position and one graded discard.

import { post, showError, randomSeed } from './api.js';
import { afterDiscard, flyOwnDiscard } from './motion.js';
import { feltEl, computingEl, DISCARD_HINT } from './table.js';
import { tileMark } from './tiles.js';
import { reviewRailEl, tileScores } from './feedback.js';
import { record, summary } from './stats.js';
import { schemeParams } from './scheme.js';

const TAG_LABELS = { attack: '進攻題', defense: '防守題' };

// Questions are numbered; leaving and coming back goes on from the last one
// answered, so none repeats before the whole set has been seen.
const nextKey = (mode) => `mj-next-question-${mode}`;

function nextQuestion(mode) {
  try { return Number(localStorage.getItem(nextKey(mode))) || randomSeed(); } catch { return randomSeed(); }
}

function rememberAnswered(mode, number) {
  try { localStorage.setItem(nextKey(mode), String(number + 1)); } catch { /* starts at random next time */ }
}

export function drillScreen(root, { apiBase, mode, title }) {
  const scheme = schemeParams(); // chosen in the lobby, fixed until you leave
  let seed = null;
  let position = null;
  let tag = null;
  let phase = 'idle'; // idle | generating | awaiting | grading | feedback
  let gradeResult = null;
  let chosenTile = null;
  let metadata = null;
  let requestId = 0;
  // A reply that lands after leaving must not draw over the next screen.
  window.addEventListener('hashchange', () => { requestId += 1; }, { once: true });

  function header() {
    const bar = document.createElement('div');
    bar.className = 'topbar';
    const back = document.createElement('a');
    back.className = 'back';
    back.href = '#/';
    back.textContent = '‹ 大廳';
    const heading = document.createElement('h1');
    heading.textContent = title;
    // The tag is the model's reading, so it waits for the answer.
    if (tag && phase === 'feedback') {
      const chip = document.createElement('span');
      chip.className = `tag-chip ${tag}`;
      chip.textContent = TAG_LABELS[tag];
      heading.append(chip);
    }
    bar.append(back, heading);
    return bar;
  }

  async function generate(requestedSeed) {
    const ownRequestId = ++requestId;
    phase = 'generating';
    seed = requestedSeed;
    position = null;
    tag = null;
    gradeResult = null;
    chosenTile = null;
    render();
    try {
      const body = await post(`${apiBase}/new`, { seed: requestedSeed, ...scheme });
      if (ownRequestId !== requestId) return;
      position = body.position;
      metadata = body;
      seed = position.seed;
      tag = body.tag || null;
      phase = 'awaiting';
    } catch (error) {
      if (ownRequestId !== requestId) return;
      showError(error);
      phase = 'idle';
    }
    render();
  }

  async function gradeTile(tile, from) {
    const ownRequestId = ++requestId;
    phase = 'grading';
    chosenTile = tile;
    render();
    flyOwnDiscard(root, from);
    try {
      const body = await post(`${apiBase}/grade`, { seed, tile, ...scheme });
      if (ownRequestId !== requestId) return;
      gradeResult = body.grade;
      metadata = body;
      record(mode, gradeResult, body.scheme.id);
      rememberAnswered(mode, seed);
      phase = 'feedback';
    } catch (error) {
      if (ownRequestId !== requestId) return;
      showError(error);
      phase = 'awaiting';
    }
    render();
  }

  function controls() {
    const row = document.createElement('div');
    row.className = 'controls';
    const next = document.createElement('button');
    next.className = phase === 'feedback' ? 'btn primary' : 'btn';
    next.textContent = phase === 'feedback' ? '下一題 ▶' : '換一題';
    next.addEventListener('click', () => generate(seed === null ? nextQuestion(mode) : seed + 1));
    row.append(next);
    if (phase === 'feedback') {
      const retry = document.createElement('button');
      retry.className = 'btn';
      retry.textContent = '重出這題';
      retry.addEventListener('click', () => generate(seed));
      row.append(retry);
    }
    return row;
  }

  function hint(text) {
    const el = document.createElement('div');
    el.className = 'hand-hint';
    el.textContent = text;
    return el;
  }

  function workspace(board, grade = null) {
    const shell = document.createElement('div');
    shell.className = 'table-workspace';
    const session = summary(mode, metadata?.scheme?.id);
    shell.append(board, reviewRailEl({
      grade,
      session,
      chosenTile,
      seed,
      metadata,
      playsHands: false,
    }));
    return shell;
  }

  function render() {
    root.replaceChildren(header());

    if (phase === 'generating') {
      root.append(computingEl('出題中…'));
      return;
    }
    if (phase === 'idle') {
      root.append(hint('這題沒有出成功。'), controls());
      return;
    }

    const board = document.createElement('section');
    board.className = 'table-board';

    if (phase === 'awaiting') {
      board.append(feltEl(position, {
        handOptions: { onDiscard: gradeTile },
      }));
      board.append(
        hint(DISCARD_HINT),
        controls(),
      );
      root.append(workspace(board));
      return;
    }

    if (phase === 'grading') {
      board.append(feltEl(afterDiscard(position, chosenTile)));
      board.append(computingEl(['你打 ', tileMark(chosenTile), '，評分中…']));
      root.append(workspace(board));
      return;
    }

    if (phase === 'feedback' && gradeResult) {
      const state = gradeResult.ranking_state || 'clear';
      const topGap = gradeResult.top1_vs_top2;
      const indistinguishable = state === 'clear' || !topGap
        ? []
        : [topGap.top_discard, topGap.runner_up_discard];
      board.append(feltEl(position, {
        handOptions: {
          marks: {
            cut: chosenTile,
            modelLeader: state === 'clear' ? gradeResult.best.discard : null,
            indistinguishable,
            scores: tileScores(gradeResult, chosenTile),
          },
        },
      }));
      board.append(controls());
      root.append(workspace(board, gradeResult));
    }
  }

  generate(nextQuestion(mode));
}
