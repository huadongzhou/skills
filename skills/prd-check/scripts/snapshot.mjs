#!/usr/bin/env node
/**
 * prd-check · JS 渲染型原型快照器
 *
 * 有些原型是单文件 SPA：<body> 里只有一个空壳，页面由脚本在运行时渲染。
 * 直接抽取只会拿到外壳。本脚本用无头浏览器逐页渲染、导出成每页一个 HTML，
 * 交给 extract.py 抽取即可获得带锚点的原文。
 *
 * 依赖：Node 22+（内置 WebSocket 与 fetch）、本机安装 Edge 或 Chrome。
 *
 * 用法：
 *   node snapshot.mjs <原型.html> <输出目录> [--port 9337] [--browser <可执行文件路径>]
 *       换框架时不用改代码，三个参数就够：
 *       [--nav ".acc-l2[data-page]"] [--page "#page-{id}"] [--goto 'goLeaf({id})']
 *
 * 产物：
 *   <输出目录>/01-<pageId>.html …   每页一个文件（含页面容器与其新建抽屉）
 *   <输出目录>/_manifest.json       页面清单（序号、id、标题、文件、字节数）
 *
 * 注意：默认值是给 .sd-nav + window.LEGE.goLeaf() 那套框架用的。
 * 换框架优先用 --nav / --page / --goto 三个参数，不要改代码。
 */

import { spawn } from 'node:child_process';
import { setTimeout as sleep } from 'node:timers/promises';
import fs from 'node:fs';
import path from 'node:path';

const CANDIDATES = [
  'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Microsoft\\Edge\\Application\\msedge.exe',
  'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
  'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
  '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
  '/usr/bin/google-chrome',
  '/usr/bin/chromium',
];

function parseArgs(argv) {
  const args = {
    src: null, out: null, port: 9337, browser: null,
    nav: '.sd-nav [data-page]',          // 导航项选择器
    page: '#page-{id}',                  // 页面容器选择器，{id} 会被替换
    goto: 'window.LEGE.goLeaf({id})',    // 切页表达式，{id} 会被替换成带引号的字符串
    drawer: '.drawer.current',           // 抽屉容器选择器，拿不到时会退回 .drawer
  };
  const rest = [];
  for (let i = 2; i < argv.length; i++) {
    if (argv[i] === '--port') args.port = Number(argv[++i]);
    else if (argv[i] === '--browser') args.browser = argv[++i];
    else if (argv[i] === '--nav') args.nav = argv[++i];
    else if (argv[i] === '--page') args.page = argv[++i];
    else if (argv[i] === '--goto') args.goto = argv[++i];
    else if (argv[i] === '--drawer') args.drawer = argv[++i];
    else rest.push(argv[i]);
  }
  args.src = rest[0];
  args.out = rest[1];
  if (!args.src || !args.out) {
    console.error('用法：node snapshot.mjs <原型.html> <输出目录> [--port 9337] [--browser <路径>]');
    process.exit(2);
  }
  return args;
}

const ARGS = parseArgs(process.argv);
const BROWSER = ARGS.browser || CANDIDATES.find(p => fs.existsSync(p));
if (!BROWSER) {
  console.error('未找到 Edge/Chrome，请用 --browser 指定可执行文件路径');
  process.exit(2);
}

