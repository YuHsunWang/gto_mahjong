// The two coaches. The player picks one in the lobby; the choice changes the
// pictures and the lines, never a score. Names and lines live only here.

import { COACH_LAYERS } from './coach-layers.js';

const KEY = 'mj-coach';

export const COACHES = [
  {
    id: 'yellow-tit',
    name: '黃山雀',
    lines: {
      greeting: '來，坐這邊，我陪你打。',
      lessons: '挑一課開始吧，看完就上桌試試。',
      best: '漂亮，就是這樣！',
      good: '可以喔，這樣打也很好。',
      inaccuracy: '差一點點而已，看看差在哪裡。',
      mistake: '沒關係，我們回頭再看一次。',
      thinking: '這幾個差不多，選哪個都可以。',
    },
  },
  {
    id: 'long-tailed-tit',
    name: '長尾山雀',
    lines: {
      greeting: '慢慢來，牌不會飛走。',
      lessons: '先看一課。不趕時間。',
      best: '嗯，我也會這樣選。',
      good: '不錯，差別很小。',
      inaccuracy: '差一點。要不要再數一次？',
      mistake: '先別急著往下，再看一眼。',
      thinking: '差不多。選哪個都行。',
    },
  },
];

export function currentCoach() {
  let id = null;
  try { id = localStorage.getItem(KEY); } catch (_) {}
  return COACHES.find((coach) => coach.id === id) || COACHES[0];
}

export function setCoach(id) {
  try { localStorage.setItem(KEY, id); } catch (_) {}
}

// `picture` is the file name of an expression.
export function portraitEl(picture, coach = currentCoach()) {
  const img = document.createElement('img');
  img.className = 'coach-portrait';
  img.alt = '';
  img.width = 384;
  img.height = 384;
  img.dataset.expression = picture;
  img.src = `assets/anime/${coach.id}/${picture}.webp`;
  return img;
}

// Her full figure for the lobby, in painted layers so the hair, sleeves and sash
// sway, she breathes and she blinks. style.css owns the motion.
export function poseEl(coach = currentCoach()) {
  const pose = document.createElement('div');
  pose.className = 'coach-pose';
  pose.dataset.coach = coach.id;
  pose.setAttribute('aria-hidden', 'true');
  const loads = [];
  pose.append(...COACH_LAYERS[coach.id].map((layers, group) => {
    const part = document.createElement('div');
    part.className = group === 1 ? 'pose-body' : 'pose-head';
    part.append(...layers.map(({ name, box, pivot, sway }, index) => {
      const img = document.createElement('img');
      img.alt = '';
      img.dataset.layer = name;
      // The ribbon is tied to the braid, so both keep one rhythm.
      const beat = name === 'braid-ribbon' ? layers.findIndex((layer) => layer.name === 'braid') : index;
      const [left, top, width, height] = box;
      Object.assign(img.style, {
        left: `${left}%`, top: `${top}%`, width: `${width}%`, height: `${height}%`,
        transformOrigin: `${pivot[0]}% ${pivot[1]}%`,
      });
      img.style.setProperty('--sway', `${(sway * (name === 'back-hair' ? .3 : .55)).toFixed(2)}deg`);
      img.style.setProperty('--beat', `${(2.6 + ((beat * 7) % 5) * .35).toFixed(2)}s`);
      img.style.setProperty('--phase', `${(-.7 * (beat + group)).toFixed(1)}s`);
      img.src = `assets/anime/${coach.id}/pose/${name}.webp`;
      loads.push(img.decode());
      return img;
    }));
    return part;
  }));
  // She appears whole, not layer by layer.
  Promise.allSettled(loads).then(() => pose.classList.add('ready'));
  return pose;
}

// Text that breaks between its clauses, never inside one.
export function clauses(text) {
  return text.split(/(?<=，)/).map((clause) => {
    const span = document.createElement('span');
    span.className = 'clause';
    span.textContent = clause;
    return span;
  });
}

export function coachLineEl(key, coach = currentCoach()) {
  const line = document.createElement('p');
  line.className = 'coach-line';
  line.append(...clauses(coach.lines[key]));
  return line;
}

const GRADED = ['best', 'good', 'inaccuracy', 'mistake'];

// The portrait beside a verdict, and her line under it. A pick the model cannot
// rank gets the thinking face.
export function withCoach(el, verdict, lineHost = el) {
  const expression = GRADED.includes(verdict) ? verdict : 'thinking';
  el.classList.add('coach-verdict');
  el.prepend(portraitEl(expression));
  lineHost.append(coachLineEl(expression));
  return el;
}
