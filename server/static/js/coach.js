// The two coaches. The player picks one in the lobby; the choice changes the
// pictures, never a score. Names live only here.

import { COACH_LAYERS } from './coach-layers.js';

const KEY = 'mj-coach';

export const COACHES = [
  {
    id: 'yellow-tit',
    name: '黃山雀',
  },
  {
    id: 'long-tailed-tit',
    name: '長尾山雀',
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

const GRADED = ['best', 'good', 'inaccuracy', 'mistake'];

// The portrait beside a verdict. A pick the model cannot rank gets the thinking face.
export function withCoach(el, verdict) {
  const expression = GRADED.includes(verdict) ? verdict : 'thinking';
  el.classList.add('coach-verdict');
  el.prepend(portraitEl(expression));
  return el;
}
