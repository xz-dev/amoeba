// Run the offline demo with a DOM stub. This does not test browser rendering.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const html = fs.readFileSync(`${__dirname}/demo.html`, 'utf8');
const items = {};
function element() {
  return {
    children: [],
    append(child) { this.children.push(child); },
    replaceChildren(...children) { this.children = children; },
    setAttribute(key, value) { this[key] = value; },
  };
}
for (const [, id] of html.matchAll(/\bid="(.*?)"/g)) items[id] = element();
const context = vm.createContext({
  Option: class { constructor(text, value) { this.value = value; } },
  document: { createElement: element, getElementById: id => items[id] },
});
for (const [, script] of html.matchAll(/<script>([\s\S]+?)<\/script>/g)) {
  vm.runInContext(script, context);
}
assert(items.verdict.textContent.endsWith('0'));
items.step.onclick();
assert.equal(items.verdict.className, 'bad');
items.tabs.children[1].onclick();
items.step.onclick();
items.step.onclick();
assert(items.memo.textContent.includes('重试 1 次'));
items.step.onclick();
assert(items.memo.textContent.includes('重试 0 次'));

let count = 0;
for (let calls = 1; calls <= 3; calls++) {
  // Drop the leading 1 to enumerate all binary words of length 0 through 9.
  for (let n = 1; n < 1024; n++) {
    const edits = [...n.toString(2).slice(1)].map(bit => bit === '0' ? -1 : 1);
    const { possible, choices, i } = context.review(3, calls, edits);
    assert(choices.includes(i === 0 ? 1 : 0));
    assert(possible.length && possible.every(c => i <= c && c <= i + 1));
    count++;
  }
}
console.log('DOM stub and TTS histories passed:', count);
