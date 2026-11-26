---
name: prd-check
description: 需求原型走查：把 PRD / 原型文档 / HTML 原型 / MD 需求说明拆成「模块→层→模型→要素」树，逐节点判定确定性（0 未确定 / 1 暂不确定 / 2 已确定），输出明确度、P0 阻断项与待确认问题及建议方案，并在 review/ 目录留痕。当用户发来原型文件或目录，或说「看看这份需求还缺什么」「评审 / 走查这个原型」「梳理字段和待确认项」「需求明确度多少」「跑一遍 prd-check」时使用，即使没说出技能名、没明确要求生成 JSON 也要用。不适用于：撰写或修改 PRD、修改原型文件、按需求实现代码。
---

# prd-check — 需求原型走查

把原型拆成结构树，逐节点判断「能不能零提问交付」，回答一个管理问题：**这份需求现在能不能开工，卡在哪几条。**

产物不是读后感，是一棵可追溯的树（每个判断都有原文锚点）+ 一份持续留痕的档案。

## 硬约束

- **只读原型**。不改、不重排、不格式化任何原型文件；不生成业务代码。
- **不猜**。没写就是没写，落成 0 分和问题项；要补就给**假设**，并标 `assumed`，不许悄悄补齐。
- **数字不手算**。明确度、阻断数、覆盖缺口一律取自 `stats.json`。
- **可推导字段不手写**。`id`、`path`、`quoteds`、`stats` 由脚本生成。
- **结论可回溯**。`certainty=2` 必须带 `quots` 锚点，否则降为 1。

## 术语与节点

- **层（`L`）**：承载需求的容器——页面、弹窗、抽屉、浮层、页签、折叠区块、步骤。
- **层级**：树的深度。与「层」不混用。深度不定，`D→L→L→M→F` 和 `D→M→F` 都合法。

| 代号 | kind | 判定问题 | 例 |
|---|---|---|---|
| D | module | 这块业务能否用一句话说清「管什么」 | 订单管理 |
| L | layer | 这份内容在什么时机、以什么形态出现 | 新建订单弹窗 |
| M | model | 这里被创建 / 编辑 / 查询的是哪个实体 | 订单、客户 |
| F | element | 这一条能否直接写进验收标准 | 金额精度、发货权限 |

父子边（`--validate` 强校验）：模块/层 → 层、模型、要素（要素仅限 `action·rule·state·permission·constraint`）；模型 → 要素；要素无子级。

数据类要素（`text·number·money·enum·datetime·bool·relation·computed·file`）必须有模型归属——字段悬空等于没人对它负责。

## 工作流

`<SKILL>` 指技能目录，用绝对路径。

### S0 定位

1. 项目根 = 向上第一个含 `.git` 的目录；没有就用当前目录。
2. 建 `review/<原型名>/`，名字优先取用户给的。
3. 目录已存在 → **重跑**，先读 `review.md` 与 `relation.json`，保留既有编号与裁决，不覆盖重建。

### S1 抽取

```bash
python <SKILL>/scripts/extract.py <原型路径> --out review/<原型名> --name <原型名>
```

产出 `source.md`（带 `[L###]` 锚点的原文）与 `inventory.json`（控件、表头、按钮、候选容器）。规则见 `references/extraction.md`；容器只是候选，成不成层由业务判断。

**先抽查一个「新建」按钮的 `onclick`**，据此判路，再决定跑不跑快照：

| 情形 | 判断 | 怎么做 |
|---|---|---|
| **静态型** | 字段直接写在 HTML 里 | 抽取，不跑快照 |
| **脚本内联型** | 字段在同文件的 JS 配置对象里，能定位行号 | **不跑快照**，从配置对象读 `label`/`required`/`type`，锚点指脚本行（`src:x.html#L8122`）。这类证据和读 HTML 一样硬，可判 2 分 |
| **运行时生成型** | 配置对象在外部脚本、接口返回或模板拼接 | 跑 `snapshot.mjs`；跑不通记**一条**系统级缺口，`certainty ≤ 1`，别逐模块重复扣分 |
| **入口空挂** | `onclick` 指向的函数根本没有配置对象 | **不跑快照**，记 `certainty=0` + `effort=redesign`。这是原型缺陷，不是抽取问题 |

