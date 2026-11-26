#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""prd-check · 结构校验与统计

对 review/<原型名>/relation.json 做三件事，顺序固定：

  --assign-ids  按 id-map.json 注册表分配 / 复用节点编号，派生 path，解析符号引用
  --validate    校验节点类型、父子边、层触发、确定性归因一致性、引用对称性
  --stats       计算明确度、P0 阻断、覆盖缺口，写出 stats.json

不带参数时三步全跑，可重复执行（幂等）。

用法:
  python check.py review/订单系统
  python check.py review/订单系统 --validate
  python check.py review/订单系统 --stats --prune
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

TZ = timezone(timedelta(hours=8))

RULES_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "references", "rules.json")
with open(RULES_PATH, encoding="utf-8") as _fh:
    RULES = json.load(_fh)
ID_ORDER = ["D", "L", "M", "F"]
KIND_PREFIX = {"module": "D", "layer": "L", "model": "M", "element": "F"}
PREFIX_KIND = {v: k for k, v in KIND_PREFIX.items()}
ID_RE = re.compile(r"^([DLMF])(\d{3,4})$")
ANCHOR_RE = re.compile(r"^src:(.+?)#L(\d+)(?:-L(\d+))?$")

LAYER_KINDS = {"page", "dialog", "drawer", "popover", "tab", "panel", "step", "region"}
NEEDS_TRIGGER = {"dialog", "drawer", "popover"}
ELEMENT_TYPES = {
    "text", "number", "money", "enum", "datetime", "bool", "relation",
    "computed", "file", "action", "rule", "state", "permission", "constraint",
}
CROSS_TYPES = {"rule", "state", "permission", "constraint", "action"}
COVER_UNITS = {"control", "column", "button", "link"}
PRIORITIES = {"P0", "P1", "P2"}
CHROME_LABELS = {"‹", "›", "取消", "保存", "取消选择", "确定", "关闭", "上一步", "下一步"}
GENERIC_LABELS = {"请选择", "请输入", "搜索...", "搜索", ""}
SOURCES = {"input", "relation", "user"}
ISSUE_EFFORT = {"confirm", "decide", "redesign"}
EFFORT_LABEL = {"confirm": "一句话确认", "decide": "需出规则", "redesign": "需改原型"}
EFFORT_RANK = {"confirm": 1, "decide": 2, "redesign": 3}
BD_CATEGORIES = {"master", "dictionary", "config", "document", "log"}
BD_PERSISTENCE = {"main", "snapshot", "index"}
BD_RE = re.compile(r"^BD-\d{3}$")
SC_RE = re.compile(r"^SC-\d{3}$")
PRIORITY_WEIGHT = {"P0": 3, "P1": 2, "P2": 1}
CONTAINER_WEIGHT = 2


def now_iso():
    return datetime.now(TZ).isoformat(timespec="seconds")


