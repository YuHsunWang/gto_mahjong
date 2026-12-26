// The two coaches. The player picks one in the lobby; the choice changes the
// pictures and the lines, never a score. Names and lines live only here.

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

// `picture` is a file name: the lobby pose `coach`, or one of the expressions.
export function portraitEl(picture, coach = currentCoach()) {
  const img = document.createElement('img');
  const pose = picture === 'coach';
  img.className = 'coach-portrait';
  img.alt = '';
  img.width = pose ? 887 : 384;
  img.height = pose ? 1774 : 384;
  img.dataset.expression = picture;
  img.src = `assets/anime/${coach.id}/${picture}.webp`;
  return img;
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
