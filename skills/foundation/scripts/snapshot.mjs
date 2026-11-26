#!/usr/bin/env node
// foundation 核验脚本：不口算哈希，只做快照与比对。
// 用法：
//   node scripts/snapshot.mjs snap <root> [--paths a,b] [--out file]
//   node scripts/snapshot.mjs diff <before.json> <after.json>

import { createHash } from 'node:crypto';
import { readFileSync, writeFileSync, readdirSync, statSync, existsSync, mkdirSync } from 'node:fs';
import { join, dirname } from 'node:path';

const MANIFEST = '.agents/foundation.json';

function argOf(argv, name) {
  const i = argv.indexOf(name);
  return i >= 0 && argv[i + 1] ? argv[i + 1] : null;
}

function sha256(file) {
  return createHash('sha256').update(readFileSync(file)).digest('hex');
}

function managedPaths(root) {
  const p = join(root, MANIFEST);
  if (!existsSync(p)) return [];
  try {
    const data = JSON.parse(readFileSync(p, 'utf8'));
    return (data.managed || []).map((d) => d.path).filter(Boolean);
  } catch {
    return [];
  }
}

function snapshot(root, extraPaths) {
  const paths = new Set([...managedPaths(root), ...extraPaths]);
  if (existsSync(join(root, MANIFEST))) paths.add(MANIFEST);
  const files = {};
  for (const rel of paths) {
    const abs = join(root, rel);
    if (!existsSync(abs)) {
      files[rel] = { exists: false };
      continue;
    }
    const st = statSync(abs);
    files[rel] = { exists: true, sha256: sha256(abs), size: st.size };
  }
  const rootEntries = readdirSync(root, { withFileTypes: true })
    .filter((d) => d.isFile())
    .map((d) => d.name)
    .sort();
  return { at: new Date().toISOString(), files, rootEntries };
}

function diff(before, after) {
  const rows = [];
  const keys = new Set([...Object.keys(before.files), ...Object.keys(after.files)]);
  for (const k of [...keys].sort()) {
    const a = before.files[k];
    const b = after.files[k];
    if (!a) { rows.push(['新增', k]); continue; }
    if (!b || !b.exists) { rows.push(['缺失', k]); continue; }
    if (!a.exists) { rows.push(['新增', k]); continue; }
    rows.push([a.sha256 === b.sha256 ? '一致' : '不一致', k]);
  }
  const added = after.rootEntries.filter((n) => !before.rootEntries.includes(n));
  const removed = before.rootEntries.filter((n) => !after.rootEntries.includes(n));
  return { rows, added, removed };
}

function printDiff({ rows, added, removed }) {
  for (const [state, path] of rows) console.log(`${state.padEnd(4, '　')} ${path}`);
  if (added.length) console.log(`\n根目录新增：${added.join('、')}`);
  if (removed.length) console.log(`根目录消失：${removed.join('、')}`);
  const bad = rows.filter((r) => r[0] !== '一致').length + added.length + removed.length;
  console.log(`\n合计：${rows.length} 条比对，${bad} 处差异`);
  return bad;
}

const [, , cmd, ...rest] = process.argv;

if (cmd === 'snap') {
  const root = rest[0];
  if (!root) {
    console.error('用法：snapshot.mjs snap <root> [--paths a,b] [--out file]');
    process.exit(2);
  }
  const extra = (argOf(rest, '--paths') || '').split(',').map((s) => s.trim()).filter(Boolean);
  const snap = snapshot(root, extra);
  const out = argOf(rest, '--out');
  const json = JSON.stringify(snap, null, 2);
  if (out) {
    mkdirSync(dirname(out), { recursive: true });
    writeFileSync(out, json);
    console.log(`已写入 ${out}（${Object.keys(snap.files).length} 个路径）`);
  } else {
    console.log(json);
  }
} else if (cmd === 'diff') {
  const [a, b] = rest;
  if (!a || !b) {
    console.error('用法：snapshot.mjs diff <before.json> <after.json>');
    process.exit(2);
  }
  const bad = printDiff(diff(JSON.parse(readFileSync(a, 'utf8')), JSON.parse(readFileSync(b, 'utf8'))));
  process.exit(bad ? 1 : 0);
} else {
  console.error('未知命令。支持：snap、diff');
  process.exit(2);
}
