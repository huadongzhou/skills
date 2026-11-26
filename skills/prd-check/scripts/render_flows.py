#!/usr/bin/env python3
"""prd-check · 业务流程图生成器

当业务场景走不通时（场景 certainty < 2、步骤缺数据、跨系统对端未定义、场景断尾），
把 flows.json 渲染成一张可播放的流程图，用动画把断点停住，旁边给文字说明。

用法：
  python render_flows.py review/<原型名> [--out flow.html]

输入：review/<原型名> 下的 flows.json、data-map.json、issues.json
输出：默认 review/<原型名>/flow.html，单文件、无外部依赖、可离线打开
"""

import argparse
import html
import json
import os
import sys
from datetime import datetime, timezone, timedelta

TZ = timezone(timedelta(hours=8))

_RULES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "references", "rules.json")
with open(_RULES_PATH, encoding="utf-8") as _fh:
    BREAK_LEVEL = {r["key"]: r["level"] for r in json.load(_fh)["flows"]["breakRules"]}

CSS = """
*{box-sizing:border-box}
body{margin:0;background:#f7f8fa;color:#1f2937;
  font:14px/1.6 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif}
.wrap{max-width:1180px;margin:0 auto;padding:28px 24px 64px}
h1{font-size:22px;margin:0 0 6px;letter-spacing:.2px}
.sub{color:#6b7280;font-size:13px;margin-bottom:20px}
.sum{display:flex;gap:12px;flex-wrap:wrap;margin-bottom:22px}
.card{background:#fff;border:1px solid #e5e7eb;border-radius:10px;padding:12px 16px;min-width:130px}
.card b{display:block;font-size:20px;line-height:1.3}
.card span{color:#6b7280;font-size:12px}
.toolbar{display:flex;gap:10px;align-items:center;margin-bottom:16px;flex-wrap:wrap}
button{background:#fff;border:1px solid #d1d5db;border-radius:8px;padding:6px 12px;
  font-size:13px;cursor:pointer;color:#374151}
button:hover{background:#f3f4f6}
button.on{background:#1f2937;color:#fff;border-color:#1f2937}
.sc{background:#fff;border:1px solid #e5e7eb;border-radius:12px;padding:16px 18px 14px;
  margin-bottom:14px;transition:box-shadow .2s}
.sc:hover{box-shadow:0 2px 10px rgba(17,24,39,.06)}
.sc.bad{border-left:4px solid #dc2626}
.sc.ok{border-left:4px solid #059669}
.sc.mid{border-left:4px solid #d97706}
.sc.cond{border-left:4px solid #6366f1}
.badge.cond{color:#4338ca;background:#eef2ff;border-color:#c7d2fe}
.badge.mid{color:#b45309;background:#fffbeb;border-color:#fde68a}
.notes li.same:before{background:#cbd5e1}
.notes li.same{color:#94a3b8}
.head{display:flex;align-items:baseline;gap:10px;margin-bottom:14px;flex-wrap:wrap}
.id{font:12px ui-monospace,Consolas,monospace;color:#6b7280}
.nm{font-weight:600;font-size:15px}
.badge{font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid}
.badge.bad{color:#b91c1c;background:#fef2f2;border-color:#fecaca}
.badge.ok{color:#047857;background:#ecfdf5;border-color:#a7f3d0}
.meta{color:#6b7280;font-size:12px;margin-left:auto}
.track{display:flex;align-items:stretch;gap:0;overflow-x:auto;padding:6px 2px 10px}
.step{position:relative;flex:0 0 auto;min-width:150px;max-width:190px;background:#f9fafb;
  border:1px solid #e5e7eb;border-radius:10px;padding:10px 12px}
.step .no{font:11px ui-monospace,Consolas,monospace;color:#9ca3af}
.step .act{font-size:13px;margin-top:2px;line-height:1.45}
.step .sys{font-size:11px;color:#6b7280;margin-top:6px}
.step.warn{border-color:#fcd34d;background:#fffbeb}
.step.break{border-color:#fca5a5;background:#fef2f2}
.step.assumed{border-color:#a5b4fc;background:#eef2ff}
.arrow{flex:0 0 34px;position:relative;align-self:center;height:2px;background:#e5e7eb}
.arrow:after{content:"";position:absolute;right:-1px;top:-3px;border-left:7px solid #d1d5db;
  border-top:4px solid transparent;border-bottom:4px solid transparent}
.arrow.cross{background:#bfdbfe}
.arrow.cross:after{border-left-color:#93c5fd}
.dot{position:absolute;top:50%;left:0;width:8px;height:8px;margin-top:-4px;border-radius:50%;
  background:#3b82f6;opacity:0}
.playing .step .dot{animation:run 1.1s linear infinite}
.playing .arrow .dot{animation:run 1.1s linear infinite}
.step.break .dot{background:#ef4444;animation:none!important;opacity:1}
@keyframes run{0%{opacity:0;transform:translateX(0)}20%{opacity:1}
  80%{opacity:1;transform:translateX(120px)}100%{opacity:0;transform:translateX(150px)}}
.pulse{position:absolute;inset:-4px;border-radius:12px;pointer-events:none;opacity:0}
.playing .step.break .pulse{box-shadow:0 0 0 3px rgba(239,68,68,.25);opacity:1;
  animation:beat 1.2s ease-in-out infinite}
@keyframes beat{0%,100%{box-shadow:0 0 0 3px rgba(239,68,68,.18)}
  50%{box-shadow:0 0 0 8px rgba(239,68,68,.05)}}
.src{font-size:11px;color:#9ca3af;margin-top:6px}
.notes{margin:10px 0 0;padding:0;list-style:none}
.notes li{position:relative;padding:6px 0 6px 20px;font-size:13px;color:#374151;
  border-top:1px dashed #eef0f2}
.notes li:before{content:"";position:absolute;left:6px;top:14px;width:6px;height:6px;
  border-radius:50%;background:#f59e0b}
.notes li.break:before{background:#dc2626}
.notes li.break{color:#991b1b}
.notes .k{font-weight:600;color:#111827;margin-right:6px}
.notes .r{color:#6b7280}
.legend{display:flex;gap:18px;flex-wrap:wrap;color:#6b7280;font-size:12px;margin:6px 0 20px}
.legend i{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:5px}
.hide{display:none}
footer{margin-top:28px;color:#9ca3af;font-size:12px;text-align:center}
"""

