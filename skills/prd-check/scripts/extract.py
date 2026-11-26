#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prd-check · 原型抽取器

把 MD / HTML 需求原型抽取为两份确定性产物，供后续建树、打分与校验引用：

  source.md       带 [L###] 锚点的规范化原文，模型据此引用证据（quots）
  inventory.json  结构单元清单：标题 / 表格列 / 表单控件 / 按钮 / 链接 / 容器 / 图片

锚点统一写作 src:<相对路径>#L<行号>，行号取原文件真实行号，可用编辑器直接定位。

零第三方依赖，仅用标准库。

用法:
  python extract.py <文件或目录> --out <review目录>
  python extract.py <文件或目录> --out <review目录> --name 订单系统
"""

import argparse
import hashlib
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser

TZ = timezone(timedelta(hours=8))
HTML_EXT = {".html", ".htm"}
MD_EXT = {".md", ".markdown"}

VOID_TAGS = {
    "br", "img", "input", "hr", "meta", "link", "area", "base",
    "col", "embed", "param", "source", "track", "wbr",
}

# 文本在此类标签处断块，避免行内标签把一句话切碎
BLOCK_TAGS = {
    "p", "div", "li", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6",
    "tr", "table", "thead", "tbody", "ul", "ol", "form", "section",
    "article", "header", "footer", "main", "aside", "nav", "dt", "dd",
    "figcaption", "dl", "br", "select", "option", "fieldset",
}

# 容器识别的类名后缀 —— 顺序即优先级，drawer 必须先于 dialog 判断
CONTAINER_SUFFIXES = [
    ("drawer", "drawer"),
    ("modal", "dialog"),
    ("dialog", "dialog"),
    ("popup", "dialog"),
    ("popover", "popover"),
    ("tooltip", "popover"),
    ("dropdown", "popover"),
    ("tab-pane", "tab"),
    ("tabpanel", "tab"),
    ("collapse", "panel"),
    ("accordion", "panel"),
    ("page", "page"),
]

SKIP_TAGS = {"head", "script", "style", "noscript", "template"}
BOOL_ATTRS = {"required", "disabled", "readonly", "multiple"}
CONTROL_KEEP = {
    "type", "name", "placeholder", "required", "maxlength", "pattern",
    "value", "min", "max", "step", "disabled", "readonly", "multiple", "rows",
}


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def read_text(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return fh.read()


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return "sha256:" + h.hexdigest()[:16]


def collect_files(target):
    """返回 [(绝对路径, 相对标识, 扩展名)]，按相对路径排序保证顺序稳定。"""
    target = os.path.abspath(target)
    if os.path.isfile(target):
        return [(target, os.path.basename(target), os.path.splitext(target)[1].lower())]
    found = []
    for base, dirs, files in os.walk(target):
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d != "review")
        for name in sorted(files):
            ext = os.path.splitext(name)[1].lower()
            if ext in HTML_EXT or ext in MD_EXT:
                full = os.path.join(base, name)
                rel = os.path.relpath(full, target).replace("\\", "/")
                found.append((full, rel, ext))
    found.sort(key=lambda item: item[1])
    return found


def classify_container(tag, attrs):
    """判断开始标签是否开启一个容器层。返回 layerKind 或 None。"""
    if tag == "dialog":
        return "dialog"
    role = (attrs.get("role") or "").lower()
    if role in ("dialog", "alertdialog"):
        return "dialog"
    tokens = []
    for key in ("class", "id"):
        for token in re.split(r"[\s_]+", (attrs.get(key) or "").lower()):
            if token:
                tokens.append(token)
    for token in tokens:
        for suffix, kind in CONTAINER_SUFFIXES:
            if token == suffix or token.endswith(suffix):
                return kind
    return None


class Annotator(HTMLParser):
    """把 HTML 渲染成带行锚点的结构化骨架，并收集结构单元。"""

    def __init__(self, rel):
        super().__init__(convert_charrefs=True)
        self.rel = rel
        self.blocks = []
        self.stack = []
        self.container_seq = 0
        self.unit_seq = 0
        self.containers = []
        self.units = []
        self.text_buf = []
        self.text_line = None
        self.skip_stack = []
        self.capture = None

    # ---------- 输出 ----------

    def anchor(self, line):
        return "src:%s#L%d" % (self.rel, line)

    def emit(self, line, tag, text):
        text = (text or "").strip()
        if not text:
            return
        if len(text) > 500:
            text = text[:500] + " …"
        self.blocks.append("[L%-4d] %-12s %s" % (line, tag, text))

    def flush_text(self):
        if not self.text_buf:
            return
        text = re.sub(r"\s+", " ", "".join(self.text_buf)).strip()
        line = self.text_line
        self.text_buf = []
        self.text_line = None
        if len(text) >= 2:
            self.emit(line, "TEXT", text)

    def add_unit(self, unit, line, label, attrs=None, container=None):
        self.unit_seq += 1
        record = {
            "id": "U%04d" % self.unit_seq,
            "anchor": self.anchor(line),
            "unit": unit,
            "label": (label or "").strip()[:120],
        }
        if attrs:
            record["attrs"] = attrs
        if container:
            record["container"] = container
        self.units.append(record)
        return record

    # ---------- 解析回调 ----------

    def handle_starttag(self, tag, attrs_tuple):
        if tag in SKIP_TAGS:
            self.skip_stack.append(tag)
            return
        if self.skip_stack:
            return
        line = self.getpos()[0]
        attrs = {}
        for key, value in attrs_tuple:
            key = key.lower()
            if key in BOOL_ATTRS:
                attrs[key] = True if value in (None, "", key, "true") else value
            else:
                attrs[key] = value

        if tag in BLOCK_TAGS:
            self.flush_text()

        if self.capture and attrs.get("data-tip"):
            self.capture.setdefault("tips", []).append(attrs["data-tip"])

        if self.capture and self.capture["unit"] == "select" and tag == "option":
            self.capture["pending_option"] = {"value": attrs.get("value") or "", "text": []}
            if tag not in VOID_TAGS:
                self.stack.append({"tag": tag, "container": None})
            return

        if self.capture and self.capture.get("unit") == "column":
            cls = (attrs.get("class") or "").lower()
            # 表头里嵌的下拉菜单/筛选控件不是列名，先把已经收到的表头文字收尾
            if tag in ("input", "select", "button", "textarea") or any(
                    k in cls for k in ("pick", "pop", "dropdown", "menu")):
                self.end_capture()

        kind = classify_container(tag, attrs)
        if kind:
            self.flush_text()
            self.container_seq += 1
            cid = "C%04d" % self.container_seq
            parent = None
            for entry in reversed(self.stack):
                if entry.get("container"):
                    parent = entry["container"]
                    break
            record = {
                "id": cid,
                "kind": kind,
                "label": self.container_label(attrs),
                "anchor": self.anchor(line),
                "line": line,
            }
            if parent:
                record["parent"] = parent
            self.containers.append(record)
            self.emit(line, "OPEN", "%s %s" % (kind, record["label"]))

        entry = {"tag": tag, "container": None}
        if kind:
            entry["container"] = cid
        if tag not in VOID_TAGS:
            self.stack.append(entry)

        if tag == "input":
            keep = {k: v for k, v in attrs.items() if k in CONTROL_KEEP}
            label = attrs.get("placeholder") or attrs.get("name") or attrs.get("id") or ""
            self.add_unit("control", line, label, dict(tag="input", **keep),
                          self.current_container_id())
            self.emit(line, "CONTROL", "input%s — %s" % (self.attr_text(keep), label))
        elif tag == "textarea":
            keep = {k: v for k, v in attrs.items() if k in CONTROL_KEEP}
            label = attrs.get("placeholder") or attrs.get("name") or ""
            self.add_unit("control", line, label, dict(tag="textarea", **keep),
                          self.current_container_id())
            self.emit(line, "CONTROL", "textarea%s — %s" % (self.attr_text(keep), label))
        elif tag == "select":
            keep = {k: v for k, v in attrs.items() if k in CONTROL_KEEP}
            label = attrs.get("name") or attrs.get("id") or ""
            record = self.add_unit("control", line, label,
                                   dict(tag="select", options=[], **keep),
                                   self.current_container_id())
            self.emit(line, "CONTROL", "select%s — %s" % (self.attr_text(keep), label))
            self.begin_capture("select", line, record, tag="select")
        elif tag == "img":
            src = attrs.get("src") or ""
            alt = attrs.get("alt") or ""
            self.add_unit("image", line, alt or src, {"src": src}, self.current_container_id())
            self.emit(line, "IMAGE", "%s %s（内容不可解析）" % (src, alt))
        elif tag in ("th", "button", "a", "label", "h1", "h2", "h3", "h4", "h5", "h6"):
            unit = {"th": "column", "button": "button", "a": "link", "label": "label"}.get(tag)
            if tag.startswith("h"):
                unit = "heading"
            self.begin_capture(unit, line, None, tag=tag, attrs=attrs)

    def handle_endtag(self, tag):
        if self.skip_stack:
            if tag == self.skip_stack[-1]:
                self.skip_stack.pop()
            return
        if tag in BLOCK_TAGS:
            self.flush_text()
        if self.capture and tag == "option" and self.capture["unit"] == "select":
            self.finish_option(self.capture)
        if self.capture and self.capture.get("tag") == tag:
            self.end_capture()
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index]["tag"] == tag:
                closed = self.stack[index:]
                del self.stack[index:]
                for item in reversed(closed):
                    if item.get("container"):
                        record = next((c for c in self.containers if c["id"] == item["container"]), None)
                        if record:
                            self.emit(self.getpos()[0], "CLOSE",
                                      "%s %s" % (record["kind"], record["label"]))
                            self.flush_text()
                return

    def handle_data(self, data):
        if self.skip_stack:
            return
        if self.capture is not None:
            if self.capture["unit"] == "select":
                pending = self.capture.get("pending_option")
                if pending is not None:
                    pending["text"].append(data)
            else:
                self.capture["text"].append(data)
            return
        if not data.strip():
            return
        if self.text_line is None:
            self.text_line = self.getpos()[0]
        self.text_buf.append(data)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if tag not in VOID_TAGS:
            self.handle_endtag(tag)

    # ---------- 捕获 ----------

    def begin_capture(self, unit, line, record, tag=None, attrs=None):
        if self.capture:
            self.end_capture()
        self.capture = {
            "unit": unit,
            "line": line,
            "text": [],
            "record": record,
            "tag": tag,
            "attrs": attrs or {},
            "pending_option": None,
            "tips": [],
            "options": [],
        }

    def finish_option(self, cap=None):
        cap = cap or self.capture
        if not cap:
            return
        pending = cap.get("pending_option")
        if not pending:
            return
        text = re.sub(r"\s+", " ", "".join(pending["text"])).strip()
        cap["options"].append({"label": text, "value": pending["value"]})
        cap["pending_option"] = None

    def end_capture(self):
        cap = self.capture
        self.capture = None
        if not cap:
            return
        unit = cap["unit"]
        if unit == "select":
            self.finish_option(cap)
            record = cap["record"]
            if record is not None:
                record["attrs"]["options"] = cap["options"]
            pairs = ["%s%s" % (o["label"] or o["value"],
                               ("(%s)" % o["value"]) if o["value"] and o["value"] != o["label"] else "")
                     for o in cap["options"]]
            self.emit(cap["line"], "OPTIONS", " | ".join(pairs) or "（无选项）")
            return
        text = re.sub(r"\s+", " ", "".join(cap["text"])).strip()
        if unit == "heading" and text:
            level = cap["tag"]
            self.emit(cap["line"], level.upper(), text)
            self.add_unit("heading", cap["line"], text, {"level": int(level[1])},
                          self.current_container_id())
            return
        if not text:
            return
        tips = "；".join(dict.fromkeys(cap.get("tips") or []))
        if tips:
            text = "%s  →提示：%s" % (text, tips)
        if unit == "column":
            self.emit(cap["line"], "COLUMN", text)
            self.add_unit("column", cap["line"], text, None, self.current_container_id())
        elif unit == "button":
            self.emit(cap["line"], "BUTTON", text)
            self.add_unit("button", cap["line"], text, None, self.current_container_id())
        elif unit == "link":
            href = cap["attrs"].get("href") or ""
            self.emit(cap["line"], "LINK", "%s → %s" % (text, href or "（无 href）"))
            self.add_unit("link", cap["line"], text, {"href": href}, self.current_container_id())
        elif unit == "label":
            self.emit(cap["line"], "LABEL", text)
            self.add_unit("label", cap["line"], text, None, self.current_container_id())

    def current_container_id(self):
        for entry in reversed(self.stack):
            if entry.get("container"):
                return entry["container"]
        return None

    @staticmethod
    def attr_text(attrs):
        if not attrs:
            return ""
        parts = []
        for key in ("type", "name", "placeholder", "required", "maxlength", "pattern", "min", "max"):
            if key not in attrs:
                continue
            value = attrs[key]
            if value is True:
                parts.append(key)
            elif isinstance(value, str) and not value.strip():
                continue
            else:
                parts.append("%s=%s" % (key, value))
        return ("[%s]" % ",".join(parts)) if parts else ""

    @staticmethod
    def container_label(attrs):
        for key in ("aria-label", "title"):
            if attrs.get(key):
                return attrs[key]
        tokens = []
        for key in ("id", "class"):
            for token in re.split(r"[\s_]+", (attrs.get(key) or "").lower()):
                if token:
                    tokens.append(token)
        for token in tokens:
            for suffix, _ in CONTAINER_SUFFIXES:
                if token == suffix or token.endswith(suffix):
                    return token
        return "未命名容器"


def demote_wrappers(inventory):
    """把「一个容器占了整页六成以上单元」的非页面容器降级为普通包装。

    SPA 常见写法：整个应用套在一个 class 带 drawer 的壳里。照它建层，
    底下所有内容都会挂到同一个假抽屉上，树就废了。
    """
    per_file = {}
    for unit in inventory["units"]:
        per_file.setdefault(unit.get("file"), []).append(unit)
    drop = set()
    for fname, units in per_file.items():
        if len(units) < 20:
            continue
        share = {}
        for unit in units:
            cid = unit.get("container")
            if cid:
                share[cid] = share.get(cid, 0) + 1
        for record in inventory["containers"]:
            if record.get("file") != fname:
                continue
            if record.get("kind") == "page":
                continue
            if share.get(record["id"], 0) > len(units) * 0.6:
                drop.add(record["id"])
    if drop:
        inventory["containers"] = [c for c in inventory["containers"] if c["id"] not in drop]
        for unit in inventory["units"]:
            if unit.get("container") in drop:
                unit["container"] = None
    return len(drop)


def extract_html(full, rel):
    parser = Annotator(rel)
    try:
        parser.feed(read_text(full))
        parser.close()
    except Exception as exc:
        import traceback
        print("[warn] %s 解析异常：%s" % (rel, exc), file=sys.stderr)
        print(traceback.format_exc(), file=sys.stderr)
    parser.flush_text()
    return parser.blocks, parser.units, parser.containers


def extract_md(full, rel):
    blocks = []
    for index, raw in enumerate(read_text(full).splitlines(), 1):
        line = raw.rstrip()
        if not line.strip():
            continue
        if len(line) > 500:
            line = line[:500] + " …"
        blocks.append("[L%-4d] %-12s %s" % (index, "MD", line))
    return blocks


def build(target, out_dir, name=None):
    files = collect_files(target)
    if not files:
        raise SystemExit("未找到 .md / .html 原型文件：%s" % target)
    if name is None:
        if os.path.isdir(target):
            name = os.path.basename(os.path.abspath(target))
        else:
            name = os.path.splitext(os.path.basename(target))[0]

    inventory = {
        "schemaVersion": "1.0",
        "name": name,
        "generatedAt": now_iso(),
        "source": os.path.abspath(target).replace("\\", "/"),
        "files": [],
        "containers": [],
        "units": [],
    }
    sections = []
    container_seq = 0

    for full, rel, ext in files:
        if ext in HTML_EXT:
            blocks, units, containers = extract_html(full, rel)
            local_to_global = {}
            for record in containers:
                container_seq += 1
                new_id = "C%04d" % container_seq
                local_to_global[record["id"]] = new_id
                mapped = {
                    "id": new_id,
                    "kind": record["kind"],
                    "label": record["label"],
                    "anchor": record["anchor"],
                    "line": record["line"],
                    "file": rel,
                }
                if record.get("parent") and record["parent"] in local_to_global:
                    mapped["parent"] = local_to_global[record["parent"]]
                inventory["containers"].append(mapped)
            for unit in units:
                if unit.get("container"):
                    unit["container"] = local_to_global.get(unit["container"])
            inventory["units"].extend(units)
            kind = "html"
        else:
            blocks = extract_md(full, rel)
            kind = "md"

        inventory["files"].append({
            "path": rel,
            "kind": kind,
            "lines": read_text(full).count("\n") + 1,
            "hash": sha256(full),
        })
        body = "\n".join(blocks) if blocks else "（无可抽取内容）"
        sections.append("## %s\n\n```\n%s\n```\n" % (rel, body))

    header = [
        "# 原型抽取：%s" % name,
        "",
        "> 生成时间 %s ｜ 文件 %d ｜ 结构单元 %d ｜ 候选容器 %d"
        % (now_iso(), len(inventory["files"]), len(inventory["units"]), len(inventory["containers"])),
        "> 锚点格式 `src:<相对路径>#L<行号>`，行号取原文件真实行号，可用编辑器直接跳转。",
        "> 本文件由 extract.py 生成，勿手工编辑；重新抽取直接覆盖。",
        "",
        "## 单元索引",
        "",
        "| 锚点 | 类型 | 标签 |",
        "|---|---|---|",
    ]
    for unit in inventory["units"][:400]:
        header.append("| `%s` | %s | %s |"
                      % (unit["anchor"], unit["unit"], (unit["label"] or "").replace("|", "/")))
    if len(inventory["units"]) > 400:
        header.append("| … | | 其余 %d 项见 inventory.json |" % (len(inventory["units"]) - 400))
    header.extend(["", "---", ""])

    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "source.md"), "w", encoding="utf-8", newline="\n") as fh:
        fh.write("\n".join(header) + "\n" + "\n".join(sections))
    with open(os.path.join(out_dir, "inventory.json"), "w", encoding="utf-8", newline="\n") as fh:
        json.dump(inventory, fh, ensure_ascii=False, indent=2)

    print("已抽取 %d 个文件 → %s" % (len(inventory["files"]), out_dir))
    dropped = demote_wrappers(inventory)
    if dropped:
        print("  降级包装容器 %d 个（占整页六成以上单元，按普通包装处理）" % dropped)
    print("  结构单元 %d ｜ 候选容器 %d" % (len(inventory["units"]), len(inventory["containers"])))
    for record in inventory["containers"]:
        print("  · [%s] %-8s %-22s %s" % (record["id"], record["kind"], record["label"], record["anchor"]))
    return inventory


def main():
    parser = argparse.ArgumentParser(description="prd-check 原型抽取器")
    parser.add_argument("target", help="原型文件或目录")
    parser.add_argument("--out", required=True, help="输出目录，通常为 review/<原型名>")
    parser.add_argument("--name", default=None, help="原型名称，默认取目录名或文件名")
    args = parser.parse_args()
    build(args.target, args.out, args.name)


if __name__ == "__main__":
    main()
