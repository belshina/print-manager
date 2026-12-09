// Öffnet jede Datei in der Detailansicht und liest die vom Viewer (three.js)
// berechneten Maße aus. Aufruf: node tools/viewer_dims.mjs http://127.0.0.1:PORT
// Benötigt Playwright mit Chromium (npm i playwright).
import { createRequire } from 'node:module';

const { chromium } = createRequire(import.meta.url)('playwright');

const base = process.argv[2];
const browser = await chromium.launch({ args: ['--use-angle=swiftshader', '--enable-unsafe-swiftshader'] });
const page = await browser.newPage({ viewport: { width: 1200, height: 800 } });
const errors = [];
page.on('pageerror', (e) => errors.push(e.message));
await page.goto(base);
await page.waitForFunction(() => document.querySelectorAll('.card').length > 0);
const paths = await page.evaluate(async () => (await (await fetch('/api/files')).json()).files
  .filter((f) => f.previewable && ['stl', '3mf', 'obj'].includes(f.ext)).map((f) => f.path));
const out = [];
for (const path of paths) {
  await page.evaluate(() => { window.printManager = null; });
  await page.locator('.card', { has: page.locator('.name', { hasText: path.split('/').pop() }) }).first().click();
  try {
    await page.waitForFunction((p) => window.printManager?.path === p, path, { timeout: 15000 });
    const r = await page.evaluate(() => window.printManager);
    out.push({ path, viewer: [r.viewerStats.size.x, r.viewerStats.size.y, r.viewerStats.size.z],
      viewerTriangles: r.viewerStats.triangles, server: r.index?.dims, serverTriangles: r.index?.triangles });
  } catch (e) {
    out.push({ path, error: String(e.message).split('\n')[0] });
  }
  await page.keyboard.press('Escape');
}
console.log(JSON.stringify({ results: out, errors }));
await browser.close();
