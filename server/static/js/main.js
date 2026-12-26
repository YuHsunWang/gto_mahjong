// Hash router + mode home (W3). Screens own the #app root and re-render it.

import { drillScreen } from './quiz.js';
import { attackDefenseScreen } from './attack-defense.js';
import { trainerScreen } from './trainer.js';
import { analyzeScreen, scoreScreen } from './tools.js';
import { lessonsScreen } from './lessons.js';
import { hasLegacyStats } from './stats.js';
import { tileEl } from './tiles.js';
import { schemeToggle } from './scheme.js';
import { dealControls } from './deal.js';
import { lobbyDialog, modeCard, teacherEl } from './lobby.js';

const app = document.getElementById('app');

function tableThemeControl() {
  const label = document.createElement('label');
  label.className = 'theme-control';
  label.append(document.createTextNode('牌桌風格'));
  const select = document.createElement('select');
  ['瓷白', '茶室', '夜藍', '聯名風'].forEach((name, index) => {
    select.add(new Option(name, 'ABCD'[index]));
  });
  select.value = document.documentElement.dataset.tableTheme || 'A';
  select.addEventListener('change', () => {
    let theme = select.value;
    try { localStorage.setItem('mj-table-theme', theme); }
    catch (_) { theme = 'A'; }
    document.documentElement.dataset.tableTheme = theme;
    select.value = theme;
  });
  label.append(select);
  return label;
}

// Lobby order also defines the native keyboard focus order.
const MODES = [
  { hash: '#/trainer', chars: '整場', desc: '打一局，邊打邊學' },
  { hash: '#/quiz', chars: '單手', desc: '只考關鍵一手' },
  { hash: '#/endgame', chars: '殘局', desc: '快摸完了，衝或守' },
  { hash: '#/attack-defense', chars: '攻守', desc: '同一手，攻守各選一張' },
];
const DOCK = [['#/lessons', '教學'], ['#/score', '算台'], ['#/analyze', '打牌分析']];

function homeScreen(root) {
  const bar = document.createElement('header');
  bar.className = 'topbar home-bar';
  const brand = document.createElement('div');
  brand.className = 'home-brand';
  const crest = tileEl(33, { size: 'sm' }); // 中 — drawn, so it renders without emoji fonts
  crest.classList.add('crest');
  const title = document.createElement('h1');
  title.textContent = '台灣麻將教室';
  brand.append(crest, title);

  const lobby = document.createElement('section');
  lobby.className = 'lobby';
  const heading = document.createElement('h2');
  heading.className = 'visually-hidden';
  heading.textContent = '今天練哪一種？';
  const modes = document.createElement('nav');
  modes.className = 'lobby-modes';
  modes.setAttribute('aria-label', '練習模式');
  modes.append(...MODES.map(modeCard));

  const setting = document.createElement('div');
  setting.className = 'home-settings';
  // Other lobby preferences also read storage. A blocked store must still
  // leave the theme control usable with its default A.
  try { setting.append(schemeToggle(() => {})); } catch (_) {}
  setting.append(tableThemeControl(), ...dealControls());
  const details = document.createElement('details');
  details.className = 'lobby-method';
  const summaryEl = document.createElement('summary');
  summaryEl.textContent = '評分方式與限制';
  const footnote = document.createElement('p');
  footnote.className = 'footnote';
  let legacyStats = false;
  try { legacyStats = hasLegacyStats(); } catch (_) {}
  footnote.textContent = '整場、單手和殘局把牌局模擬到結束，依模型的預期淨得分排序；P(胡牌)、P(流局)與胡牌值只作解讀。'
    + '校準資料只來自內建機器人，不代表真人牌局；缺少校準資料時改用簡化估計，牌桌的「分數是怎麼算的」會寫明。'
    + '接近聽牌且評分接近門檻時，模型可能增加模擬次數；標示「邊緣」時，結果仍可能受抽樣影響。'
    + '本桌無花牌。'
    + (legacyStats ? '舊版未標底台的紀錄未計入。' : '');
  details.append(summaryEl, footnote);

  const { aside, picker } = teacherEl();
  const settings = lobbyDialog('settings', '設定', '完成', setting, details);
  const coaches = lobbyDialog('coaches', '換教練', '完成', picker);
  const dock = document.createElement('nav');
  dock.className = 'lobby-dock';
  dock.setAttribute('aria-label', '工具');
  dock.append(...DOCK.map(([hash, name]) => {
    const link = document.createElement('a');
    link.href = hash;
    link.textContent = name;
    return link;
  }), dialogButton('換教練', coaches));
  bar.append(brand, dialogButton('設定', settings));
  lobby.append(heading, aside, modes, dock);
  root.append(bar, lobby, settings, coaches);
}