const SRC = path.resolve(ARGS.src);
const OUT = path.resolve(ARGS.out);
const URL_ = 'file:///' + SRC.replace(/\\/g, '/').replace(/ /g, '%20').replace(/#/g, '%23');

const child = spawn(BROWSER, [
  '--headless=new', '--disable-gpu', '--no-first-run', '--no-default-browser-check',
  '--allow-file-access-from-files', `--remote-debugging-port=${ARGS.port}`,
  `--user-data-dir=${path.join(process.env.TEMP || '/tmp', 'prdcheck-snapshot-' + ARGS.port)}`,
  '--window-size=1680,1200', URL_,
], { stdio: 'ignore' });

async function waitPort() {
  for (let i = 0; i < 80; i++) {
    try {
      const r = await fetch(`http://127.0.0.1:${ARGS.port}/json/version`);
      if (r.ok) return r.json();
    } catch (e) { /* 还没起来 */ }
    await sleep(300);
  }
  throw new Error('CDP 未就绪，检查端口是否被占用');
}

class CDP {
  constructor(ws) { this.ws = ws; this.id = 0; this.pending = new Map(); }
  static async connect(url) {
    const ws = new WebSocket(url);
    await new Promise((res, rej) => { ws.onopen = res; ws.onerror = rej; });
    const c = new CDP(ws);
    ws.onmessage = (ev) => {
      const m = JSON.parse(ev.data);
      if (m.id && c.pending.has(m.id)) {
        const { res, rej } = c.pending.get(m.id);
        c.pending.delete(m.id);
        m.error ? rej(new Error(JSON.stringify(m.error))) : res(m.result);
      }
    };
    return c;
  }
  send(method, params = {}) {
    const id = ++this.id;
    return new Promise((res, rej) => {
      this.pending.set(id, { res, rej });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async eval(expression) {
    const r = await this.send('Runtime.evaluate', { expression, returnByValue: true, awaitPromise: true });
    if (r.exceptionDetails) throw new Error(r.exceptionDetails.text + (r.exceptionDetails.exception?.description || ''));
    return r.result.value;
  }
}

const clean = (sel) => `(function(){var el=document.querySelector(${JSON.stringify(sel)}); if(!el) return '';
  var c=el.cloneNode(true);
  c.querySelectorAll('svg, iconify-icon, script, style').forEach(function(n){n.remove();});
  return c.outerHTML;})()`;

const BLOCK = 'div|tr|td|th|table|thead|tbody|section|label|input|select|option|button|textarea|h[1-6]|p|pre|nav|span';
const pretty = (html) => html
  .replace(new RegExp(`>(?=<\\/?(?:${BLOCK})\\b)`, 'g'), '>\n')
  .replace(new RegExp(`\\s*(?=<\\/?(?:${BLOCK})\\b)`, 'g'), '\n')
  .replace(/\n{2,}/g, '\n');

async function pickPages(cdp) {
  const raw = await cdp.eval(
    `JSON.stringify(Array.from(document.querySelectorAll(${JSON.stringify(ARGS.nav)})).map(function(a){return a.getAttribute('data-page');}))`);
  return JSON.parse(raw).filter((v, i, arr) => arr.indexOf(v) === i);
}

async function gotoPage(cdp, id) {
  await cdp.eval(ARGS.goto.replace(/\{id\}/g, JSON.stringify(id)));
  await sleep(430);
}

try {
  await waitPort();
  const targets = await (await fetch(`http://127.0.0.1:${ARGS.port}/json`)).json();
  const cdp = await CDP.connect(targets.find(t => t.type === 'page').webSocketDebuggerUrl);
  await cdp.send('Runtime.enable');
  await sleep(2600);

  const pages = await pickPages(cdp);
  if (!pages.length) throw new Error('未发现页面：导航选择器与原型的框架不匹配，请改 pickPages()');

  fs.rmSync(OUT, { recursive: true, force: true });
  fs.mkdirSync(OUT, { recursive: true });
  const manifest = [];

  for (let i = 0; i < pages.length; i++) {
    const id = pages[i];
    try {
      await gotoPage(cdp, id);
      const pageSel = ARGS.page.replace(/\{id\}/g, id);
      if (!(await cdp.eval(`!!document.querySelector(${JSON.stringify(pageSel)})`))) {
        console.log(`${id}: 未渲染，跳过`);
        continue;
      }
      const title = await cdp.eval(
        `(function(){var t=document.querySelector(${JSON.stringify(pageSel + ' h1')}); return t?t.textContent.trim().replace(/\\s+/g,' '):document.title;})()`);
      const newSel = pageSel + ' [data-act="new"],' + pageSel + " [onclick*='new']," + pageSel + ' [onclick*="new"]'
        + ',' + pageSel + " [onclick*='New']," + pageSel + ' [onclick*="New"]';
      const hasNew = await cdp.eval(`!!document.querySelector(${JSON.stringify(newSel)})`);
      let drawer = '';
      if (hasNew) {
        await cdp.eval(`document.querySelector(${JSON.stringify(newSel)}).click()`);
        await sleep(430);
        drawer = await cdp.eval(clean(ARGS.drawer))
          || await cdp.eval(clean('.drawer')) || await cdp.eval(clean('[id^="drwPanel"]'));
        await cdp.eval(
          `(function(){var s=${JSON.stringify(ARGS.drawer)};var b=document.querySelector(s+' .drawer-close')||document.querySelector('.drawer-close'); if(b) b.click();})()`);
        await sleep(170);
      }
      let html = await cdp.eval(clean(pageSel));
      if (!html) { console.log(`${id}: 空页面，跳过`); continue; }
      const others = await cdp.eval(
        `JSON.stringify(Array.from(document.querySelectorAll(${JSON.stringify(pageSel + ' [data-act]')}))
           .map(function(b){return (b.textContent||'').trim()||b.getAttribute('title')||b.getAttribute('data-act');})
           .filter(function(t){return t && t!=='新增' && t!=='关闭';}))`);
      const unopened = JSON.parse(others || '[]');
      if (unopened.length) {
        html = html.replace(/<\/section>\s*$/,
          '<div class="note-unopened">未展开的动作（快照只点开「新增」抽屉）：'
          + unopened.slice(0, 20).join('、').replace(/</g, '') + '</div></section>');
      }
      if (drawer) html = html.replace(/<\/section>\s*$/, drawer + '</section>');

      const name = String(i + 1).padStart(2, '0') + '-' + id + '.html';
      const doc = `<!DOCTYPE html>\n<html lang="zh-CN">\n<head><meta charset="utf-8"><title>${title.replace(/</g, '')}</title></head>\n<body>\n<!-- page:${id} title:${title} -->\n${pretty(html)}\n</body>\n</html>\n`;
      fs.writeFileSync(path.join(OUT, name), doc, 'utf8');
      manifest.push({ order: i + 1, id, title, file: name, bytes: doc.length, drawer: !!drawer });
      console.log(`${name.padEnd(26)} ${String(doc.length).padStart(7)}${drawer ? '  +drawer' : ''}`);
    } catch (e) {
      console.log(`${id}: 失败 ${e.message.slice(0, 80)}`);
    }
  }

  fs.writeFileSync(path.join(OUT, '_manifest.json'), JSON.stringify(manifest, null, 2), 'utf8');
  console.log(`共 ${manifest.length} 个页面 → ${OUT}`);
} catch (e) {
  console.error('ERR', e.message);
  process.exitCode = 1;
} finally {
  child.kill();
  await sleep(400);
}