**关键**：字段写在同文件脚本里是**能读到的证据**，按 1 分记等于把「工具不会读」错算成「PRD 空白」，分数就失真。

渲染型先快照再抽：

```bash
node <SKILL>/scripts/snapshot.mjs <原型.html> review/<原型名>/rendered
python <SKILL>/scripts/extract.py review/<原型名>/rendered --out review/<原型名> --name <原型名>
```

`snapshot.mjs` 四个参数：`--nav`、`--page`（`{id}` 占位）、`--goto`（`{id}` 占位）、`--drawer`。快照按页拆文件，`rendered/` 要随 review 保留，删了锚点就断。

### S1.5 模型盘点（读完、建树之前）

盘出「有哪些业务对象」，写进 `models.json`。**先写 `key`/`name`/`status` 和依据，`pages`/`data` 随建树和业务数据后补**——层 id 在 S3 才有、BD id 在 S6 才有。

| 状态 | 判定 | 必须写 |
|---|---|---|
| `known` | 原型里有页面，字段能读全 | `node`（指向树里的模型节点）、`pages`、`data` |
| `assumed` | 业务必须有、原型没画，但能合理推 | `external: true`、`basis`、`fields`、`why`、`revert` |
| `missing` | 连假设都不敢给 | `external: true`、`why`、`cannotAssume` |

两个硬要求，校验器会查：

- **`known` 必须用 `node` 接上树里的模型节点**，树里每个模型节点也必须登记进来。不接线，盘点就是纸面材料。
- **`assumed`/`missing` 必须标 `external`**，说明它不在树里，别让人以为建了。

先盘的意义：自下而上抽完再打分，结论是一堆断点；自上而下先盘模型，缺的用假设补，流程先能走通，评审才能端到端做。假设模型照常进场景，只是不算已定；`missing` 才真堵。

### S2 建树（只定结构，不打分）

各文件的字段、枚举、派生规则见 `references/schema.md`。写 `relation.json`，节点**不写 `id`**：`triggerBy` 用 `["@新建订单"]`；`quots` 用 `src:file.html#L12`，指向节点用 `node:@订单`；容器 `type=composite`；`priority` 拿不准填 `P1`。

- **模块按业务能力划分，不按页面划分**。有一级导航时模块数通常等于分组数，要合并就写明理由，否则两人跑出的模块数不一样。
- **有独立承载边界就成层**。弹层内容不得平铺到父模型上——平铺后看不出「这字段什么时候出现」。
- **同名实体在不同容器出现，建两个模型共享 `entityKey`**。列表有详情无本身就是缺口。
- **同一容器多入口，建一个层，`triggerBy` 写数组**；入口不同导致内容不同才各建一层。
- **先记检查范围**。有版本/行业就写 `prd.scope`；行业专版、客户定制、非本次版本的节点标 `outOfScope: true`，统计单列不计分。
- **先统一「什么算一个页面」**：只算导航可达、有业务内容的叶子页。包壳 `div.page`、页签、抽屉不单独算层。
- **页面层挑主干建**，节点总数落在 `rules.json` 的区间内是硬指标；页面多少跟着节点数走。没建的页面在 `review.md` 第九节列名单与理由。
- **字段名逐字抄原文**：全角括号、空格、单位照抄。「购置金额（元）」写成半角就是另一个节点，编号重排、问题项断链。改名等于换 ID。
- **建树顺序一次写对**：模块 → 页面层 → 模型 → 字段，嵌套好再编号。先平铺会整片打回，重排后编号也变。
- **要素拆到「一条 evidence 能说清」为止**。说不清就是拆大了。
- **筛选区按「一个能力」建模**：筛选条、分页、列设置用一个 `constraint` 整段引用（跨度别超 `bigRangeLines`）。逐控件建会淹没需求，不建又让缺口虚高。

### S3 编号

```bash
python <SKILL>/scripts/check.py review/<原型名> --assign-ids
```

此后引用一律用真实编号，符号引用已被自动替换。

