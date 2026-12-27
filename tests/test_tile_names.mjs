// Tiles named in prose are drawn, not spelled. Run: node --test tests/test_tile_names.mjs
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';

class Element {
  constructor() { this.children = []; this.textContent = ''; this.dataset = {}; }
  append(...children) { this.children.push(...children); }
  prepend() {}
  setAttribute() {}
  get content() { return { firstElementChild: new Element() }; }
}
globalThis.document = {
  createElement: () => new Element(),
  documentElement: { hasAttribute: () => false, dataset: {} },
  head: new Element(), body: new Element(),
};
const { tileProse } = await import('../server/static/js/tiles.js');

// A drawn tile becomes its name in brackets; words stay as they are.
const read = (text) => tileProse(text).map((part) => (typeof part === 'string' ? part : `[${part.title}]`)).join('');

test('every way a tile is named in prose is drawn', () => {
  assert.equal(read('打九萬，聽四五六條。'), '打[九萬]，聽[四條][五條][六條]。');
  assert.equal(read('手上 4555 條和東風'), '手上 [四條][五條][五條][五條]和[東]');
  assert.equal(read('best=3m, 7z'), 'best=[三萬], [中]');
});

test('ordinary words and numbers are left alone', () => {
  for (const text of ['三家都打過，機率約 13%，共 9 張。', '你坐東家，莊家連 3 拉 3。', 'sims=600 p=0.05', '']) {
    assert.equal(read(text), text);
  }
});

test('a drawn tile still carries its name for screen readers and copying', () => {
  const [, tile] = tileProse('打九萬');
  assert.equal(tile.children.find((child) => child.className === 'visually-hidden').textContent, '九萬');
});

test('no lesson spells out a tile', () => {
  const lessons = JSON.parse(readFileSync(new URL('../data/reference/lessons/lessons.json', import.meta.url), 'utf8'));
  let drawn = 0;
  for (const lesson of lessons) {
    for (const text of [lesson.subtitle ?? '', lesson.question, lesson.answer, ...lesson.points, ...(lesson.options ?? []).map((o) => o.label)]) {
      const parts = tileProse(text);
      drawn += parts.filter((part) => typeof part !== 'string').length;
      assert.doesNotMatch(parts.filter((part) => typeof part === 'string').join('|'), /[一二三四五六七八九\d] ?[萬筒條]/, lesson.id);
    }
  }
  assert.ok(drawn > 50, `only ${drawn} tiles drawn`);
});
