# 重跑与裁决

## 重跑（原型改版后）

```bash
python <SKILL>/scripts/extract.py ...      # 覆盖 source.md / inventory.json
# 增量更新 relation.json：改结构，保留已有 id
python <SKILL>/scripts/check.py review/<原型名>
```

`id-map.json` 保证编号跨次稳定：同名节点复用原编号，新增取新号，消失的默认只提示，加 `--prune` 才标墓碑。

**节点改名会换编号。** 改名后要把 `review.md` 里按旧编号记录的裁决迁到新编号，并在变更日志写一行。所以字段名一开始就逐字抄原文，比事后迁移省事得多。

## 用户裁决

用户给出「按 A 处理」之后，用命令，不要手工改三个文件：

```bash
# 按选项整片关闭：填 decision/status，节点置 2、source=user、missing 归档到 resolved
python <SKILL>/scripts/check.py review/<原型名> --decide ISS-004=A

# 逐节点给值：用于「逐字段指定」这类问题项，全部节点给完才关闭该问题项
python <SKILL>/scripts/check.py review/<原型名> --resolve F0009=待判定,F0014=隔离待判
```

两条规矩：

- 选项若只是「定了做法、内容还得逐项填」，在 `issues.json` 该选项上写 `"closes": false`——裁决照记，节点不升级。否则就是拿「选了个做法」冒充「问题解决了」。
- `--resolve` 遇到还有多项缺失的节点会直接拒绝：一次取值只能覆盖一项，要么拆节点，要么确认能一并覆盖后加 `--force`。**节点级 certainty 是整体判定，部分解决不等于解决。**

## 裁决之后

重跑一次 `check.py review/<原型名>` 刷新统计。`review.md` 的「裁决记录」与「变更日志」都由 `issues.json` 生成，历史行不覆盖。

裁决过的点粘性为 2，后续重跑不得降级。