### S4 打分

先读 `references/scoring.md`，再逐节点写 `certainty` / `certaintyBasis` / `evidence` / `missing`。

顺序：要素 → 模型 → 层 → 模块。每个节点只对自己打分（own-scope）。**打分阶段冻结结构**，想改回 S2。

### S5 校验

```bash
python <SKILL>/scripts/check.py review/<原型名> --validate
```

必须跑到「校验通过」。`E-CERTMAP`、`E-ORPHAN`、`E-EDGE`、`E-QUOT`、`E-ANCHOR` 一律修，不要用 `source=user` 绕过。校验是全量的，不抽样；`node.issues` 与 `quoteds` 由脚本反推，不手写。

### S6 业务数据与业务场景

树回答不了「有哪些数据、怎么走」，再出两份目录，方法见 `references/data-flow.md`：

1. **`data-map.json`**：每个模型归入一条业务数据（同 `entityKey` 合并），标 `category`（master/dictionary/config/document/log）、`owner`、`persistence`（主存/快照/索引）、`keys`，再连 `dependsOn`。
2. **`flows.json`**：按「一次触发到一次可见结果」拆场景，每步写动作、读写哪条数据、跨越哪两个系统；跨系统场景单独成条。

两份清单要写真实编号，而编号 S3 才产生。**定位节点用 `path` 或 `id`，不要用 `name`**——同名节点在不同页重复出现，按名字会指错。批量回填先导索引：

```bash
python <SKILL>/scripts/check.py review/<原型名> --index
```

### S7 问题项、留痕与交付

1. 按 `templates/issues.json` 写 `issues.json`（字段说明见 `references/schema.md`）。每条给 2 个方案 + 1 个推荐，`decision` 留空等裁决。
2. **阻断项包含容器节点**，不只是要素。每个 `P0` 且 `certainty<2` 的节点都要落进某条问题项的 `nodes`，一条可覆盖多个节点。
3. 每条必须写 `effort` 和 `blocks`：
   - `effort` 判据只有一条——**改这个点要不要动设计**。`confirm` 一个取值就能答；`decide` 要出一张表或一段规则；`redesign` 原型里没有这个入口。三者成本差一个量级。**报告按决策计数，不按节点计数。**
   - `blocks` 写挡住哪条场景（`SC-xxx`）。**说不清挡住哪条流程的，不许标 `blocker`**。
4. 重跑一次，确认无 `W-UNCOVERED`。
5. 跑决策模型，建议值只进「建议答案」列，**不得落成裁决、不得当作 2 分的依据**：

   ```bash
   python <SKILL>/scripts/check.py review/<原型名> --suggest [--industry <行业>]
   ```

   覆盖率自动进 `stats.json`，低于 `rules.json` 的 `suggest.coverageWarnBelow` 就是域库缺东西，结论里提一句。

6. 跑流程图生成器：

   ```bash
   python <SKILL>/scripts/render_flows.py review/<原型名>
   ```

   有一条场景走不通或没定清就出 `flow.html`，判据见 `rules.json` 的 `flows.breakRules`。全定清才不出。

7. 写 `review.md`（`templates/review.md`），数字取自 `stats.json`，阻断表填 `ISS-xxx` 编号。出清单：

   ```bash
   python <SKILL>/scripts/check.py review/<原型名> --manifest
   ```

8. 交付前抽一次分：

   ```bash
   python <SKILL>/scripts/check.py review/<原型名> --audit-score --sample 20
   ```

   挑出「模型有高置信建议、人却判低分」的点，至多 20 条。低于一半算正常，过半说明打分口径偏严。

9. 在会话里按 `templates/session-output.md` 输出结论，写法见 `references/writing.md`。

## 必须人定 vs 可以先暂定

**大部分「没说清」能用「假设 + 建议」补成暂定需求，不该一律当堵点。** 每条问题项必须声明 `resolution`：

| 判断 | 什么时候用 | 要写什么 |
|---|---|---|
| `assume` | 假设错了只改配置或文案 | `assumption`：暂定值、依据、错了会怎样、回退成本、`affects`（影响哪个模型） |
| `decide` | 错了要改表结构、审批链、对接层 | `cannotReason`（取值见 `rules.json`）+ `cannotAssume` |