def load_json(path, default=None):
    if not os.path.exists(path):
        return default
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def save_json(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


def normalize_name(name):
    text = (name or "").strip().lower()
    text = text.replace("\u3000", " ")
    text = re.sub(r"[\s]+", " ", text)
    return text


def id_sort_key(node_id):
    match = ID_RE.match(node_id or "")
    if not match:
        return (99, 0)
    return (ID_ORDER.index(match.group(1)), int(match.group(2)))


def walk(tree, depth=1, parent=None):
    """深度优先遍历，产出 (node, depth, parent)。root 本身不产出。"""
    for child in tree.get("children", []) or []:
        yield child, depth, parent
        for item in walk(child, depth + 1, child):
            yield item


class Review:
    def __init__(self, review_dir):
        self.dir = os.path.abspath(review_dir)
        self.relation_path = os.path.join(self.dir, "relation.json")
        self.idmap_path = os.path.join(self.dir, "id-map.json")
        self.issues_path = os.path.join(self.dir, "issues.json")
        self.inventory_path = os.path.join(self.dir, "inventory.json")
        self.stats_path = os.path.join(self.dir, "stats.json")
        self.relation = load_json(self.relation_path)
        if self.relation is None:
            raise SystemExit("缺少 relation.json：%s" % self.relation_path)
        self.idmap = load_json(self.idmap_path, default={
            "version": 1, "counters": {"D": 0, "L": 0, "M": 0, "F": 0},
            "keys": {}, "tombstones": [],
        })
        self.inventory = load_json(self.inventory_path)
        self.data_path = os.path.join(self.dir, "data-map.json")
        self.flows_path = os.path.join(self.dir, "flows.json")
        self.data_map = load_json(self.data_path, default={"schemaVersion": "1.0", "records": []})
        self.flows = load_json(self.flows_path, default={"schemaVersion": "1.0", "scenarios": []})
        self.issues = load_json(self.issues_path, default={"issues": []})
        self.models_path = os.path.join(self.dir, "models.json")
        self.models = load_json(self.models_path, default={"models": []})
        self.nodes = []          # 按遍历顺序
        self.errors = []
        self.warnings = []

    # ------------------------------------------------------------------ 通用

    def refresh(self):
        self.nodes = [(node, depth, parent) for node, depth, parent in walk(self.relation["tree"])]

    def name_index(self):
        index = {}
        for node, _, _ in self.nodes:
            if node.get("name"):
                index.setdefault(normalize_name(node["name"]), []).append(node.get("id"))
        return index

    def count_by_kind(self):
        counts = {"module": 0, "layer": 0, "model": 0, "element": 0}
        for node, _, _ in self.nodes:
            kind = node.get("kind")
            if kind in counts:
                counts[kind] += 1
        counts["total"] = sum(counts[k] for k in ("module", "layer", "model", "element"))
        return counts

    # -------------------------------------------------------------- assign-ids

    def assign_ids(self, prune=False):
        counters = self.idmap.setdefault("counters", {"D": 0, "L": 0, "M": 0, "F": 0})
        keys = self.idmap.setdefault("keys", {})
        seen_keys = set()
        used_ids = set()
        id_owner = {e.get("id"): k for k, e in keys.items() if e.get("status") == "active"}
        created, reused = [], []

        def next_id(kind):
            prefix = KIND_PREFIX[kind]
            counters[prefix] = int(counters.get(prefix, 0)) + 1
            width = 4 if prefix == "F" else 3
            return prefix + str(counters[prefix]).zfill(width)

        def visit(node, parent_id, parent_path):
            kind = node.get("kind")
            if kind not in KIND_PREFIX:
                self.errors.append({"code": "E-KIND", "where": node.get("name", "?"),
                                    "msg": "未知 kind：%r" % kind})
                return
            key = "%s:%s/%s" % (kind, parent_id, normalize_name(node.get("name")))
            entry = keys.get(key)
            node_id = None
            if entry and entry.get("status") == "active":
                node_id = entry["id"]
                if node_id in used_ids:
                    self.errors.append({"code": "E-DUPID", "where": key,
                                        "msg": "注册表编号重复使用：%s" % node_id})
                    node_id = None
                else:
                    reused.append(node_id)
            elif entry and entry.get("status") == "tombstoned" and entry.get("id") not in used_ids:
                node_id = entry["id"]
                entry["status"] = "active"
                entry.pop("tombstonedAt", None)
                self.idmap["tombstones"] = [i for i in self.idmap.get("tombstones", []) if i != node_id]
                reused.append(node_id)
            if node_id is None:
                candidate = node.get("id")
                match = ID_RE.match(candidate or "")
                owner = id_owner.get(candidate)
                if (match and match.group(1) == KIND_PREFIX[kind]
                        and candidate not in used_ids and owner in (None, key)):
                    node_id = candidate
                else:
                    node_id = next_id(kind)
                keys[key] = {"id": node_id, "firstSeen": now_iso(), "status": "active"}
                id_owner[node_id] = key
                created.append((node_id, node.get("name", "")))
            else:
                keys[key]["lastSeen"] = now_iso()
            match = ID_RE.match(node_id)
            if match:
                prefix = match.group(1)
                counters[prefix] = max(int(counters.get(prefix, 0)), int(match.group(2)))
            node["id"] = node_id
            used_ids.add(node_id)
            seen_keys.add(key)
            path = ("%s/%s" % (parent_path, node_id)).strip("/")
            node["path"] = path
            for child in node.get("children", []) or []:
                visit(child, node_id, path)

        for child in self.relation["tree"].get("children", []) or []:
            visit(child, "", "")

        unseen = []
        for key, entry in keys.items():
            if entry.get("status") == "active" and key not in seen_keys:
                unseen.append({"key": key, "id": entry.get("id")})
                if prune:
                    entry["status"] = "tombstoned"
                    entry["tombstonedAt"] = now_iso()
                    if entry.get("id") and entry["id"] not in self.idmap.setdefault("tombstones", []):
                        self.idmap["tombstones"].append(entry["id"])

        self.refresh()
        self.resolve_refs()
        self.relation["prd"] = self.relation.get("prd", {})
        self.relation["prd"]["updatedAt"] = now_iso()
        self.idmap["updatedAt"] = now_iso()
        save_json(self.relation_path, self.relation)
        save_json(self.idmap_path, self.idmap)
        self.refresh()
        print("编号：新增 %d ｜ 复用 %d ｜ 未出现 %d%s"
              % (len(created), len(reused), len(unseen), "（已墓碑）" if prune else ""))
        for node_id, name in created:
            print("  + %-6s %s" % (node_id, name))
        if unseen and not prune:
            for item in unseen:
                print("  ? %-6s 注册表中存在但本次未出现：%s" % (item["id"], item["key"]))
        self.diff = {"created": created, "unseen": unseen}

    def resolve_refs(self):
        index = self.name_index()

        paths = {}
        for _node, _, _ in self.nodes:
            paths[_node.get("id")] = str(_node.get("path") or _node.get("name") or "")

        def narrow(hits, node, parent, prefix=None):
            """同名节点多个时，优先取同级的兄弟节点——弹层的触发按钮通常与它同属一页。

            引用写成 `@点检管理/新建计划` 时，先按祖先路径（prefix）收窄，再走同级收窄。
            """
            if prefix and len(hits) > 1:
                keep = [h for h in hits if paths.get(h, "").startswith(prefix)]
                if len(keep) == 1:
                    return keep
                if keep:
                    hits = keep
            if len(hits) <= 1 or parent is None:
                return hits
            siblings = {c.get("id") for c in parent.get("children", []) or [] if c is not node}
            picked = [i for i in hits if i in siblings]
            return picked if len(picked) == 1 else hits

        for node, _, parent in self.nodes:
            quots = node.get("quots")
            if isinstance(quots, list):
                resolved = []
                for ref in quots:
                    if isinstance(ref, str) and (ref.startswith("node:@") or ref.startswith("@")):
                        # 两种写法都认：node:@名称 和裸写的 @名称
                        raw = ref[6:] if ref.startswith("node:@") else ref[1:]
                        prefix = None
                        if "/" in raw:
                            prefix, raw = raw.rsplit("/", 1)
                        target = normalize_name(raw)
                        hits = narrow([i for i in index.get(target, []) if i], node, parent, prefix)
                        if len(hits) == 1:
                            resolved.append("node:" + hits[0])
                        elif not hits:
                            self.errors.append({"code": "E-REF", "where": node.get("id"),
                                                "msg": "符号引用未命中节点名：%s" % ref})
                            resolved.append(ref)
                        else:
                            self.errors.append({"code": "E-REF", "where": node.get("id"),
                                                "msg": "符号引用歧义：%s → %s" % (ref, hits)})
                            resolved.append(ref)
                    else:
                        resolved.append(ref)
                node["quots"] = resolved
            trigger = node.get("triggerBy")
            if isinstance(trigger, list):
                fixed = []
                for ref in trigger:
                    if isinstance(ref, str) and (ref.startswith("node:@") or ref.startswith("@")):
                        raw = ref[6:] if ref.startswith("node:@") else ref[1:]
                        prefix = None
                        if "/" in raw:
                            prefix, raw = raw.rsplit("/", 1)
                        target = normalize_name(raw)
                        hits = narrow([i for i in index.get(target, []) if i], node, parent, prefix)
                        if len(hits) == 1:
                            fixed.append(hits[0])
                        elif not hits:
                            self.errors.append({"code": "E-TRIG", "where": node.get("id"),
                                                "msg": "triggerBy 未命中节点名：%s" % ref})
                            fixed.append(ref)
                        else:
                            self.errors.append({"code": "E-TRIG", "where": node.get("id"),
                                                "msg": "triggerBy 歧义：%s → %s" % (ref, hits)})
                            fixed.append(ref)
                    else:
                        fixed.append(ref)
                node["triggerBy"] = fixed

    # --------------------------------------------------------------- validate

    def validate(self):
        self.refresh()
        self.validate_models()
        self.validate_assumptions()
        changed = self.sync_backlinks()
        changed = self.sync_issue_links() or changed
        self.verify_anchors()
        ids = {}
        for node, depth, parent in self.nodes:
            node_id = node.get("id")
            kind = node.get("kind")
            where = node_id or node.get("name", "?")
            if not node_id:
                self.errors.append({"code": "E-NOID", "where": where, "msg": "节点缺少 id，先跑 --assign-ids"})
                continue
            if node_id in ids:
                self.errors.append({"code": "E-DUPID", "where": where, "msg": "编号重复"})
            ids[node_id] = node

            match = ID_RE.match(node_id)
            if not match:
                self.errors.append({"code": "E-IDFMT", "where": where, "msg": "编号格式非法"})
            elif PREFIX_KIND.get(match.group(1)) != kind:
                self.errors.append({"code": "E-IDKIND", "where": where,
                                    "msg": "编号前缀 %s 与 kind=%s 不匹配" % (match.group(1), kind)})

            if not node.get("name"):
                self.errors.append({"code": "E-NAME", "where": where, "msg": "缺少 name"})

            expected_path = ("%s/%s" % (parent.get("path", ""), node_id)).strip("/") if parent else node_id
            if node.get("path") != expected_path:
                self.warnings.append({"code": "W-PATH", "where": where,
                                      "msg": "path 与结构不一致，重跑 --assign-ids 修正"})

            priority = node.get("priority", "P1")
            if priority not in PRIORITIES:
                self.errors.append({"code": "E-PRI", "where": where, "msg": "priority 非法：%r" % priority})
            source = node.get("source", "input")
            if source not in SOURCES:
                self.errors.append({"code": "E-SRC", "where": where, "msg": "source 非法：%r" % source})

            self.validate_certainty(node, where)

            quots = node.get("quots", [])
            if not isinstance(quots, list):
                self.errors.append({"code": "E-QUOT", "where": where, "msg": "quots 必须是数组"})
                quots = []
            for ref in quots:
                if not isinstance(ref, str):
                    self.errors.append({"code": "E-QUOT", "where": where, "msg": "quots 元素必须是字符串"})
                    continue
                if ref.startswith("node:"):
                    if ref[5:] not in ids and ref[5:] not in id_map_all(self):
                        self.errors.append({"code": "E-QUOT", "where": where,
                                            "msg": "引用了不存在的节点：%s" % ref})
                elif not ANCHOR_RE.match(ref):
                    self.errors.append({"code": "E-QUOT", "where": where,
                                        "msg": "锚点格式应为 src:<文件>#L<行>，实为 %r" % ref})
                else:
                    span = ANCHOR_RE.match(ref)
                    if span.group(3) and int(span.group(3)) - int(span.group(2))                             > RULES["coverage"]["bigRangeLines"]:
                        self.warnings.append({
                            "code": "W-BIGRANGE", "where": where,
                            "msg": "引用区间跨 %d 行（%s），过宽的区间会稀释覆盖判定，请收窄"
                                   % (int(span.group(3)) - int(span.group(2)), ref)})

            if kind == "element":
                if node.get("type") not in ELEMENT_TYPES:
                    self.errors.append({"code": "E-TYPE", "where": where,
                                        "msg": "要素 type 非法：%r" % node.get("type")})
                if parent and parent.get("kind") in ("module", "layer"):
                    if node.get("type") not in CROSS_TYPES:
                        self.errors.append({
                            "code": "E-EDGE", "where": where,
                            "msg": "数据类要素不得直接挂在模块/层下，请归入模型（当前 type=%s）" % node.get("type"),
                        })
            else:
                if node.get("type") not in (None, "composite"):
                    self.errors.append({"code": "E-TYPE", "where": where,
                                        "msg": "容器节点 type 应为 composite"})
                if not node.get("children") and not node.get("outOfScope"):
                    # 原型里本来就是空页面：允许，但必须说清是「没画」还是「走平台」
                    # 只要有 missing 就说明作者交代过，不再靠关键词猜意图
                    blank = [m for m in (node.get("missing") or []) if str(m).strip()]
                    if blank:
                        self.warnings.append({
                            "code": "W-BLANK", "where": where,
                            "msg": "空白页面已如实记录。确认 missing 里写清了「原型未画」还是「走平台权限中心」"})
                    else:
                        self.errors.append({"code": "E-EMPTY", "where": where,
                                            "msg": "容器节点无子节点。空白页面请保留并在 missing 里写明"
                                                   "「原型未画」或「由平台承接」，不要为了过校验编造子节点"})
                self.validate_children_edge(node, where)

            if kind == "layer":
                layer_kind = node.get("layerKind")
                if layer_kind not in LAYER_KINDS:
                    self.errors.append({"code": "E-LK", "where": where,
                                        "msg": "layerKind 非法：%r" % layer_kind})
                trigger = node.get("triggerBy")
                if layer_kind in NEEDS_TRIGGER:
                    if not trigger:
                        self.errors.append({"code": "E-ORPHAN", "where": where,
                                            "msg": "%s 层缺少 triggerBy（无触发入口）" % layer_kind})
                if trigger:
                    for ref in trigger:
                        target = ids.get(ref)
                        if target is None:
                            self.errors.append({"code": "E-TRIG", "where": where,
                                                "msg": "triggerBy 指向不存在的节点：%s" % ref})
                        elif target.get("kind") != "element":
                            self.errors.append({"code": "E-TRIG", "where": where,
                                                "msg": "triggerBy 必须指向要素节点：%s" % ref})
                        elif target.get("type") not in ("action",):
                            self.warnings.append({"code": "W-TRIG", "where": where,
                                                  "msg": "triggerBy 目标类型为 %s，通常应是 action"
                                                         % target.get("type")})

        for node, _, _ in self.nodes:
            for ref in node.get("quoteds", []) or []:
                if ref not in ids:
                    self.errors.append({"code": "E-BACK", "where": node.get("id"),
                                        "msg": "quoteds 含不存在的节点：%s" % ref})
        self.check_issues(ids)
        self.validate_catalogs(ids)
        self.refresh()
        if changed:
            save_json(self.relation_path, self.relation)
        return self.errors

    def validate_assumptions(self):
        """假设之间的一致性：同一个模型被多条假设分别描述时，最容易互相矛盾。"""
        ledger = (self.issues or {}).get("issues") or []
        keys = {m.get("key") for m in (self.models or {}).get("models") or []}
        by_model = {}
        for item in ledger:
            if item.get("status") != "open" or item.get("resolution") != "assume":
                continue
            az = item.get("assumption") or {}
            for mk in az.get("affects") or []:
                if keys and mk not in keys:
                    self.errors.append({"code": "E-ASSUME", "where": item.get("id"),
                                        "msg": "assumption.affects 指向 models.json 里不存在的模型：%s" % mk})
                    continue
                by_model.setdefault(mk, []).append(item.get("id"))
        for mk, ids in by_model.items():
            if len(ids) >= 2:
                self.warnings.append({"code": "W-ASSUME2", "where": mk,
                                      "msg": "同一模型被 %d 条假设同时描述（%s）——去核对它们有没有互相打架，"
                                             "尤其是状态集、必填项这类会撞车的定义"
                                             % (len(ids), "、".join(ids))})

    def validate_models(self):
        """模型盘点：known / assumed / missing 三态，假设要给依据和字段，缺失要说清为什么不敢假设。"""
        ledger = (self.models or {}).get("models") or []
        if not ledger:
            return
        ids = {node.get("id") for node, _, _ in self.nodes}
        bd = {r.get("id") for r in (self.data_map or {}).get("records") or []}
        seen = set()
        for item in ledger:
            key = item.get("key") or item.get("name")
            if not key:
                self.errors.append({"code": "E-MODEL", "where": "-", "msg": "模型缺 key 或 name"})
                continue
            if key in seen:
                self.errors.append({"code": "E-MODEL", "where": key, "msg": "模型 key 重复"})
            seen.add(key)
            status = item.get("status")
            if status not in ("known", "assumed", "missing"):
                self.errors.append({"code": "E-MODEL", "where": key,
                                    "msg": "status 必须是 known / assumed / missing，实为 %r" % (status,)})
                continue
            for ref in item.get("pages") or []:
                if ref not in ids:
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "关联了不存在的页面：%s" % ref})
            for ref in item.get("data") or []:
                if ref not in bd:
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "关联了不存在的业务数据：%s" % ref})
            if status == "assumed":
                if not (item.get("basis") or "").strip():
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "假设模型必须写 basis：凭什么这么假设"})
                if not (item.get("fields") or []):
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "假设模型必须给出字段清单，否则流程走不通"})
                if not (item.get("why") or "").strip():
                    self.warnings.append({"code": "W-MODEL", "where": key,
                                          "msg": "补一句 why：原型里缺了什么才需要假设"})
            if status == "missing" and not (item.get("cannotAssume") or "").strip():
                self.errors.append({"code": "E-MODEL", "where": key,
                                    "msg": "missing 必须写 cannotAssume：为什么连假设都不敢给"})

            # 接线：known 必须指向树里的模型节点；假设与缺失必须显式标 external
            linked = item.get("node")
            if status == "known":
                if not linked:
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "known 模型必须用 node 指向树里的模型节点，否则盘点只是纸面"})
                elif linked not in ids:
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "node 指向不存在的节点：%s" % linked})
            else:
                if not item.get("external"):
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "%s 模型不在树里，必须标 external: true，别让人以为它建了" % status})
                if linked:
                    self.errors.append({"code": "E-MODEL", "where": key,
                                        "msg": "%s 模型不该同时有 node，它本来就不在树里" % status})

        # 反查：树里的模型节点必须都在盘点里登记过
        registered = {item.get("node") for item in ledger if item.get("node")}
        for node, _, _ in self.nodes:
            nid = node.get("id") or ""
            if node.get("kind") == "model" and not node.get("outOfScope") and nid not in registered:
                self.warnings.append({"code": "W-MODELUNLINKED", "where": nid,
                                      "msg": "树里这个模型没在 models.json 登记：%s。"
                                             "要么补登记，要么它其实是一张页面、不该建成模型"
                                             % (node.get("name") or "")})

    def validate_certainty(self, node, where):
        value = node.get("certainty")
        if value is None:
            self.warnings.append({"code": "W-UNSCORED", "where": where, "msg": "尚未打分（certainty 缺失）"})
            return
        if not isinstance(value, int) or value not in (0, 1, 2):
            self.errors.append({"code": "E-CERT", "where": where,
                                "msg": "certainty 必须是 0/1/2 整数，实为 %r" % (value,)})
            return
        basis = node.get("certaintyBasis") or {}
        for axis in ("E", "C", "X"):
            score = basis.get(axis)
            if not isinstance(score, int) or score not in (0, 1, 2):
                self.errors.append({"code": "E-BASIS", "where": where,
                                    "msg": "certaintyBasis.%s 必须是 0/1/2 整数" % axis})
                return
        if node.get("source") == "user":
            return
        expected = 2 if all(basis[a] == 2 for a in "ECX") else (0 if any(basis[a] == 0 for a in "ECX") else 1)
        if expected != value:
            self.errors.append({"code": "E-CERTMAP", "where": where,
                                "msg": "certainty=%d 与归因 E%d/C%d/X%d 推出 %d 不符"
                                       % (value, basis["E"], basis["C"], basis["X"], expected)})
        if value == 2 and not node.get("quots"):
            self.errors.append({"code": "E-NOEV", "where": where,
                                "msg": "certainty=2 但缺少 quots 证据"})
        if value == 2 and not node.get("evidence"):
            self.warnings.append({"code": "W-NOEV", "where": where,
                                  "msg": "certainty=2 但缺少 evidence 摘要"})

    def validate_children_edge(self, node, where):
        allowed = {"module": {"layer", "model", "element"},
                   "layer": {"layer", "model", "element"},
                   "model": {"element"}}[node["kind"]]
        for child in node.get("children", []) or []:
            if child.get("kind") not in allowed:
                self.errors.append({"code": "E-EDGE", "where": where,
                                    "msg": "%s 节点不得包含 %s 子节点（%s）"
                                           % (node["kind"], child.get("kind"), child.get("name"))})

    def sync_backlinks(self):
        """quoteds 一律由 quots 反推，禁止手写。返回是否有改动。"""
        expected = {}
        for node, _, _ in self.nodes:
            for ref in node.get("quots", []) or []:
                if isinstance(ref, str) and ref.startswith("node:"):
                    expected.setdefault(ref[5:], set()).add(node.get("id"))
        changed = False
        for node, _, _ in self.nodes:
            want = sorted(expected.get(node.get("id"), set()), key=id_sort_key)
            if (node.get("quoteds") or []) != want:
                changed = True
            node["quoteds"] = want
        return changed

    def check_issues(self, ids):
        ledger = (self.issues or {}).get("issues", [])
        known = {item.get("id") for item in ledger}
        for item in ledger:
            for ref in item.get("nodes", []) or []:
                if ref not in ids:
                    self.errors.append({"code": "E-ISS", "where": item.get("id"),
                                        "msg": "问题项关联了不存在的节点：%s" % ref})
            if item.get("status") == "open" and not (item.get("object") or "").strip():
                self.warnings.append({"code": "W-NOOBJ", "where": item.get("id"),
                                      "msg": "缺「具体事物」——读者不知道说的是哪个控件哪句话。"
                                             "补一句带位置的指认，例如「同步规则表单里的入站门槛」"})
            if item.get("status") == "open":
                res = item.get("resolution")
                if res not in ("decide", "assume"):
                    self.warnings.append({"code": "W-NORES", "where": item.get("id"),
                                          "msg": "未声明 resolution：是「必须人定」（decide）还是「可以先按假设走」（assume）"})
                elif res == "assume":
                    az = item.get("assumption") or {}
                    if not (az.get("value") or "").strip():
                        self.errors.append({"code": "E-ASSUME", "where": item.get("id"),
                                            "msg": "标了假定却没说假定成什么——补 assumption.value"})
                    if not (az.get("basis") or "").strip():
                        self.errors.append({"code": "E-ASSUME", "where": item.get("id"),
                                            "msg": "假定要有依据——补 assumption.basis（原文哪句话 / 行业惯例 / 同类项目）"})
                    if not (az.get("risk") or "").strip():
                        self.warnings.append({"code": "W-ASSUME", "where": item.get("id"),
                                              "msg": "没写假定错了会怎样——补 assumption.risk，读者才知道敢不敢认"})
                else:
                    reason = item.get("cannotReason")
                    _reasons = [r["key"] for r in RULES["resolution"]["cannotReasons"]]
                    if reason not in _reasons:
                        self.warnings.append({"code": "W-NOCANNOT", "where": item.get("id"),
                                              "msg": "标了必须人定，但归不到五类之一（%s）。归不进去，说明这条"
                                                     "其实可以先给假设——改 resolution=assume 并写 assumption"
                                                     % " / ".join(_reasons)})
                    if not (item.get("cannotAssume") or "").strip():
                        self.warnings.append({"code": "W-NOCANNOT", "where": item.get("id"),
                                              "msg": "补一句 cannotAssume 说明具体卡在哪"})
            if item.get("severity") == "blocker" and item.get("status") == "open" and not item.get("blocks"):
                self.warnings.append({"code": "W-NOBLOCK", "where": item.get("id"),
                                      "msg": "标了堵点但没说挡住哪条业务场景——"
                                             "很可能只是一次前置确认，建议降级或拆到能说清为止"})
            if item.get("effort") not in ISSUE_EFFORT:
                self.warnings.append({"code": "W-EFFORT", "where": item.get("id"),
                                      "msg": "缺 effort（confirm/decide/redesign），"
                                             "会被算作「需出规则」，容易把一句话确认写成堵点"})
            if item.get("status") not in ("open", "decided", "waived"):
                self.warnings.append({"code": "W-ISS", "where": item.get("id"),
                                      "msg": "status 非法：%r" % item.get("status")})
        for node, _, _ in self.nodes:
            if node.get("priority") == "P0" and node.get("kind") != "element":
                self.warnings.append({"code": "W-P0CONT", "where": node.get("id"),
                                      "msg": "容器标了 P0。阻断数会按整块放大——除非「这块不做就没法开工」，"
                                             "否则容器保持 P1，P0 只给要素"})
        for node, _, _ in self.nodes:
            for ref in node.get("issues", []) or []:
                if ref not in known:
                    self.errors.append({"code": "E-ISSREF", "where": node.get("id"),
                                        "msg": "节点引用了 issues.json 中不存在的问题项：%s" % ref})
        covered = set()
        for item in ledger:
            covered.update(item.get("nodes", []) or [])
        for node, _, _ in self.nodes:
            if node.get("priority") != "P0":
                continue
            if node.get("certainty") is None or node.get("certainty") >= 2:
                continue
            if node.get("id") not in covered:
                self.warnings.append({"code": "W-UNCOVERED", "where": node.get("id"),
                                      "msg": "P0 未确定节点未被任何问题项覆盖（%s）" % node.get("name")})

    def validate_catalogs(self, ids):
        """校验 data-map.json 与 flows.json：编号、枚举、引用与依赖成环。"""
        records = (self.data_map or {}).get("records") or []
        scenarios = (self.flows or {}).get("scenarios") or []
        if not records and not scenarios:
            return

        bd = {}
        names = {}
        for item in (self.data_map or {}).get("nonDataModels", []) or []:
            # 允许写成 ["M001"] 或 [{"id": "M001", "reason": "..."}]，别因为格式差异直接抛异常
            mid = item.get("id") if isinstance(item, dict) else item
            if mid not in ids:
                self.errors.append({"code": "E-BDEX", "where": mid or "?",
                                    "msg": "nonDataModels 指向不存在的节点"})
            elif ids[mid].get("kind") != "model":
                self.errors.append({"code": "E-BDEX", "where": mid,
                                    "msg": "nonDataModels 只能声明模型节点"})
        for rec in records:
            rid = rec.get("id") or ""
            where = rid or rec.get("name", "?")
            if not BD_RE.match(rid):
                self.errors.append({"code": "E-BDID", "where": where, "msg": "业务数据编号应为 BD-001 形式"})
            if rid in bd:
                self.errors.append({"code": "E-BDID", "where": where, "msg": "业务数据编号重复"})
            bd[rid] = rec
            name = rec.get("name") or ""
            if not name:
                self.errors.append({"code": "E-BDNAME", "where": where, "msg": "缺少 name"})
            elif name in names:
                self.errors.append({"code": "E-BDNAME", "where": where, "msg": "业务数据重名：%s" % name})
            else:
                names[name] = rid
            if rec.get("category") not in BD_CATEGORIES:
                self.errors.append({"code": "E-BDCAT", "where": where,
                                    "msg": "category 非法：%r" % rec.get("category")})
            if rec.get("persistence") not in BD_PERSISTENCE:
                self.errors.append({"code": "E-BDPERS", "where": where,
                                    "msg": "persistence 非法：%r" % rec.get("persistence")})
            if not rec.get("owner"):
                self.errors.append({"code": "E-BDOWNER", "where": where, "msg": "缺少 owner（主责系统）"})
            if not rec.get("keys"):
                self.errors.append({"code": "E-BDKEY", "where": where, "msg": "缺少业务主键 keys"})
            nodes = rec.get("nodes") or []
            if not nodes:
                self.errors.append({"code": "E-BDNODE", "where": where, "msg": "未关联任何节点"})
            for nid in nodes:
                if nid not in ids:
                    self.errors.append({"code": "E-BDNODE", "where": where,
                                        "msg": "关联了不存在的节点：%s" % nid})
            self.validate_catalog_certainty(rec, where, "BD")

        for rec in records:
            rid = rec.get("id")
            for dep in rec.get("dependsOn") or []:
                if dep == rid:
                    self.errors.append({"code": "E-BDDEP", "where": rid, "msg": "依赖了自己"})
                elif dep not in bd:
                    self.errors.append({"code": "E-BDDEP", "where": rid,
                                        "msg": "依赖了不存在的业务数据：%s" % dep})

        graph = {rid: [d for d in (rec.get("dependsOn") or []) if d in bd] for rid, rec in bd.items()}
        state = {}

        def dfs(node, path):
            state[node] = 1
            for nxt in graph.get(node, []):
                if state.get(nxt) == 1:
                    self.errors.append({"code": "E-BDCYCLE", "where": node,
                                        "msg": "依赖成环：%s" % " → ".join(path + [nxt])})
                elif not state.get(nxt):
                    dfs(nxt, path + [nxt])
            state[node] = 2

        for rid in graph:
            if not state.get(rid):
                dfs(rid, [rid])

        sc = {}
        sc_names = {}
        for item in scenarios:
            sid = item.get("id") or ""
            where = sid or item.get("name", "?")
            if not SC_RE.match(sid):
                self.errors.append({"code": "E-SCID", "where": where, "msg": "场景编号应为 SC-001 形式"})
            if sid in sc:
                self.errors.append({"code": "E-SCID", "where": where, "msg": "场景编号重复"})
            sc[sid] = item
            name = item.get("name") or ""
            if not name:
                self.errors.append({"code": "E-SCNAME", "where": where, "msg": "缺少 name"})
            elif name in sc_names:
                self.errors.append({"code": "E-SCNAME", "where": where, "msg": "场景重名：%s" % name})
            else:
                sc_names[name] = sid
            if not item.get("trigger"):
                self.errors.append({"code": "E-SCTRIG", "where": where, "msg": "缺少 trigger"})
            sc[sid] = item

        # 第二遍再校验引用，避免下游场景因定义顺序被误判
        for item in scenarios:
            sid = item.get("id") or ""
            where = sid or item.get("name", "?")
            steps = item.get("steps") or []
            if len(steps) < 2:
                self.errors.append({"code": "E-SCSTEP", "where": where,
                                    "msg": "场景至少两步（当前 %d 步）" % len(steps)})
            for step in steps:
                if not (step.get("act") or "").strip():
                    self.errors.append({"code": "E-SCSTEP", "where": where, "msg": "存在空动作的步骤"})
                for ref in step.get("data") or []:
                    if ref not in bd:
                        self.errors.append({"code": "E-SCDATA", "where": where,
                                            "msg": "步骤引用了不存在的业务数据：%s" % ref})
            for nid in item.get("nodes") or []:
                if nid not in ids:
                    self.errors.append({"code": "E-SCNODE", "where": where,
                                        "msg": "关联了不存在的节点：%s" % nid})
            for nxt in item.get("downstream") or []:
                if nxt not in sc:
                    self.errors.append({"code": "E-SCDOWN", "where": where,
                                        "msg": "下游场景不存在：%s" % nxt})
            self.validate_catalog_certainty(item, where, "SC")

    def validate_catalog_certainty(self, item, where, prefix):
        value = item.get("certainty")
        if not isinstance(value, int) or value not in (0, 1, 2):
            self.errors.append({"code": "E-%sCERT" % prefix, "where": where,
                                "msg": "certainty 必须是 0/1/2 整数"})
        elif value < 2 and not (item.get("missing") or []):
            self.warnings.append({"code": "W-%sMISS" % prefix, "where": where,
                                  "msg": "未确定但没写 missing，报告里会缺依据"})

    def write_manifest(self):
        """产出清单：每个文件是什么、谁生成、依赖谁、多大、什么指纹。"""
        import hashlib

        self.refresh()

        roles = {
            "source.md": ("生成物", "scripts/extract.py", []),
            "inventory.json": ("生成物", "scripts/extract.py", []),
            "relation.json": ("事实源", "模型撰写", ["source.md"]),
            "data-map.json": ("事实源", "模型撰写", ["relation.json"]),
            "flows.json": ("事实源", "模型撰写", ["relation.json", "data-map.json"]),
            "issues.json": ("事实源", "模型撰写", ["relation.json"]),
            "id-map.json": ("生成物", "scripts/check.py --assign-ids", ["relation.json"]),
            "index.json": ("生成物", "scripts/check.py --index", ["relation.json", "issues.json"]),
            "manifest.json": ("生成物", "scripts/check.py --manifest", ["全部"]),
            "flow.html": ("业务流程图", "scripts/render_flows.py", ["flows.json", "data-map.json", "issues.json"]),
            "stats.json": ("生成物", "scripts/check.py --stats",
                           ["relation.json", "inventory.json", "data-map.json", "flows.json"]),
            "audit.json": ("生成物", "全量自检脚本", ["relation.json", "stats.json"]),
            "review.md": ("交付物", "模型按 templates/review.md 撰写",
                          ["relation.json", "stats.json", "issues.json", "data-map.json", "flows.json"]),
            "rendered": ("引用基座", "scripts/snapshot.mjs", []),
        }
        files = []
        for name in sorted(os.listdir(self.dir)):
            full = os.path.join(self.dir, name)
            if os.path.isdir(full):
                total = sum(os.path.getsize(os.path.join(full, f)) for f in os.listdir(full)
                            if os.path.isfile(os.path.join(full, f)))
                digest = "dir:%d" % len(os.listdir(full))
            else:
                with open(full, "rb") as fh:
                    digest = "sha256:" + hashlib.sha256(fh.read()).hexdigest()[:16]
                total = os.path.getsize(full)
            role, maker, deps = roles.get(name, ("临时脚本" if name.startswith("_") else "未归类", "—", []))
            files.append({"name": name, "bytes": total, "role": role,
                          "generator": maker, "dependsOn": deps, "hash": digest})
        manifest = {
            "schemaVersion": "1.0",
            "generatedAt": now_iso(),
            "prd": (self.relation.get("prd") or {}).get("name"),
            "nodeCount": len(self.nodes),
            "files": files,
        }
        target = os.path.join(self.dir, "manifest.json")
        save_json(target, manifest)
        print("清单：%s（%d 个文件）" % (target, len(files)))

    def write_index(self, target=None):
        """导出节点索引：写脚本按 path 定位节点时用，避免同名歧义；同时给反向引用。"""
        self.refresh()
        bd_by_node, sc_by_node = {}, {}
        for rec in (self.data_map or {}).get("records", []) or []:
            for nid in rec.get("nodes") or []:
                bd_by_node.setdefault(nid, []).append(rec.get("id"))
        for sc in (self.flows or {}).get("scenarios", []) or []:
            for nid in sc.get("nodes") or []:
                sc_by_node.setdefault(nid, []).append(sc.get("id"))
        rows = []
        for node, depth, parent in self.nodes:
            rows.append({
                "id": node.get("id"),
                "path": node.get("path"),
                "kind": node.get("kind"),
                "name": node.get("name"),
                "parent": parent.get("id") if parent else None,
                "layerKind": node.get("layerKind"),
                "entityKey": node.get("entityKey"),
                "certainty": node.get("certainty"),
                "priority": node.get("priority"),
                "issues": node.get("issues") or [],
                "data": bd_by_node.get(node.get("id"), []),
                "scenarios": sc_by_node.get(node.get("id"), []),
                "quoteds": node.get("quoteds") or [],
            })
        path = target or os.path.join(self.dir, "index.json")
        save_json(path, {"schemaVersion": "1.0", "generatedAt": now_iso(), "nodes": rows})
        print("索引：%s（%d 个节点，含问题项/数据/场景的反向引用）" % (path, len(rows)))

    def sync_issue_links(self):
        """node.issues 由 issues.json 的 nodes 反推，和 quoteds 一样属于派生字段。"""
        ledger = (self.issues or {}).get("issues", []) or []
        want = {}
        for item in ledger:
            for nid in item.get("nodes") or []:
                want.setdefault(nid, set()).add(item.get("id"))
        changed = False
        for node, _, _ in self.nodes:
            expected = sorted(want.get(node.get("id"), set()))
            if sorted(node.get("issues") or []) != expected:
                node["issues"] = expected
                changed = True
        return changed

    def verify_anchors(self):
        """全量核验每条 src 锚点：文件存在、行号在范围内。不做抽样。"""
        if not self.inventory:
            return
        lines = {f.get("path"): f.get("lines", 0) for f in self.inventory.get("files", [])}
        bad = 0
        for node, _, _ in self.nodes:
            for ref in node.get("quots") or []:
                if not isinstance(ref, str) or not ref.startswith("src:"):
                    continue
                match = ANCHOR_RE.match(ref)
                if not match:
                    continue
                fname, start = match.group(1), int(match.group(2))
                end = int(match.group(3)) if match.group(3) else start
                if fname not in lines:
                    self.errors.append({"code": "E-ANCHOR", "where": node.get("id"),
                                        "msg": "锚点指向的文件不在 inventory 中：%s" % fname})
                    bad += 1
                elif start < 1 or end > lines[fname] or start > end:
                    self.errors.append({"code": "E-ANCHOR", "where": node.get("id"),
                                        "msg": "锚点行号越界：%s（文件共 %d 行）" % (ref, lines[fname])})
                    bad += 1
        self.anchor_report = {"total": sum(1 for n, _, _ in self.nodes
                                           for r in (n.get("quots") or [])
                                           if isinstance(r, str) and r.startswith("src:")),
                              "bad": bad}

    def apply_decisions(self, specs, dry_run=False):
        """把「问题项 = 选项」落成节点状态：certainty 置 2、source 置 user、missing 归档。

        用户裁决是唯一的免证据通道，所以必须写清依据，不能批量刷分。
        """
        ledger = (self.issues or {}).get("issues", []) or []
        index = {item.get("id"): item for item in ledger}
        touched = []
        for spec in specs:
            iid, _, key = spec.partition("=")
            iid, key = iid.strip(), key.strip()
            item = index.get(iid)
            if not item:
                raise SystemExit("问题项不存在：%s" % iid)
            options = {opt.get("key"): opt for opt in item.get("options") or []}
            if key not in options:
                raise SystemExit("%s 没有选项 %s，可选：%s" % (iid, key, "、".join(options)))
            opt = options[key]
            closes = opt.get("closes", True)
            if not dry_run:
                item["decision"] = "%s：%s" % (key, opt.get("desc"))
                item["status"] = "decided" if closes else "open"
                item["decidedAt"] = now_iso()
                if not closes:
                    item["pendingNote"] = "已选定做法，但内容仍需逐项填写，节点不升级"
            if not closes:
                continue
            for nid in item.get("nodes") or []:
                node = by_id_node(self, nid)
                if node is None or node.get("certainty") == 2:
                    continue
                touched.append((nid, node.get("name"), node.get("certainty")))
                if dry_run:
                    continue
                node["certainty"] = 2
                node["certaintyBasis"] = {"E": 2, "C": 2, "X": 2}
                node["source"] = "user"
                node["evidence"] = "用户裁决 %s 选项 %s" % (iid, key)
                if node.get("missing"):
                    node["resolved"] = node.get("missing")
                    node["missing"] = []
        if dry_run:
            return touched
        save_json(self.relation_path, self.relation)
        save_json(self.issues_path, self.issues)
        print("已裁决 %d 条问题项，节点升级 %d 个" % (len(specs), len(touched)))
        return touched

    def resolve_nodes(self, specs, force=False):
        """节点级裁决：ID=取值。用于「逐字段」这类问题项。

        与 --decide 的区别：--decide 按选项整片关闭，--resolve 逐节点给值，
        等一条问题项下所有节点都给了值，才把它标为 decided。
        """
        ledger = (self.issues or {}).get("issues", []) or []
        owner = {}
        for item in ledger:
            for nid in item.get("nodes") or []:
                owner.setdefault(nid, []).append(item)
        touched = []
        for spec in specs:
            nid, _, value = spec.partition("=")
            nid, value = nid.strip(), value.strip()
            node = by_id_node(self, nid)
            if node is None:
                raise SystemExit("节点不存在：%s" % nid)
            if not value:
                raise SystemExit("%s 未给取值" % nid)
            if node.get("certainty") == 2:
                continue
            pending = node.get("missing") or []
            if len(pending) > 1 and not force:
                raise SystemExit(
                    "节点 %s 有 %d 项缺失（%s），一次取值只能覆盖一项。请把节点拆开、"
                    "先补其它项，或确认这次取值能一并覆盖后再加 --force。"
                    % (nid, len(pending), "、".join(pending)))
            node["certainty"] = 2
            node["certaintyBasis"] = {"E": 2, "C": 2, "X": 2}
            node["source"] = "user"
            node["evidence"] = "用户裁决：%s" % value
            if node.get("missing"):
                node["resolved"] = node.get("missing")
                node["missing"] = []
            node["resolution"] = {"value": value, "at": now_iso()}
            touched.append((nid, node.get("name"), value))

        closed, review_needed = [], []
        for item in ledger:
            if item.get("status") != "open":
                continue
            nodes = [by_id_node(self, x) for x in item.get("nodes") or []]
            nodes = [x for x in nodes if x is not None]
            if not nodes or any((x.get("certainty") or 0) < 2 for x in nodes):
                continue
            # 只有用户已经选过做法的（有 decision）才允许自动关闭。
            # 否则可能是「节点因别的维度翻绿」而问题项本身没被裁决——这类只提示复核，不替他关。
            if not (item.get("decision") or "").strip():
                review_needed.append(item["id"])
                continue
            values = []
            for x in nodes:
                res = x.get("resolution") or {}
                if res.get("value") and res["value"] not in values:
                    values.append(res["value"])
            item["status"] = "decided"
            item["decidedAt"] = now_iso()
            if values:
                item["decision"] = item["decision"] + "；已逐项给定：" + "、".join(values[:8])
            closed.append(item["id"])

        save_json(self.relation_path, self.relation)
        save_json(self.issues_path, self.issues)
        print("节点级裁决 %d 个 ｜ 关闭问题项 %d 条%s"
              % (len(touched), len(closed), ("：" + "、".join(closed)) if closed else ""))
        if review_needed:
            print("  待复核：%s 的节点已全部确定，但问题项本身未裁决，未自动关闭" % "、".join(review_needed))
        return touched

    def _model_stats(self):
        ledger = (self.models or {}).get("models") or []
        out = {"known": 0, "assumed": 0, "missing": 0, "assumedFields": 0}
        for item in ledger:
            st = item.get("status")
            if st in out:
                out[st] += 1
            if st == "assumed":
                out["assumedFields"] += len(item.get("fields") or [])
        return out

    def _model(self):
        if not hasattr(self, "_model_cache"):
            model_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                      "references", "decision-model.json")
            if not os.path.exists(model_path):
                self._model_cache = {"rules": []}
            else:
                with open(model_path, encoding="utf-8") as fh:
                    model = json.load(fh)
                self._model_cache = {
                    "rules": list(model.get("business") or []) + list(model.get("common") or [])
                }
        return self._model_cache

    def match_rule(self, text):
        """按决策模型给一段文字找最匹配的维度。返回 (rule, hits) 或 (None, [])。"""
        best = None
        for rule in self._model()["rules"]:
            hit = [sig for sig in rule.get("signals") or [] if sig in text]
            if rule.get("key") in ("filter-bar", "menu-role") and len(hit) < RULES["suggest"]["highConfidence"]:
                continue
            if len(hit) >= RULES["suggest"]["minHits"] and (best is None or len(hit) > len(best[1])):
                best = (rule, hit)
        return best or (None, [])

    def suggest(self, industry=None, min_hits=None):
        min_hits = min_hits or RULES["suggest"]["minHits"]
        """按决策模型给建议值：公共设计 → 行业覆盖 → 剩下的才是项目特有。"""
        model_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                                  "references", "decision-model.json")
        if not os.path.exists(model_path):
            raise SystemExit("缺少决策模型：%s" % model_path)
        with open(model_path, encoding="utf-8") as fh:
            model = json.load(fh)
        rows, missed = [], []
        for item in (self.issues or {}).get("issues", []) or []:
            if item.get("status") != "open":
                continue
            text = " ".join(str(item.get(k) or "") for k in
                            ("title", "object", "observed", "question"))
            rule_, hit = self.match_rule(text)
            best = (rule_, hit) if rule_ else None
            if not best:
                missed.append(item.get("id"))
                continue
            rule, hit = best
            overlay = (rule.get("industry") or {}).get(industry) if industry else None
            rows.append({"id": item.get("id"), "title": item.get("title"),
                         "dimension": rule.get("name"), "hits": hit,
                         "suggest": rule.get("suggest"), "why": rule.get("why"),
                         "industry": overlay, "industryName": industry})

        print("决策建议%s" % (("（行业：%s）" % industry) if industry else "（未指定行业，只给公共默认）"))
        for row in rows:
            print("")
            level = "高" if len(row["hits"]) >= RULES["suggest"]["highConfidence"] else "中"
            print("  %s [%s] 置信%s 命中：%s" % (row["id"], row["dimension"], level, "、".join(row["hits"])))
            print("    默认：%s" % row["suggest"])
            if row["industry"]:
                print("    行业：%s" % row["industry"])
        total = len(rows) + len(missed)
        print("")
        print("命中 %d/%d ｜ 需人工裁决 %d 条%s"
              % (len(rows), total, len(missed), ("：" + "、".join(missed)) if missed else ""))
        return rows

    def audit_score(self, sample=20):
        """抽样复核打分：模型认为有默认答案的地方，如果人判了低分，就该停下来看一眼。"""
        nodes = {node.get("id"): node for node, _, _ in self.nodes}
        by_node = {}
        for item in (self.issues or {}).get("issues", []) or []:
            if item.get("status") != "open":
                continue
            text = " ".join(str(item.get(k) or "") for k in ("title", "object", "observed", "question"))
            rule_, hit = self.match_rule(text)
            if not rule_ or len(hit) < RULES["suggest"]["highConfidence"]:
                continue
            for nid in item.get("nodes") or []:
                node = nodes.get(nid)
                if node and (node.get("certainty") or 0) < 2 and not node.get("outOfScope"):
                    by_node.setdefault(nid, {"node": node, "issue": item,
                                             "rule": rule_, "hits": hit})

        suspects = list(by_node.values())
        # 分母必须和分子同口径：都用「疑似点」，否则会出现 125% 这种数
        total_blocked = len({nid for item in (self.issues or {}).get("issues", []) or []
                             if item.get("status") == "open"
                             for nid in item.get("nodes") or []
                             if (nodes.get(nid) or {}).get("certainty", 2) < 2
                             and not (nodes.get(nid) or {}).get("outOfScope")})
        print("打分抽样复核：%d 个待确认点里，%d 个落在模型有高置信度建议的维度上（%.0f%%）"
              % (total_blocked, len(suspects),
                 len(suspects) / total_blocked * 100 if total_blocked else 0))
        print("抽 %d 条人看，判断「人判低分对不对」：低于一半算正常，过半说明打分口径偏严" % min(sample, len(suspects)))
        print("")
        for row in suspects[:sample]:
            node = row["node"]
            print("  %-6s %-16s 确定性 %d ｜ %s"
                  % (node.get("id"), (node.get("name") or "")[:16],
                     node.get("certainty") or 0, row["rule"].get("name")))
            print("        原型里缺：%s" % "；".join((node.get("missing") or ["—"])[:3]))
            sug = row["rule"].get("suggest") or ""
            print("        模型认为这里本该有默认答案：%s" % (sug[:60] + ("…" if len(sug) > 60 else "")))
            print("")
        return suspects

    def stats_preview(self, upgrade_ids=None):
        """预演：把这些节点置 2 分后明确度会变成多少，不落盘。"""
        self.refresh()
        upgrade_ids = set(upgrade_ids or ())

        def calc(upgrade):
            total_w = num = 0.0
            for node, _, _ in self.nodes:
                weight = (PRIORITY_WEIGHT.get(node.get("priority"), 2)
                          if node.get("kind") == "element" else CONTAINER_WEIGHT)
                value = 2 if node.get("id") in upgrade else (node.get("certainty") or 0)
                total_w += weight
                num += weight * value
            return num / (2 * total_w) * 100 if total_w else 0.0

        before = calc(set())
        after = calc(upgrade_ids)
        print("明确度 %.1f%% → %.1f%%（+%.1f pp）" % (before, after, after - before))

    # ------------------------------------------------------------------ stats

    def stats(self):
        self.refresh()
        counts = self.count_by_kind()
        max_depth = 0
        by_certainty = {0: 0, 1: 0, 2: 0}
        unscored = []
        sum_w = 0
        sum_wc = 0
        blocked = []

        out_of_scope = []
        for node, depth, _ in self.nodes:
            max_depth = max(max_depth, depth)
            kind = node.get("kind")
            if node.get("outOfScope"):
                out_of_scope.append(node.get("id"))
                continue
            value = node.get("certainty")
            if value is None:
                unscored.append(node.get("id"))
                value = 0
            if value in by_certainty:
                by_certainty[value] += 1
            weight = PRIORITY_WEIGHT.get(node.get("priority", "P1"), 2) if kind == "element" else CONTAINER_WEIGHT
            sum_w += weight
            sum_wc += weight * value
            if node.get("priority") == "P0" and value < 2:
                blocked.append({
                    "id": node.get("id"),
                    "name": node.get("name"),
                    "path": node.get("path"),
                    "kind": kind,
                    "certainty": value,
                    "missing": node.get("missing") or [],
                    "issues": node.get("issues") or [],
                })

        clarity = round(sum_wc / (2 * sum_w) * 100, 1) if sum_w else 0.0

        open_issues = [i for i in (self.issues or {}).get("issues", []) or []
                       if i.get("status") == "open"]
        blocked_ids = {b["id"] for b in blocked}
        hard, soft = [], []
        for item in open_issues:
            hit = set(item.get("nodes") or []) & blocked_ids
            if not hit:
                continue
            (soft if item.get("resolution") == "assume" else hard).append(item)
        assume_nodes = {}
        for item in soft:
            az = item.get("assumption") or {}
            for nid in set(item.get("nodes") or []):
                assume_nodes[nid] = az
        prov_w = prov_wc = 0.0
        for node, _, _ in self.nodes:
            if node.get("outOfScope"):
                continue
            weight = PRIORITY_WEIGHT.get(node.get("priority"), 2)                 if node.get("kind") == "element" else CONTAINER_WEIGHT
            cur = node.get("certainty") or 0
            lifted = 2 if node.get("id") in assume_nodes and cur < 2 else cur
            prov_w += weight
            prov_wc += weight * lifted
        matched_issues = 0
        for item in open_issues:
            text = " ".join(str(item.get(k) or "") for k in ("title", "object", "observed", "question"))
            rule_, hit = self.match_rule(text)
            if rule_:
                matched_issues += 1

        modules = []
        for node in self.relation["tree"].get("children", []) or []:
            if node.get("kind") != "module":
                continue
            sub_w = 0
            sub_wc = 0
            sub_nodes = 0
            sub_blocked = 0
            for item, _, _ in [(node, 0, None)] + list(walk(node)):
                if item is node:
                    continue
                if item.get("outOfScope"):
                    continue
                value = item.get("certainty")
                if value is None:
                    value = 0
                weight = PRIORITY_WEIGHT.get(item.get("priority", "P1"), 2) \
                    if item.get("kind") == "element" else CONTAINER_WEIGHT
                sub_w += weight
                sub_wc += weight * value
                sub_nodes += 1
                if item.get("priority") == "P0" and value < 2:
                    sub_blocked += 1
            modules.append({
                "id": node.get("id"),
                "name": node.get("name"),
                "outOfScope": sub_w == 0,
                "clarity": round(sub_wc / (2 * sub_w) * 100, 1) if sub_w else 0.0,
                "nodes": sub_nodes,
                "p0Blocked": sub_blocked,
                "certainty": node.get("certainty"),
            })

        coverage = self.coverage()
        records = (self.data_map or {}).get("records") or []
        scenarios = (self.flows or {}).get("scenarios") or []
        by_cat, by_owner, bd_nodes = {}, {}, set()
        for rec in records:
            by_cat[rec.get("category")] = by_cat.get(rec.get("category"), 0) + 1
            by_owner[rec.get("owner")] = by_owner.get(rec.get("owner"), 0) + 1
            bd_nodes.update(rec.get("nodes") or [])
        model_ids = [node.get("id") for node, _, _ in self.nodes if node.get("kind") == "model"]
        declared_non_data = {item.get("id") for item in (self.data_map or {}).get("nonDataModels", []) or []}
        boundaries = set()
        for item in scenarios:
            for step in item.get("steps") or []:
                for side in (step.get("from"), step.get("to")):
                    if side and side not in ("本应用", "—", "系统"):
                        boundaries.add(side)
        cross = sum(1 for item in scenarios
                    if any((step.get("from") or "") != (step.get("to") or "")
                           for step in item.get("steps") or []))
        data_summary = {
            "total": len(records),
            "byCategory": by_cat,
            "byOwner": by_owner,
            "incomplete": [r.get("id") for r in records if r.get("certainty", 2) < 2],
            "unassignedModels": [m for m in model_ids if m not in bd_nodes and m not in declared_non_data],
            "boundaries": sorted(boundaries),
        }
        flow_summary = {
            "total": len(scenarios),
            "steps": sum(len(item.get("steps") or []) for item in scenarios),
            "crossSystem": cross,
            "incomplete": [s.get("id") for s in scenarios if s.get("certainty", 2) < 2],
        }

        # 阻断按「解决成本」再切一刀：一句话能问清的，不该按堵点推进
        effort_of = {}
        for item in (self.issues or {}).get("issues", []) or []:
            eff = item.get("effort") if item.get("effort") in ISSUE_EFFORT else "decide"
            for nid in item.get("nodes") or []:
                if EFFORT_RANK[eff] > EFFORT_RANK.get(effort_of.get(nid), 0):
                    effort_of[nid] = eff
        blocked_ids = {n.get("id") for n, _, _ in self.nodes
                       if n.get("priority") == "P0" and (n.get("certainty") or 0) < 2}
        issue_effort = {"confirm": 0, "decide": 0, "redesign": 0}
        decide_split = {"table": 0, "prose": 0}
        for item in (self.issues or {}).get("issues", []) or []:
            if not (set(item.get("nodes") or []) & blocked_ids):
                continue
            eff = item.get("effort") if item.get("effort") in ISSUE_EFFORT else "decide"
            issue_effort[eff] += 1
            if eff == "decide":
                # 要出组合矩阵的，和写一段规则就能说清的工作量差一个量级
                text = (item.get("title") or "") + (item.get("observed") or "")
                if any(k in text for k in ("矩阵", "组合", "优先级", "映射维度")):
                    decide_split["table"] += 1
                else:
                    decide_split["prose"] += 1

        blocked_effort = {"confirm": 0, "decide": 0, "redesign": 0}
        for node, _, _ in self.nodes:
            if node.get("priority") != "P0" or (node.get("certainty") or 0) >= 2:
                continue
            blocked_effort[effort_of.get(node.get("id"), "decide")] += 1

        result = {
            "schemaVersion": "1.0",
            "generatedAt": now_iso(),
            "prd": (self.relation.get("prd") or {}).get("name"),
            "counts": counts,
            "maxDepth": max_depth,
            "clarity": clarity,
            "weights": {"sum": sum_w, "sumWeighted": sum_wc},
            "byCertainty": {str(k): v for k, v in by_certainty.items()},
            "unscored": unscored,
            "p0Blocked": sorted(blocked, key=lambda item: (item["certainty"], item["id"])),
            "modules": modules,
            "coverage": coverage,
            "data": data_summary,
            "scenarios": flow_summary,
            "blockedByEffort": blocked_effort,
            "blockedIssueByEffort": issue_effort,
            "models": self._model_stats(),
            "blocking": {
                "hard": len(hard),
                "assumable": len(soft),
                "assumptionCoveredNodes": len(assume_nodes),
                "provisionalClarity": round(prov_wc / (2 * prov_w) * 100, 1) if prov_w else 0.0,
            },
            "suggestCoverage": {
                "matched": matched_issues,
                "total": len(open_issues),
                "ratio": round(matched_issues / len(open_issues), 3) if open_issues else 0.0,
            },
            "outOfScope": out_of_scope,
            "scope": (self.relation.get("prd") or {}).get("scope"),
            "decideSplit": decide_split,
        }
        save_json(self.stats_path, result)
        self.print_summary(result)
        return result

    def coverage(self):
        if not self.inventory:
            return {"available": False, "units": 0, "covered": 0, "gaps": [],
                    "gapGroups": [], "templated": [], "unparsed": [], "gapsOutOfScope": 0}
        ranges = {}
        for node, _, _ in self.nodes:
            for ref in node.get("quots", []) or []:
                if not isinstance(ref, str) or not ref.startswith("src:"):
                    continue
                match = ANCHOR_RE.match(ref)
                if not match:
                    continue
                name, start, end = match.group(1), int(match.group(2)), match.group(3)
                end = int(end) if end else start
                ranges.setdefault(name, []).append((min(start, end), max(start, end)))
        units = self.inventory.get("units", [])
        groups = {}
        order = []
        unparsed = []
        for unit in units:
            if unit.get("unit") == "image":
                unparsed.append({"anchor": unit.get("anchor"), "label": unit.get("label")})
                continue
            if unit.get("unit") not in COVER_UNITS:
                continue
            attrs = unit.get("attrs") or {}
            label_text = (unit.get("label") or "").strip()
            if unit.get("unit") == "control" and attrs.get("type") == "checkbox" and not label_text:
                continue  # 行选择框，不承载需求
            if unit.get("unit") == "button" and (label_text in CHROME_LABELS or label_text.isdigit()):
                continue  # 分页与抽屉底部按钮属于框架能力
            if unit.get("unit") == "control" and label_text in GENERIC_LABELS:
                continue  # 占位符不是字段名，字段名由 label 单元承载
            match = ANCHOR_RE.match(unit.get("anchor", ""))
            if not match:
                continue
            name, line = match.group(1), int(match.group(2))
            key = (name, unit.get("unit"), (unit.get("label") or "").strip())
            if key not in groups:
                groups[key] = {"hit": False, "count": 0, "anchor": unit.get("anchor"),
                               "unit": unit.get("unit"), "label": unit.get("label"),
                               "container": unit.get("container")}
                order.append(key)
            groups[key]["count"] += 1
            if not groups[key]["hit"] and any(s <= line <= e for s, e in ranges.get(name, [])):
                groups[key]["hit"] = True

        gaps, covered = [], 0
        label_files = {}
        for key in order:
            unit_type, label_text = key[1], key[2]
            label_files.setdefault((unit_type, label_text), set()).add(key[0])

        occ = {}
        for key in order:
            occ[(key[1], key[2])] = occ.get((key[1], key[2]), 0) + groups[key]["count"]

        templated = []
        templated_keys = set()
        for (unit_type, label_text), files in label_files.items():
            # 单文件原型里「跨 3 个文件」永远不成立，改成按出现次数判断
            _min = RULES["coverage"]["templatedMinOccurrences"]
            if len(files) >= _min or occ.get((unit_type, label_text), 0) >= _min:
                templated_keys.add((unit_type, label_text))
                hit = any(k[1] == unit_type and k[2] == label_text and groups[k]["hit"] for k in order)
                templated.append({"unit": unit_type, "label": label_text,
                                  "files": len(files), "covered": hit})

        for key in order:
            if (key[1], key[2]) in templated_keys:
                continue
            item = groups[key]
            if item["hit"]:
                covered += 1
            else:
                gaps.append({"anchor": item["anchor"], "unit": item["unit"],
                             "label": item["label"], "count": item["count"],
                             "container": item["container"]})

        # 范围外页面的缺口不该算进「范围内的覆盖情况」
        oos_ranges = {}
        for node, _, _ in self.nodes:
            if not node.get("outOfScope"):
                continue
            for ref in node.get("quots", []) or []:
                if not isinstance(ref, str) or not ref.startswith("src:"):
                    continue
                m = ANCHOR_RE.match(ref)
                if not m:
                    continue
                a, b = int(m.group(2)), m.group(3)
                b = int(b) if b else a
                oos_ranges.setdefault(m.group(1), []).append((min(a, b), max(a, b)))
        gaps_out = 0
        for g in gaps:
            m = ANCHOR_RE.match(g.get("anchor", ""))
            if not m:
                continue
            line = int(m.group(2))
            for s_, e_ in oos_ranges.get(m.group(1), []):
                if s_ <= line <= e_:
                    gaps_out += 1
                    break

        grouped = {}
        for item in gaps:
            gkey = (item.get("container") or "-", item["unit"])
            bucket = grouped.setdefault(gkey, {"container": item.get("container") or "-",
                                               "unit": item["unit"], "count": 0, "samples": []})
            bucket["count"] += 1
            if len(bucket["samples"]) < 4 and item["label"]:
                bucket["samples"].append(item["label"])
        gap_groups = sorted(grouped.values(), key=lambda x: -x["count"])
        measured = sum(1 for key in order if (key[1], key[2]) not in templated_keys)

        return {
            "available": measured > 0,
            "units": measured,
            "covered": covered,
            "gaps": gaps,
            "gapsOutOfScope": gaps_out,
            "gapGroups": gap_groups,
            "templated": sorted(templated, key=lambda x: -x["files"]),
            "unparsed": unparsed,
        }

    def print_summary(self, result):
        counts = result["counts"]
        total = counts["total"] or 1
        p0 = sum(1 for node, _, _ in self.nodes
                 if node.get("priority") == "P0" and not node.get("outOfScope"))
        scope = result.get("scope") or {}
        if scope:
            print("检查范围：%s" % " · ".join(str(v) for v in scope.values() if v))
        cov2 = result.get("suggestCoverage") or {}
        if cov2.get("total"):
            flag = "" if cov2["ratio"] >= RULES["suggest"]["coverageWarnBelow"] else "  ← 偏低，域库缺东西"
            print("决策模型覆盖 %d/%d（%.0f%%）%s"
                  % (cov2["matched"], cov2["total"], cov2["ratio"] * 100, flag))
        if result.get("outOfScope"):
            print("范围外：%d 个节点（未计入明确度）" % len(result["outOfScope"]))
        print("结构：%d 模块 ｜ %d 层 ｜ %d 模型 ｜ %d 要素 ｜ 最深 %d 层"
              % (counts["module"], counts["layer"], counts["model"], counts["element"], result["maxDepth"]))
        eff = result.get("blockedByEffort") or {}
        ieff = result.get("blockedIssueByEffort") or {}
        md = result.get("models") or {}
        if md.get("known") or md.get("assumed") or md.get("missing"):
            print("模型盘点：已知 %d ｜ 假设 %d（补 %d 个字段） ｜ 缺失 %d"
                  % (md.get("known", 0), md.get("assumed", 0),
                     md.get("assumedFields", 0), md.get("missing", 0)))
        blk = result.get("blocking") or {}
        _tail = ""
        if blk.get("hard") or blk.get("assumable"):
            _tail = " ｜ 必须人定 %d / 可先暂定 %d" % (blk.get("hard", 0), blk.get("assumable", 0))
        print("明确度 %.1f%% ｜ P0 待确认 %d 个点，归为 %d 个决策（一句话 %d / 出规则 %d / 改原型 %d） ｜ 未打分 %d%s"
              % (result["clarity"], len(result["p0Blocked"]), sum(ieff.values()),
                 ieff.get("confirm", 0), ieff.get("decide", 0), ieff.get("redesign", 0),
                 len(result["unscored"]), _tail))
        if blk.get("provisionalClarity"):
            print("暂定假设覆盖 %d 个点 ｜ 全部确认后明确度上限 %.1f%%（当前 %.1f%%）"
                  % (blk.get("assumptionCoveredNodes", 0), blk["provisionalClarity"], result["clarity"]))
        _lo, _hi = RULES["structure"]["nodes"]["min"], RULES["structure"]["nodes"]["max"]
        if not (_lo <= len(self.nodes) <= _hi):
            print("提示：节点数 %d 超出 %d～%d 的建议区间——少了覆盖不到主干，多了会淹没真正的需求"
                  % (len(self.nodes), _lo, _hi))
        if p0 / total > RULES["scoring"]["p0ShareWarn"]:
            print("  提示：P0 占比偏高，阻断信号会被稀释——复核一遍是否把「重要」当成了「不做就开不了工」")
        for module in result["modules"]:
            if module.get("outOfScope"):
                print("  · %-10s    范围外  （本次不评估）" % module["name"])
                continue
            print("  · %-10s %5.1f%%  节点 %-3d 阻断 %d"
                  % (module["name"], module["clarity"], module["nodes"], module["p0Blocked"]))
        cov = result["coverage"]
        if cov.get("available"):
            templated = cov.get("templated") or []
            missed = sum(1 for t in templated if not t.get("covered"))
            _go = cov.get("gapsOutOfScope") or 0
            _note = ("（其中 %d 处在范围外页面）" % _go) if _go else ""
            print("覆盖：%d/%d 单元被引用 ｜ 缺口 %d%s ｜ 模板化单元 %d 组（%d 组未被引用） ｜ 不可解析图片 %d"
                  % (cov["covered"], cov["units"], len(cov["gaps"]), _note, len(templated),
                     missed, len(cov["unparsed"])))
        data = result.get("data") or {}
        if data.get("total") or (result.get("scenarios") or {}).get("total"):
            cats = " / ".join("%s %d" % (k, v) for k, v in sorted(data.get("byCategory", {}).items()))
            bounds = "、".join(data.get("boundaries") or []) or "无"
            print("业务数据 %d（%s） ｜ 场景 %d（跨系统 %d，边界 %s，共 %d 步）"
                  % (data.get("total", 0), cats or "无",
                     result["scenarios"].get("total", 0),
                     result["scenarios"].get("crossSystem", 0), bounds,
                     result["scenarios"].get("steps", 0)))
            if data.get("unassignedModels"):
                print("  提示：%d 个模型未归入任何业务数据：%s"
                      % (len(data["unassignedModels"]), "、".join(data["unassignedModels"][:8])))

    # ------------------------------------------------------------------ 输出

    def report(self):
        if self.errors:
            print("校验失败 %d 项：" % len(self.errors))
            for item in self.errors:
                print("  ✗ [%s] %s — %s" % (item["code"], item["where"], item["msg"]))
        else:
            print("校验通过。")
        if self.warnings:
            print("提示 %d 项：" % len(self.warnings))
            for item in self.warnings[:40]:
                print("  · [%s] %s — %s" % (item["code"], item["where"], item["msg"]))
            if len(self.warnings) > 40:
                print("  · … 其余 %d 项" % (len(self.warnings) - 40))
        return 1 if self.errors else 0


