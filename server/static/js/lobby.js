import { COACHES, clauses, coachLineEl, currentCoach, portraitEl, setCoach } from './coach.js';
import { tileEl } from './tiles.js';

const ICONS = {
  count: '<rect x="5" y="3" width="22" height="26" rx="4"/><path d="M10 9h12M10 15h2m8 0h2m-12 5h2m8 0h2m-12 5h2m8 0h2"/>',
  chart: '<path d="M5 4v23h23M11 22v-6m7 6V9m7 13V4"/>',
};
const chevron = '<svg class="lobby-chevron" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m9 5 7 7-7 7" stroke-linecap="round" stroke-linejoin="round"/></svg>';
const icon = name => `<span class="lobby-icon"><svg viewBox="0 0 32 32" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICONS[name]}</svg></span>`;

// One scene per mode, in lobby order: a drawn prop, real tiles, or both.
const SCENES = [
  { tiles: [18, 4, 9] },
  { tiles: [18] },
  { // hourglass
    prop: '<path d="M24 18h46C70 41 50 42 50 49s20 10 20 33H24c0-23 20-26 20-33S24 41 24 18Z" fill="#d5f5fc"/><path d="M30 30h34L47 46Zm0 49 17-15 17 15Z" fill="#ffbe43" stroke="none"/><path d="M47 42v24" stroke="#cc8a21" stroke-dasharray="3 4"/><rect x="18" y="12" width="58" height="8" rx="4"/><rect x="18" y="80" width="58" height="8" rx="4"/>',
    tiles: [32],
  },
  { // shield
    prop: '<path d="M49 8q14 12 33 13v25q0 26-33 43-33-17-33-43V21Q35 20 49 8Z"/><path d="M49 17q14 10 25 10v19q0 21-25 34-25-13-25-34V27Q35 27 49 17Z" fill="#43618a"/><path d="M49 22v53Q28 62 28 46V31Z" fill="#77b6cd" stroke="none"/><path d="m49 28 5 14 11 5-11 5-5 14-5-14-11-5 11-5Z" stroke="none"/>',
    tiles: [33],
  },
  { // open book
    prop: '<path d="M5 32q26-6 45 4 19-10 45-4v47q-25-4-45 5-20-9-45-5Z" fill="#567a85"/><path d="M9 23q19-6 41 6 22-12 41-6v48q-21-6-41 6-20-12-41-6Z" fill="#fff9de"/><path d="M50 30v47M17 35l24 4m-24 6 24 4m-24 6 13 2m31-18 21-4m-21 14 21-4" fill="none"/><path d="M65 55v30l6-6 6 4V53Z" fill="#ee765f"/>',
    tiles: [],
  },
];

function sceneEl({ prop, tiles }) {
  const art = document.createElement('div');
  art.className = 'lobby-art';
  art.setAttribute('aria-hidden', 'true');
  const drawing = document.createElement('div');
  drawing.className = 'lobby-drawing';
  if (prop) drawing.innerHTML = `<svg viewBox="0 0 100 100" fill="#ffda77" stroke="#263751" stroke-width="3" stroke-linejoin="round" stroke-linecap="round">${prop}</svg>`;
  drawing.append(...tiles.map((tile) => tileEl(tile, { size: 'sm' })));
  art.append(drawing);
  return art;
}

function descEl(text) {
  const desc = document.createElement('span');
  desc.className = 'lobby-desc';
  desc.append(...clauses(text));
  return desc;
}

export function modeCard(mode, index, progress) {
  const link = document.createElement('a');
  link.className = 'lobby-card';
  link.href = mode.hash;
  link.append(sceneEl(SCENES[index]));
  const copy = document.createElement('span');
  copy.className = 'lobby-card-copy';
  const name = document.createElement('span');
  name.className = 'lobby-name';
  name.textContent = mode.chars;
  name.insertAdjacentHTML('beforeend', chevron);
  copy.append(name, descEl(mode.desc));
  if (progress) {
    const stats = document.createElement('span');
    stats.className = progress === '還沒練過' ? 'lobby-progress' : 'lobby-progress played';
    stats.textContent = progress;
    copy.append(stats);
  }
  link.append(copy);
  return link;
}

export function toolCard(hash, name, desc, symbol) {
  const link = document.createElement('a');
  link.className = 'lobby-tool';
  link.href = hash;
  link.innerHTML = icon(symbol);
  const copy = document.createElement('span');
  copy.className = 'lobby-tool-copy';
  const title = document.createElement('strong');
  title.textContent = name;
  copy.append(title, descEl(desc));
  link.append(copy);
  link.insertAdjacentHTML('beforeend', chevron);
  return link;
}

// The coach stands in her own column; the card at her feet is where the player
// swaps her for the other one.
export function teacherEl() {
  const aside = document.createElement('aside');
  aside.className = 'teacher';
  const card = document.createElement('div');
  card.className = 'teacher-card';
  const picker = document.createElement('fieldset');
  picker.className = 'coach-picker';
  const legend = document.createElement('legend');
  legend.className = 'visually-hidden';
  legend.textContent = '選一位教練';
  picker.append(legend, ...COACHES.map((coach) => {
    const label = document.createElement('label');
    const radio = document.createElement('input');
    radio.type = 'radio';
    radio.name = 'coach';
    radio.value = coach.id;
    radio.className = 'visually-hidden';
    radio.checked = coach === currentCoach();
    radio.addEventListener('change', () => {
      setCoach(coach.id);
      show(coach);
    });
    const name = document.createElement('span');
    name.textContent = coach.name;
    label.append(radio, portraitEl('greeting', coach), name);
    return label;
  }));

  const line = coachLineEl('greeting');
  let pose = portraitEl('coach');
  function show(coach) {
    line.replaceChildren(...clauses(coach.lines.greeting));
    const next = portraitEl('coach', coach);
    pose.replaceWith(next);
    pose = next;
  }
  card.append(line, picker);
  aside.append(pose, card);
  return aside;
}
