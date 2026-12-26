import { COACHES, clauses, coachLineEl, currentCoach, portraitEl, setCoach } from './coach.js';
import { tileEl } from './tiles.js';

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

function textEl(className, text) {
  const span = document.createElement('span');
  span.className = className;
  span.textContent = text;
  return span;
}

function showProgress(el, text) {
  el.textContent = text;
  el.classList.toggle('played', text !== '還沒練過');
}

// `progress` is a function, so a new stake can refresh the line in place.
export function modeCard(mode, index, progress) {
  const link = document.createElement('a');
  link.className = 'lobby-card';
  link.href = mode.hash;
  const copy = document.createElement('span');
  copy.className = 'lobby-card-copy';
  const stats = textEl('lobby-progress', '');
  const refresh = () => showProgress(stats, progress());
  refresh();
  copy.append(textEl('lobby-name', mode.chars), descEl(mode.desc), stats);
  link.append(sceneEl(SCENES[index]), copy);
  if (index === 0) link.append(textEl('lobby-start', '開桌'));
  return { link, refresh };
}

// A native modal: Esc, the back gesture, a tap outside or the button closes it.
export function lobbyDialog(id, title, doneLabel, ...content) {
  const dialog = document.createElement('dialog');
  dialog.className = 'lobby-dialog';
  dialog.setAttribute('aria-labelledby', `${id}-title`);
  dialog.setAttribute('closedby', 'any');
  const heading = document.createElement('h2');
  heading.id = `${id}-title`;
  heading.textContent = title;
  const form = document.createElement('form');
  form.method = 'dialog';
  const done = document.createElement('button');
  done.className = 'btn primary';
  done.textContent = doneLabel;
  form.append(done);
  dialog.append(heading, ...content, form);
  if (!('closedBy' in HTMLDialogElement.prototype)) {
    dialog.addEventListener('click', (event) => {
      if (event.target !== dialog) return;
      const box = dialog.getBoundingClientRect();
      const inside = event.clientX >= box.left && event.clientX <= box.right
        && event.clientY >= box.top && event.clientY <= box.bottom;
      if (!inside) dialog.close();
    });
  }
  return dialog;
}

// The coach on the veranda, and the picker that swaps her for the other one.
export function teacherEl() {
  const aside = document.createElement('aside');
  aside.className = 'teacher';
  const line = coachLineEl('greeting');
  let pose = portraitEl('coach');
  aside.append(pose, line);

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
      line.replaceChildren(...clauses(coach.lines.greeting));
      const next = portraitEl('coach', coach);
      pose.replaceWith(next);
      pose = next;
    });
    const name = document.createElement('span');
    name.textContent = coach.name;
    label.append(radio, portraitEl('greeting', coach), name);
    return label;
  }));
  return { aside, picker };
}