function dialogButton(name, dialog) {
  const button = document.createElement('button');
  button.type = 'button';
  button.setAttribute('aria-haspopup', 'dialog');
  button.textContent = name;
  button.addEventListener('click', () => dialog.showModal());
  return button;
}

const ROUTES = {
  '': homeScreen,
  '#/': homeScreen,
  '#/quiz': (root) => drillScreen(root, { apiBase: '/api/quiz', mode: 'quiz', title: '單手練習' }),
  '#/endgame': (root) => drillScreen(root, { apiBase: '/api/endgame', mode: 'endgame', title: '殘局練習' }),
  '#/trainer': trainerScreen,
  '#/attack-defense': attackDefenseScreen,
  '#/lessons': lessonsScreen,
  '#/analyze': analyzeScreen,
  '#/score': scoreScreen,
};

const TABLE_ROUTES = ['#/quiz', '#/endgame', '#/trainer', '#/attack-defense'];
const phonePortrait = matchMedia('(max-width: 700px) and (orientation: portrait)');
const phoneScreen = matchMedia('(pointer: coarse) and (max-width: 700px) and (orientation: portrait), (pointer: coarse) and (max-width: 1000px) and (max-height: 560px)');
const rotatePrompt = document.getElementById('rotate-prompt');
let previousFocus = null;

function updateRotationPrompt() {
  const blocked = phonePortrait.matches && !!app.querySelector('.felt');
  if (blocked === !rotatePrompt.hidden) return;
  rotatePrompt.hidden = !blocked;
  app.inert = blocked;
  document.body.classList.toggle('table-portrait', blocked);
  if (blocked) {
    previousFocus = document.activeElement;
    rotatePrompt.focus({preventScroll: true});
  } else if (previousFocus?.isConnected) {
    previousFocus.focus({preventScroll: true});
  }
}
new MutationObserver(updateRotationPrompt).observe(app, {childList: true, subtree: true});
phonePortrait.addEventListener('change', updateRotationPrompt);

let fullscreenGeneration = 0;

async function exitTableFullscreen() {
  fullscreenGeneration += 1;
  try { screen.orientation?.unlock?.(); } catch (_) {}
  try { if (document.fullscreenElement) await document.exitFullscreen(); } catch (_) {}
}

async function enterTableFullscreen() {
  if (!phoneScreen.matches) return;
  const generation = ++fullscreenGeneration;
  try {
    if (!document.fullscreenElement) await document.documentElement.requestFullscreen?.();
    // Leaving the route can overtake the fullscreen request.
    if (generation !== fullscreenGeneration) {
      if (!TABLE_ROUTES.includes(location.hash)) await exitTableFullscreen();
      return;
    }
    await screen.orientation?.lock?.('landscape');
  } catch (_) { /* iOS and denied fullscreen/lock keep the rotate prompt. */ }
}

// Fullscreen must start in the tap handler, before hashchange loses activation.
document.addEventListener('click', (event) => {
  const link = event.target.closest('a');
  if (link ? TABLE_ROUTES.includes(link.hash)
    : TABLE_ROUTES.includes(location.hash) && event.target.closest('#app button')) {
    void enterTableFullscreen();
  }
}, true);

function route() {
  const screen = window.location.hash.startsWith('#/lessons/')
    ? (root) => lessonsScreen(root, window.location.hash.slice('#/lessons/'.length))
    : ROUTES[window.location.hash] || homeScreen;
  app.classList.toggle('app--table', TABLE_ROUTES.includes(window.location.hash));
  app.classList.toggle('app--home', screen === homeScreen);
  if (!TABLE_ROUTES.includes(location.hash)) void exitTableFullscreen();
  app.replaceChildren();
  screen(app);
  updateRotationPrompt();
  window.scrollTo(0, 0);
}

window.addEventListener('hashchange', route);
route();
