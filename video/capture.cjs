// Captures 3x screenshots of the live Subnet Pulse dashboard + element boxes.
const { chromium } = require('/usr/local/lib/pnpm/5/.pnpm/playwright-core@1.59.1/node_modules/playwright-core');
const fs = require('fs');
const B = process.env.BASE || 'https://subnet-pulse.surge.sh';
const OUT = __dirname + '/cap/';
fs.mkdirSync(OUT, { recursive: true });
const meta = {};
(async () => {
  const b = await chromium.launch({ executablePath: '/usr/bin/google-chrome', args: ['--no-sandbox', '--font-render-hinting=none'] });
  const ctx = await b.newContext({ viewport: { width: 1280, height: 720 }, deviceScaleFactor: 3 });
  const pg = await ctx.newPage();
  const box = (q) => pg.evaluate((q) => {
    const find = (q) => {
      if (q.text) {
        const els = [...document.querySelectorAll(q.sel || '*')].filter((e) => (e.textContent || '').includes(q.text));
        return els[q.last ? els.length - 1 : 0];
      }
      return document.querySelectorAll(q.sel)[q.i || 0];
    };
    const e = find(q); if (!e) return null;
    const r = e.getBoundingClientRect();
    return { x: r.left + scrollX, y: r.top + scrollY, w: r.width, h: r.height };
  }, q);
  const boxes = async (name, spec) => {
    const m = {};
    for (const [k, q] of Object.entries(spec)) m[k] = await box(typeof q === 'string' ? { sel: q } : q);
    meta[name] = { ...(meta[name] || {}), boxes: m, height: await pg.evaluate(() => document.documentElement.scrollHeight) };
  };
  const full = async (name, spec = {}) => {
    await pg.waitForTimeout(400);
    await boxes(name, spec);
    await pg.screenshot({ path: OUT + name + '.png', fullPage: true });
    console.log('shot', name, Object.fromEntries(Object.entries(meta[name].boxes).map(([k, v]) => [k, v ? [Math.round(v.x), Math.round(v.y), Math.round(v.w), Math.round(v.h)] : null])));
  };
  const clipShot = async (name, spec, y0, h) => {
    await pg.waitForTimeout(400);
    await boxes(name, spec);
    meta[name].oy = y0;
    await pg.screenshot({ path: OUT + name + '.png', fullPage: true, clip: { x: 0, y: y0, width: 1280, height: h } });
    console.log('clip', name, y0, h);
  };

  await pg.goto(B, { waitUntil: 'networkidle', timeout: 60000 });
  await pg.waitForFunction(() => document.querySelectorAll('#kpis .kpi').length >= 4, { timeout: 30000 });
  await pg.waitForTimeout(800);

  await pg.evaluate(() => window.scrollTo(0, 0));
  await full('home', {
    h1: 'h1', lead: '.lead', status: '#status', kpis: '#kpis',
    kpi0: { sel: '#kpis .kpi', i: 0 },
    kpi1: { sel: '#kpis .kpi', i: 1 },
    kpi2: { sel: '#kpis .kpi', i: 2 },
    kpi3: { sel: '#kpis .kpi', i: 3 },
    kpi4: { sel: '#kpis .kpi', i: 4 },
    kpi5: { sel: '#kpis .kpi', i: 5 },
    kpi6: { sel: '#kpis .kpi', i: 6 },
  });

  const dy = await pg.evaluate(() => document.querySelector('#digest').getBoundingClientRect().top + scrollY);
  await pg.evaluate((y) => window.scrollTo(0, Math.max(0, y - 70)), dy);
  await clipShot('digest', {
    h2: '#digest h2', note: '#digest .muted', list: '#digestList',
    item0: { sel: '#digestList .item', i: 0 },
    item1: { sel: '#digestList .item', i: 1 },
    item2: { sel: '#digestList .item', i: 2 },
    item5: { sel: '#digestList .item', i: 5 },
    item10: { sel: '#digestList .item', i: 10 },
  }, Math.max(0, dy - 80), 1100);

  const ty = await pg.evaluate(() => document.querySelector('#table').getBoundingClientRect().top + scrollY);
  await pg.evaluate((y) => window.scrollTo(0, Math.max(0, y - 70)), ty);
  await clipShot('table', {
    h2: '#table h2', search: '#q', flags: '.flags',
    thead: 'thead', tbody: 'tbody',
    row0: { sel: 'tbody tr', i: 0 },
    row1: { sel: 'tbody tr', i: 1 },
    row2: { sel: 'tbody tr', i: 2 },
    name0: { sel: 'tbody tr td', i: 1 },
  }, Math.max(0, ty - 80), 1100);

  // Open SN51 lium.io
  await pg.evaluate(() => window.scrollTo(0, 0));
  const opened = await pg.evaluate(() => {
    const tr = [...document.querySelectorAll('tbody tr')].find((e) => e.dataset.netuid === '51');
    if (!tr) return false;
    tr.click();
    return true;
  });
  if (!opened) throw new Error('could not open SN51');
  await pg.waitForSelector('#detail:not([hidden]) h3', { timeout: 10000 });
  await pg.waitForTimeout(500);
  await pg.screenshot({ path: OUT + 'detail_lium.png' }); // viewport: overlay
  meta.detail_lium = { boxes: {}, height: 720, oy: 0 };
  // boxes relative to current viewport; screenshot is viewport-only so set oy = scrollY? overlay is fixed.
  // For viewport screenshots, treat as oy=0 and boxes in viewport CSS px (getBoundingClientRect without scroll).
  const ovBoxes = await pg.evaluate(() => {
    const pick = (sel, i) => {
      const e = document.querySelectorAll(sel)[i || 0];
      if (!e) return null;
      const r = e.getBoundingClientRect();
      return { x: r.left, y: r.top, w: r.width, h: r.height };
    };
    return {
      sheet: pick('.sheet'),
      h3: pick('#detail h3'),
      grid: pick('#detail .grid2'),
      m0: pick('#detail .metric', 0),
      m6: pick('#detail .metric', 6),
      pairs: pick('#detail .pairs'),
    };
  });
  meta.detail_lium.boxes = ovBoxes;
  console.log('shot detail_lium', ovBoxes);

  // methodology
  await pg.click('#close');
  await pg.waitForTimeout(300);
  const my = await pg.evaluate(() => document.querySelector('#method').getBoundingClientRect().top + scrollY);
  await pg.evaluate((y) => window.scrollTo(0, Math.max(0, y - 70)), my);
  await clipShot('method', {
    h2: '#method h2', box: '#method .method',
    hCopy: { sel: '#method h3', text: 'Weight-copy' },
    pCopy: { sel: '#method p', text: 'suspicion score' },
  }, Math.max(0, my - 80), 1100);

  fs.writeFileSync(OUT + 'meta.json', JSON.stringify(meta, null, 2));
  await b.close();
  console.log('done');
})().catch((e) => { console.error(e); process.exit(1); });
