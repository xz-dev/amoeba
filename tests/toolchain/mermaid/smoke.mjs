import assert from 'node:assert/strict';

const chrome = process.env.CHROME_BIN || 'google-chrome-stable';
const executablePath = Bun.which(chrome);
if (!executablePath) {
  console.error(`missing command: ${chrome}`);
  process.exit(127);
}

const { dependencies } = await Bun.file('package.json').json();
for (const [name, version] of Object.entries(dependencies)) {
  const manifest = Bun.file(`node_modules/${name}/package.json`);
  if (!await manifest.exists()) {
    console.error(`missing module: ${name}; run prepare`);
    process.exit(2);
  }
  assert.equal((await manifest.json()).version, version, name);
}

const { default: puppeteer } = await import('puppeteer-core');
const browser = await puppeteer.launch({
  executablePath,
  pipe: true,
  args: ['--disable-background-networking', '--host-resolver-rules=MAP * ~NOTFOUND'],
});
try {
  const version = await browser.version();
  assert.equal(version, 'Chrome/159.0.8154.107');
  console.log(`Bun ${Bun.version}, ${version}, Mermaid ${dependencies.mermaid}, puppeteer-core ${dependencies['puppeteer-core']}`);
  const page = await browser.newPage();
  await page.setOfflineMode(true);
  await page.addScriptTag({ path: 'node_modules/mermaid/dist/mermaid.min.js' });
  await page.evaluate(() => mermaid.initialize({ startOnLoad: false, htmlLabels: false }));

  const valid = 'flowchart LR\nA[开始] --> B[结束]';
  const invalid = 'flowchart LR\nA[开始] --> B[';
  const parse = (source) => page.evaluate((text) => mermaid.parse(text), source);
  assert.equal((await parse(valid)).diagramType, 'flowchart-v2');
  await assert.rejects(parse(invalid), /Parse error on line/);
  console.log('parse: valid accepted, malformed rejected');

  const result = await page.evaluate(async (text) => {
    const { svg } = await mermaid.render('valid', text);
    const doc = new DOMParser().parseFromString(svg, 'image/svg+xml');
    const { width, height } = doc.querySelector('svg').viewBox.baseVal;
    return {
      width, height,
      labels: Array.from(doc.querySelectorAll('g.node text'), n => n.textContent),
      edge: doc.querySelector('path.flowchart-link')?.getAttribute('d'),
    };
  }, valid);
  assert.deepEqual(result.labels, ['开始', '结束']);
  assert.ok(result.edge, 'missing flowchart edge');
  // An empty layout can still report a 16×16 viewBox from Mermaid's padding.
  assert.ok(result.width > 16 && result.height > 16, 'empty SVG viewBox');
  await assert.rejects(
    page.evaluate(text => mermaid.render('invalid', text), invalid),
    /Parse error on line/,
  );
  console.log(`render: SVG ${result.width}×${result.height} 开始 → 结束, malformed rejected`);
} finally {
  await browser.close();
}
