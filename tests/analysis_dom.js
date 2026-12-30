class Element {
  constructor() { this.children = []; this.textContent = ''; this.dataset = {}; this.classList = { add() {} }; }
  append(...children) { this.children.push(...children); }
  prepend() {}
  setAttribute() {}
  // The drawing has no text; each drawn tile keeps its name beside it.
  get content() { return { firstElementChild: new Element() }; }
}
globalThis.document = {
  createElement: () => new Element(),
  documentElement: { hasAttribute: () => false, dataset: {} },
  head: new Element(),
  body: new Element(),
};
export const text = (node) => (typeof node === 'string' ? node : node.textContent + node.children.map(text).join(''));