JS = """
const S = window.__FLOWS__;
const $ = (s, r) => (r || document).querySelector(s);
let playing = false, onlyBreak = false;

function render() {
  const box = $('#scenes');
  box.innerHTML = '';
  S.scenarios.forEach(function (sc) {
    const el = document.createElement('article');
    el.className = 'sc ' + (sc.level === 'break' ? 'bad' : sc.level === 'conditional' ? 'cond'
      : sc.level === 'warn' ? 'mid' : 'ok');
    if (onlyBreak && !sc.broken) el.classList.add('hide');
    let steps = '';
    sc.steps.forEach(function (st, i) {
      const cls = st.status === 'break' ? 'break' : st.status === 'warn' ? 'warn'
        : st.status === 'assumed' ? 'assumed' : '';
      const cross = st.from !== st.to ? ' cross' : '';
      if (i) steps += '<div class="arrow' + cross + '"><div class="dot"></div></div>';
      steps += '<div class="step ' + cls + '"><div class="pulse"></div>'
        + '<div class="dot"></div>'
        + '<div class="no">第 ' + st.no + ' 步</div>'
        + '<div class="act">' + st.act + '</div>'
        + '<div class="sys">' + st.from + ' → ' + st.to + '</div>'
        + '</div>';
    });
    const notes = sc.notes.map(function (n) {
      return '<li class="' + (n.level === 'break' ? 'break' : '') + '">'
        + '<span class="k">' + n.where + '</span>'
        + n.text + '<span class="r">' + (n.risk ? ' ' + n.risk : '') + '</span></li>';
    }).join('');
    el.innerHTML =
      '<div class="head"><span class="id">' + sc.id + '</span>'
      + '<span class="nm">' + sc.name + '</span>'
      + '<span class="badge ' + (sc.level === 'break' ? 'bad' : sc.level === 'conditional' ? 'cond'
        : sc.level === 'warn' ? 'mid' : 'ok') + '">'
      + (sc.level === 'break' ? '走不通' : sc.level === 'conditional' ? '靠假设可走通'
        : sc.level === 'warn' ? '有隐患' : '可走通') + '</span>'
      + '<span class="meta">' + sc.steps.length + ' 步 · ' + sc.notes.length + ' 个问题</span></div>'
      + '<div class="track">' + steps + '</div>'
      + (notes ? '<ul class="notes">' + notes + '</ul>' : '');
    box.appendChild(el);
  });
  box.classList.toggle('playing', playing);
}

$('#play').onclick = function () {
  playing = !playing;
  this.classList.toggle('on', playing);
  this.textContent = playing ? '暂停流转' : '播放流转';
  $('#scenes').classList.toggle('playing', playing);
};
$('#only').onclick = function () {
  onlyBreak = !onlyBreak;
  this.classList.toggle('on', onlyBreak);
  render();
};
$('#all').onclick = function () {
  playing = false;
  $('#play').classList.remove('on');
  $('#play').textContent = '播放流转';
  onlyBreak = false;
  $('#only').classList.remove('on');
  render();
};
render();
"""