**归不进五类的，一律先给假设**——硬标 `decide` 就是在推责任。**假设不提高 `certainty`**，只单独统计「全部确认后的上限」，否则等于自己批自己的卷子。

同一模型被多条假设同时描述时，校验器会提示（`W-ASSUME2`）——状态集、必填项这类最容易撞车，要去核对。

## 规则源

数值阈值只写在 `references/rules.json`：节点区间、区间跨行上限、模板化次数、缺口分组、P0 占比、走不通判据、五类归因、产物数量。`check.py` 与 `render_flows.py` 都从它读。**文档里再出现具体数字，就说明规则又分叉了。**

## 决策模型

`references/decision-model.json` 存「不用每次重问」的默认答案：`common` 管公共设计（弹层回传、默认值、筛选分页、批量语义、菜单角色、空态），`business` 管业务维度（状态机、权限矩阵、跨系统同步、数值口径、关系基数、生效时点、合规判定、主责归属），每条带 `industry` 覆盖。

模型给的是建议不是裁决；置信「中」必须人工复核；没命中的不要硬套——那些才是项目真特有的部分。新项目反复出现的模式，回头补进 `business`。

## 重跑与裁决

见 `references/rerun.md`：重跑流程、`id-map.json` 的编号稳定性、`--decide` / `--resolve` 两条裁决命令、`closes: false` 的用法、裁决粘性。

## 产物

默认 12 个文件，有流程图 13 个（数量见 `rules.json` 的 `artifacts`）。

| 层级 | 文件 |
|---|---|
| 交付物 | `review.md` |
| 事实源 | `relation.json`、`issues.json`、`data-map.json`、`flows.json` |
| 中间物 | `source.md`、`inventory.json`、`id-map.json` |
| 模型盘点 | `models.json` |
| 统计与索引 | `stats.json`、`index.json`、`manifest.json` |
| 流程图（0～1） | `flow.html` |
| 引用基座 | `rendered/`（只有渲染型才有，不可删） |

**不入交付**：`_` 开头的临时脚本、`audit.json` 一类自检中间结果。

## 常见错误

| 现象 | 原因 | 纠正 |
|---|---|---|
| 一个页面 = 一个模块 | 按页面切分 | 按业务能力切分，页面只作证据位置 |
| 弹窗字段挂在列表模型上 | 图省事拍平 | 弹窗成层，字段进弹窗内的模型 |
| 枚举值写成了示例里的三个名字 | 把 mock 当约束 | 只有说明文字与控件属性才算约束 |
| 一堆 2 分却没有 `quots` | 凭印象打分 | 无锚点一律降为 1 |
| 明确度 90% 但开不了工 | 只看单值 | 必须同时看 P0 阻断与缺失模型 |
| 同一字段两个编号 | 边打分边改结构 | 改结构回 S2，重跑编号 |

## 文件

```
prd-check/
├── SKILL.md                 本文件（流程）
├── references/
│   ├── rules.json           所有阈值与判据（唯一来源）
│   ├── decision-model.json  默认答案库
│   ├── scoring.md           E/C/X 三维与反膨胀规则
│   ├── schema.md            字段、枚举、各文件格式
│   ├── extraction.md        抽取规则与容器识别
│   ├── data-flow.md         业务数据与场景的梳理方法
│   ├── writing.md           结论怎么写
│   └── rerun.md             重跑与裁决
├── scripts/
│   ├── extract.py           原型 → source.md + inventory.json
│   ├── check.py             编号 / 校验 / 统计
│   ├── render_flows.py      流程图
│   └── snapshot.mjs         JS 渲染型快照（可选，需 Node 22+ 与 Edge/Chrome）
└── templates/
    ├── review.md            留痕骨架
    ├── session-output.md    会话结论骨架
    ├── models.json          模型盘点骨架
    ├── data-map.json        业务数据骨架
    ├── flows.json           业务场景骨架
    └── issues.json          问题台账骨架
```
