#!/usr/bin/env node
// Screenshots for the README, taken with a local headless Chrome over the
// DevTools protocol (no Puppeteer or Playwright download needed).
//
//   VITE_DEMO=true npm run build
//   npx vite preview --port 4174 &
//   node scripts/screenshots.mjs http://localhost:4174 ../docs/screenshots
//
// It saves dashboard, charts, model-performance, failure-detail and
// analyze-dialog PNGs at 1440x900 with reduced motion.
//
// CHROME=/path/to/chrome overrides the browser.
import { spawn } from 'node:child_process';
import { mkdirSync, writeFileSync, mkdtempSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';

const url = process.argv[2] ?? 'http://localhost:4174';
const outDir = resolve(process.argv[3] ?? '../docs/screenshots');
const WIDTH = 1440;
const HEIGHT = 900;
const PORT = 9333;

const candidates = [
  process.env.CHROME,
  'C:/Program Files/Google/Chrome/Application/chrome.exe',
  'C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
].filter(Boolean);

const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

async function startBrowser() {
  const profile = mkdtempSync(join(tmpdir(), 'fixora-shots-'));
  for (const bin of candidates) {
    const proc = spawn(bin, [
      '--headless=new', `--remote-debugging-port=${PORT}`, `--user-data-dir=${profile}`,
      `--window-size=${WIDTH},${HEIGHT}`, '--hide-scrollbars', '--force-color-profile=srgb',
      '--no-first-run', '--no-default-browser-check', 'about:blank',
    ], { stdio: 'ignore' });
    const failed = await new Promise((r) => { proc.once('error', () => r(true)); setTimeout(() => r(false), 500); });
    if (failed) continue;
    for (let i = 0; i < 40; i++) {
      try {
        const res = await fetch(`http://127.0.0.1:${PORT}/json/list`);
        const page = (await res.json()).find((t) => t.type === 'page');
        if (page) return { proc, profile, wsUrl: page.webSocketDebuggerUrl };
      } catch { /* not up yet */ }
      await sleep(250);
    }
    proc.kill();
  }
  throw new Error('No Chrome or Edge found; set CHROME=/path/to/browser');
}

function connect(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let id = 0;
  const pending = new Map();
  ws.onmessage = (event) => {
    const msg = JSON.parse(event.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve: ok, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      msg.error ? reject(new Error(msg.error.message)) : ok(msg.result);
    }
  };
  const send = (method, params = {}) => new Promise((ok, reject) => {
    const msgId = ++id;
    pending.set(msgId, { resolve: ok, reject });
    ws.send(JSON.stringify({ id: msgId, method, params }));
  });
  return new Promise((ok) => { ws.onopen = () => ok({ send, close: () => ws.close() }); });
}

const { proc, profile, wsUrl } = await startBrowser();
const cdp = await connect(wsUrl);
const run = async (expression) => {
  const { result, exceptionDetails } = await cdp.send('Runtime.evaluate', { expression, awaitPromise: true, returnByValue: true });
  if (exceptionDetails) throw new Error(exceptionDetails.exception?.description ?? exceptionDetails.text);
  return result.value;
};
const shot = async (name) => {
  const { data } = await cdp.send('Page.captureScreenshot', { format: 'png' });
  writeFileSync(join(outDir, `${name}.png`), Buffer.from(data, 'base64'));
  console.log('saved', `${name}.png`);
};
const scrollTo = (selector, offset = 80) => run(`(() => {
  const el = document.querySelector(${JSON.stringify(selector)});
  if (!el) throw new Error('missing ${selector}');
  window.scrollTo({ top: el.getBoundingClientRect().top + window.scrollY - ${offset}, behavior: 'instant' });
})()`);

try {
  mkdirSync(outDir, { recursive: true });
  await cdp.send('Page.enable');
  await cdp.send('Emulation.setDeviceMetricsOverride', { width: WIDTH, height: HEIGHT, deviceScaleFactor: 1, mobile: false });
  await cdp.send('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-reduced-motion', value: 'reduce' }] });
  await cdp.send('Page.navigate', { url });
  await sleep(6000); // fonts, demo data, chart and map canvases

  await shot('dashboard');
  await scrollTo('#trends'); await sleep(1500);
  await shot('charts');
  await scrollTo('.model-card'); await sleep(1500);
  await shot('model-performance');

  await scrollTo('#history'); await sleep(1000);
  await run(`document.querySelector('#history tbody tr').click()`);
  await sleep(2000);
  await shot('failure-detail');
  await run(`document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true }))`);
  await sleep(1000);

  await run(`window.scrollTo({ top: 0, behavior: 'instant' })`);
  await run(`[...document.querySelectorAll('button')].find((b) => /analy[sz]e a log/i.test(b.textContent)).click()`);
  await sleep(1500);
  // Fill in a sample log and run it, so the shot shows the staged result.
  await run(`[...document.querySelectorAll('[role=dialog] button')].find((b) => /peer conflict/i.test(b.textContent)).click()`);
  await sleep(500);
  await run(`[...document.querySelectorAll('[role=dialog] button')].filter((b) => /^\\s*analy[sz]e\\s*$/i.test(b.textContent)).pop().click()`);
  await sleep(5000);
  await shot('analyze-dialog');
} finally {
  cdp.close();
  proc.kill();
  await sleep(500);
  try { rmSync(profile, { recursive: true, force: true }); } catch { /* the browser may still hold files */ }
}