def load(path, default):
    if not os.path.exists(path):
        return default
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("review_dir")
    ap.add_argument("--out", default=None)
    ap.add_argument("--title", default=None)
    args = ap.parse_args()

    root = args.review_dir
    flows = load(os.path.join(root, "flows.json"), {"scenarios": []})
    dmap = load(os.path.join(root, "data-map.json"), {"records": []})
    issues = load(os.path.join(root, "issues.json"), {"issues": []})
    models = load(os.path.join(root, "models.json"), {"models": []})
    assumed_data = set()
    for m in models.get("models") or []:
        if m.get("status") == "assumed":
            assumed_data.update(m.get("data") or [])

    data = {r.get("id"): r for r in dmap.get("records") or []}
    open_issues = [i for i in issues.get("issues") or [] if i.get("status") == "open"]

    scenarios = []
    broken_cnt = 0
    broken_ids = []
    undef_cnt = 0
    seen_issue = {}
    for sc in flows.get("scenarios") or []:
        notes = []
        broken = (sc.get("certainty") or 0) < 2

        steps = []
        thin_steps, cross_targets, cross_src = [], {}, {}
        for st in sc.get("steps") or []:
            from_, to_ = st.get("from") or "", st.get("to") or ""
            hard, guessed = [], []
            for did in st.get("data") or []:
                rec = data.get(did)
                if rec and rec.get("certainty", 2) == 0:
                    if did in assumed_data:
                        guessed.append(rec)
                    else:
                        hard.append(rec)
            status = BREAK_LEVEL.get("dataCertaintyZero", "break") if hard else                 "assumed" if guessed else                 BREAK_LEVEL.get("crossSystem", "warn") if (
                from_ and to_ and from_ != to_) else "ok"
            if hard:
                notes.append({
                    "level": BREAK_LEVEL.get("dataCertaintyZero", "break"),
                    "where": "第 %s 步" % st.get("no"),
                    "text": "用到的数据连定义都没有：%s。" % "、".join(
                        m.get("name") or m.get("id") for m in hard[:3]),
                    "risk": "这一步没法落地，开发只能先编。",
                })
            else:
                empt = [did for did in (st.get("data") or [])
                        if (data.get(did) or {}).get("certainty", 2) < 2
                        and did not in assumed_data]
                if empt:
                    thin_steps.append(str(st.get("no")))
                if from_ and to_ and from_ != to_:
                    cross_targets.setdefault(to_, []).append(str(st.get("no")))
                    cross_src.setdefault(to_, from_)
            steps.append({"no": st.get("no"), "act": html.escape(st.get("act") or ""),
                          "from": html.escape(from_ or "—"), "to": html.escape(to_ or "—"),
                          "status": status})

        if thin_steps:
            allthin = len(thin_steps) == len(steps)
            blanks = [data.get(d, {}).get("name") or d
                      for st in (sc.get("steps") or [])
                      for d in (st.get("data") or [])
                      if (data.get(d) or {}).get("certainty", 2) < 2]
            shown = "、".join(dict.fromkeys(blanks))[:40]
            notes.insert(0, {
                "level": BREAK_LEVEL.get("scenarioCertainty", "warn"),
                "where": "全流程" if allthin else "第 %s 步" % "、".join(thin_steps),
                "text": "用到的 %d 项数据还没定清楚：%s。" % (len(set(blanks)), shown),
                "risk": "口径可能变，这里的产出先别当成准的。",
            })
        for target, nos in cross_targets.items():
            notes.append({
                "level": "warn",
                "where": "第 %s 步" % "、".join(nos),
                "text": "「%s」→「%s」之间怎么对接没写：谁发起、失败怎么办。" % (
                    html.escape(cross_src.get(target) or "外部系统"), html.escape(target)),
                "risk": "同步失败时这一步会静默卡住。",
            })

        hit = [i for i in open_issues if set(i.get("nodes") or []) & set(sc.get("nodes") or [])]
        for it in hit[:3]:
            if it.get("id") in seen_issue:
                notes.append({"level": "same", "where": it.get("id") or "",
                              "text": "已在 %s 详述。" % seen_issue[it.get("id")], "risk": ""})
                continue
            seen_issue[it.get("id")] = sc.get("id")
            body = html.escape(it.get("object") or it.get("title") or "")
            risk = html.escape(it.get("impact") or "")
            notes.append({
                "level": BREAK_LEVEL.get("issueBlocker", "break")
                if it.get("severity") == "blocker" else "warn",
                "where": it.get("id") or "",
                "text": body[:120] + ("…" if len(body) > 120 else ""),
                "risk": risk[:80] + ("…" if len(risk) > 80 else ""),
            })

        if not sc.get("downstream"):
            notes.append({"level": "warn", "where": "收尾", "text": "这条场景没有下游。",
                          "risk": "要么是流程走完了，要么是没人接——原型里看不出来。"})
        if (sc.get("certainty") if sc.get("certainty") is not None else 2) < 2:
            notes.insert(0, {
                "level": BREAK_LEVEL.get("scenarioCertainty", "warn"),
                "where": "这条场景本身",
                "text": "还没有定清楚：触发条件、步骤或产出缺项。",
                "risk": "照着做会中途卡住，或者做完发现方向不对。",
            })
            undef_cnt += 1

        has_assumed = any(x["status"] == "assumed" for x in steps)
        has_break = any(x["level"] == "break" for x in notes)
        has_warn = any(x["level"] == "warn" for x in notes)
        level = "break" if has_break else ("conditional" if has_assumed
                                          else ("warn" if has_warn else "ok"))
        if level == "break":
            broken_cnt += 1
            broken_ids.append(sc.get("id"))
        scenarios.append({
            "id": sc.get("id"), "name": html.escape(sc.get("name") or ""),
            "level": level, "broken": level != "ok", "steps": steps, "notes": notes[:8],
        })

    total_steps = sum(len(s["steps"]) for s in scenarios)
    title = args.title or "业务流程图 · " + os.path.basename(os.path.abspath(root))
    stamp = datetime.now(TZ).strftime("%Y-%m-%d %H:%M")

    page = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>%s</title><style>%s</style></head>