def by_id_node(review, node_id):
    for node, _, _ in review.nodes:
        if node.get("id") == node_id:
            return node
    return None


def id_map_all(review):
    """已注册但本次未出现的编号，允许被引用（跨次引用容错）。"""
    return {entry.get("id") for entry in review.idmap.get("keys", {}).values()} | \
           set(review.idmap.get("tombstones", []))


def main():
    parser = argparse.ArgumentParser(description="prd-check 结构校验与统计")
    parser.add_argument("review", help="review/<原型名> 目录")
    parser.add_argument("--assign-ids", action="store_true", help="分配/复用编号并派生 path")
    parser.add_argument("--validate", action="store_true", help="结构校验")
    parser.add_argument("--stats", action="store_true", help="统计并写 stats.json")
    parser.add_argument("--prune", action="store_true", help="把本次未出现的已注册编号标记为墓碑")
    parser.add_argument("--index", action="store_true", help="导出 index.json（节点索引 + 反向引用）")
    parser.add_argument("--manifest", action="store_true", help="导出 manifest.json（产物清单：角色/生成者/依赖/指纹）")
    parser.add_argument("--decide", default=None,
                        help="应用用户裁决，形如 ISS-004=A,ISS-017=B")
    parser.add_argument("--resolve", default=None,
                        help="节点级裁决，形如 F0009=待判定,F0014=隔离待判")
    parser.add_argument("--dry-run", action="store_true", help="配合 --decide：只预演不落盘")
    parser.add_argument("--force", action="store_true", help="配合 --resolve：允许多缺口节点被一次取值覆盖")
    parser.add_argument("--suggest", action="store_true", help="按决策模型给待确认项出建议值")
    parser.add_argument("--industry", default=None, help="配合 --suggest：行业名，用于叠加行业建议")
    parser.add_argument("--audit-score", action="store_true", help="抽样复核打分：模型有答案而人判低分的点")
    parser.add_argument("--sample", type=int, default=20, help="配合 --audit-score：抽样条数")
    args = parser.parse_args()

    review = Review(args.review)
    run_all = not (args.assign_ids or args.validate or args.stats or args.index
                   or args.manifest or args.decide or args.resolve or args.suggest
                   or args.audit_score)

    if args.assign_ids or run_all:
        review.assign_ids(prune=args.prune)
    if args.validate or run_all:
        review.validate()
        code = review.report()
        if code:
            sys.exit(code)
    if args.stats or run_all:
        review.stats()
    if args.index:
        review.write_index()
    if args.manifest:
        review.write_manifest()
    if args.audit_score:
        review.refresh()
        review.audit_score(sample=args.sample)
    if args.suggest:
        review.refresh()
        review.suggest(industry=args.industry)
    if args.resolve:
        review.refresh()
        specs = [x for x in args.resolve.replace("，", ",").split(",") if x.strip()]
        review.resolve_nodes(specs, force=args.force)
        review.stats()
    if args.decide:
        review.refresh()
        specs = [x for x in args.decide.replace("，", ",").split(",") if x.strip()]
        touched = review.apply_decisions(specs, dry_run=args.dry_run)
        if args.dry_run:
            print("预演：将升级 %d 个节点" % len(touched))
            review.stats_preview({t[0] for t in touched})
        else:
            review.stats()


if __name__ == "__main__":
    main()
