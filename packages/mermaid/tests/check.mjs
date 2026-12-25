// bun --no-install packages/mermaid/tests/check.mjs PREPARED_DIR FILE.mmd [...]
import assert from 'node:assert/strict';
import { resolve } from 'node:path';

const [prepared, ...files] = Bun.argv.slice(2);
assert.ok(files.length, 'usage: check.mjs PREPARED_DIR FILE.mmd [...]');
const modules = resolve(prepared, 'node_modules');
const { default: puppeteer } = await import(Bun.resolveSync('puppeteer-core', resolve(prepared)));
const browser = await puppeteer.launch({
  executablePath: Bun.which(process.env.CHROME_BIN || 'google-chrome-stable'),
  pipe: true,
  args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND'],
});
try {
  const { version } = await Bun.file(`${modules}/mermaid/package.json`).json();
  console.log(`Bun ${Bun.version}, ${await browser.version()}, Mermaid ${version}`);
  const page = await browser.newPage();
  await page.setOfflineMode(true);
  await page.addScriptTag({ path: `${modules}/mermaid/dist/mermaid.min.js` });
  await page.evaluate(() => mermaid.initialize({ startOnLoad: false, htmlLabels: false }));
  for (const file of files) {
    const source = await Bun.file(file).text();
    const parsed = await page.evaluate(text => mermaid.parse(text), source);
    console.log(`${file} parse: ${parsed.diagramType}`);
    const result = await page.evaluate(async text => {
      const { svg } = await mermaid.render('diagram', text);
      const doc = new DOMParser().parseFromString(svg, 'image/svg+xml');
      const { width, height } = doc.querySelector('svg').viewBox.baseVal;
      return { width, height, nodes: doc.querySelectorAll('g.node').length,
        edges: doc.querySelectorAll('path.flowchart-link[d]').length };
    }, source);
    assert.ok(result.width > 16 && result.height > 16, 'empty SVG viewBox');
    if (parsed.diagramType === 'flowchart-v2') assert.ok(result.nodes, 'missing nodes');
    console.log(`${file} render: SVG ${JSON.stringify(result)}`);
  }
} finally {
  await browser.close();
}