<body><div class="wrap">
<h1>%s</h1>
<div class="sub">%d 条场景 · %d 条走不通 · %d 条未定清 · %d 个步骤 ｜ 生成于 %s%s</div>
<div class="sum">
  <div class="card"><b>%d</b><span>场景总数</span></div>
  <div class="card"><b style="color:#b91c1c">%d</b><span>走不通</span></div>
  <div class="card"><b style="color:#b45309">%d</b><span>未定清</span></div>
  <div class="card"><b>%d</b><span>步骤总数</span></div>
  <div class="card"><b>%d</b><span>问题描述条数</span></div>
</div>
<div class="legend">
  <span><i style="background:#f9fafb;border:1px solid #e5e7eb"></i>正常</span>
  <span><i style="background:#fffbeb;border:1px solid #fcd34d"></i>有隐患</span>
  <span><i style="background:#fef2f2;border:1px solid #fca5a5"></i>断点</span>
  <span><i style="background:#bfdbfe"></i>跨系统</span>
</div>
<div class="toolbar">
  <button id="play">播放流转</button>
  <button id="only">只看走不通的</button>
  <button id="all">重置</button>
</div>
<div id="scenes"></div>
<footer>由 prd-check 生成 · 断点停住的地方，就是这份原型说不下去的地方</footer>
</div>
<script>window.__FLOWS__ = %s;</script>
<script>%s</script>
</body></html>""" % (
        html.escape(title), CSS, html.escape(title),
        len(scenarios), broken_cnt, undef_cnt, total_steps, stamp,
        ("<br>走不通的场景：" + "、".join(broken_ids)) if broken_ids else "",
        len(scenarios), broken_cnt, undef_cnt, total_steps,
        sum(len(s["notes"]) for s in scenarios),
        json.dumps({"scenarios": scenarios}, ensure_ascii=False),
        JS,
    )

    out = args.out or os.path.join(root, "flow.html")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(page)
    print("业务流程图：%s（%d 条场景，%d 条走不通，%d 条未定清，%d 步）"
          % (out, len(scenarios), broken_cnt, undef_cnt, total_steps))


if __name__ == "__main__":
    sys.exit(main())
