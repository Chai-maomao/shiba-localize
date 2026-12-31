// Invoked by test_review_clicks.py in a fresh directory with generated test pages.
const assert = require('node:assert/strict');
const {pathToFileURL} = require('node:url');
const {chromium} = require('playwright');

async function check(page, kind) {
  const settle = () => page.evaluate(() => new Promise(done =>
    requestAnimationFrame(() => requestAnimationFrame(() => done()))));
  const snapshot = () => page.evaluate(() => {
    const el = id => document.getElementById('kr-' + id);
    const note = el('note');
    return {
      count: koharuReview.count, dragging: koharuReview.dragging,
      focus: document.activeElement === note, caret: [note.selectionStart, note.selectionEnd],
      editor: [el('inline').hidden, el('inline').style.left, el('pos').textContent, note.value],
      history: [el('undo').disabled, el('redo').disabled], stored: JSON.stringify(localStorage),
      shapes: Array.from(document.querySelectorAll('.kr-layer svg'), svg => svg.innerHTML),
    };
  });
  await page.click('[data-k=' + kind + ']');
  await settle();
  const layer = side => page.locator('.kr-layer[data-side=' + side + ']').boundingBox();
  const l = await layer('source'), r = await layer('final');
  const x = Math.round(l.x + l.width / 4), y = Math.round(l.y + l.height / 4);
  const other = [Math.round(r.x + r.width / 2), y];
  const before = await snapshot();
  await page.mouse.click(x, y);
  await page.touchscreen.tap(...other);
  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 3, y);
  await settle();
  assert.deepEqual(await snapshot(), before, 'holding or jitter must not preview a box');
  await page.mouse.up();
  await settle();
  assert.deepEqual(await snapshot(), before, 'click must not add a mark or change history');

  await page.mouse.move(x, y);
  await page.mouse.down();
  await page.mouse.move(x + 90, y + 110, {steps: 3});
  await page.mouse.up();
  await page.waitForFunction(() => document.activeElement.id === 'kr-note');
  await page.keyboard.insertText('模拟批注');
  await page.locator('#kr-note').evaluate(el => el.setSelectionRange(1, 3));
  await settle();
  const typing = await snapshot();
  assert.equal(typing.count, before.count + 1);
  await page.mouse.move(...other);
  await page.mouse.down();
  await page.evaluate(() => koharuReview.refresh());
  await settle();
  assert.deepEqual(await snapshot(), typing, 'press must not move or blur the editor');
  await page.mouse.up();
  await settle();
  const after = {...typing, focus: kind === 'solid'};
  assert.deepEqual(await snapshot(), after, 'only the dashed note loses focus');
  await page.mouse.click(x, y);
  await page.mouse.click(x, y + 55);
  await page.mouse.click((l.x + l.width + r.x) / 2, y);
  await page.keyboard.down('Shift');
  await page.mouse.click(...other);
  await page.keyboard.up('Shift');
  await settle();
  assert.deepEqual(await snapshot(), after, 'corner, line, gutter and Shift clicks must be inert');
  await page.click('#kr-done');
  await settle();
  const done = await snapshot();
  await page.mouse.click(x, y + 55);
  await settle();
  assert.deepEqual(await snapshot(), done, 'clicking a line must not reopen a box');
}

(async () => {
  const browser = await chromium.launch({executablePath: process.argv[2], headless: true,
    args: ['--disable-background-networking', '--disable-component-update', '--host-resolver-rules=MAP * ~NOTFOUND']});
  try {
    for (const file of ['reader.html', 'crop.html']) {
      for (const kind of ['dashed', 'solid']) {
        const page = await browser.newPage({offline: true, hasTouch: true, viewport: {width: 1440, height: 1000}});
        const errors = [];
        page.on('pageerror', e => errors.push(e.message));
        page.setDefaultTimeout(5000);
        await page.goto(pathToFileURL(file).href);
        await check(page, kind);
        await page.click('[data-k=arrow]');
        await page.locator('.kr-layer[data-side=final]').click({position: {x: 30, y: 30}});
        assert.equal(await page.evaluate(() => koharuReview.count), 2, 'arrow tap still works');
        assert.deepEqual(errors, []);
        await page.close();
      }
    }
  } finally {
    await browser.close();
  }
})();
