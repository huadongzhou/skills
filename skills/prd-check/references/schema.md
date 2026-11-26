# 数据结构规范

review 目录下所有文件的字段定义。改结构前先改这里，再改 `check.py`。

## 目录

```
review/<原型名>/
├── source.md        抽取产物：带锚点原文 + 单元索引（extract.py 生成）
├── inventory.json   抽取产物：结构单元与候选容器（extract.py 生成）
├── relation.json    唯一事实源：AST 树
├── data-map.json    业务数据清单：有哪些数据、谁主责、被谁用
├── flows.json       业务场景与数据流转
├── id-map.json      编号注册表（check.py --assign-ids 维护）
├── issues.json      问题台账（人工与模型共同维护）
├── stats.json       统计结果（check.py --stats 生成）
├── index.json       节点索引 + 反向引用（check.py --index 生成）
├── manifest.json    产物清单：角色/生成者/依赖/指纹（check.py --manifest 生成）
└── review.md        留痕文档
```

`source.md`、`inventory.json`、`stats.json`、`index.json`、`manifest.json` 是生成物，**不得手工编辑**；`relation.json`、`data-map.json`、`flows.json`、`issues.json`、`review.md` 是编辑对象。

派生字段一律由脚本回填，不要手写：`path`、`quoteds`（由 quots 反推）、`node.issues`（由 issues.json 的 nodes 反推）、`index.json` 的 `data`/`scenarios`（由 data-map 与 flows 反推）。

## relation.json

```json
{
  "schemaVersion": "1.0",
  "prd": { "name": "订单系统", "source": "...", "analyzedAt": "...", "updatedAt": "..." },
  "tree": {
    "id": "ROOT", "kind": "root", "name": "订单系统",
    "children": []
  }
}
```

`tree` 是虚拟根，不参与打分与统计。

## 节点字段

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `id` | String | 派生 | 由 `--assign-ids` 分配，格式 `D001` / `L001` / `M001` / `F0001` |
| `kind` | String | 是 | `module` / `layer` / `model` / `element` |
| `name` | String | 是 | 中文业务名，同一父节点下不得重名 |
| `path` | String | 派生 | `D001/L002/M001/F0007`，由脚本推导，不手写 |
| `type` | String | 是 | 容器固定 `composite`；要素见下方枚举 |
| `priority` | String | 是 | `P0` / `P1` / `P2`，缺省按 `P1` |
| `certainty` | Number | 是 | `0` / `1` / `2` |
| `certaintyBasis` | Object | 是 | `{ "E": 0-2, "C": 0-2, "X": 0-2 }`，须与 `certainty` 自洽 |
| `source` | String | 是 | `input`（原型原文）/ `relation`（由节点关系推导）/ `user`（用户裁决） |
| `quots` | [String] | 是 | 引用点，见「锚点与引用」；`certainty=2` 时不得为空 |
| `quoteds` | [String] | 派生 | 被引用点，由脚本从所有 `quots` 反推，禁止手写 |
| `evidence` | String | 建议 | ≤50 字原文摘要，`certainty=2` 必填 |
| `missing` | [String] | 建议 | 缺失项名词短语，直接进报告 |
| `issues` | [String] | 可选 | 关联的问题项编号 `ISS-001` |
| `notes` | String | 可选 | 备注，不进报告 |
| `children` | [Object] | 容器必填 | 子节点 |

### 层专属字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `layerKind` | String | `page` / `dialog` / `drawer` / `popover` / `tab` / `panel` / `step` / `region` |
| `triggerBy` | [String] | 触发入口，指向要素编号；`dialog` / `drawer` / `popover` 必填 |
| `modal` | Boolean | 是否阻断式弹层 |

### 模型专属字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `entityKey` | String | 同一业务实体跨层复用同一个键，用于一致性比对 |

## 枚举

**kind**：`module` `layer` `model` `element`（root 仅用于虚拟根）

**要素 type**：
`text` `number` `money` `enum` `datetime` `bool` `relation` `computed` `file` `action` `rule` `state` `permission` `constraint`

其中 `action` `rule` `state` `permission` `constraint` 属横切类，允许直接挂在模块或层下；
`text` `number` `money` `enum` `datetime` `bool` `relation` `computed` `file` 属数据类，**必须归入模型**。

**source**：`input` `relation` `user`

**priority**：`P0` `P1` `P2`

## 允许的父子边

| 父 | 允许子 |
|---|---|
| module | layer / model / element（element 仅限横切类） |
| layer | layer / model / element（同上） |
| model | element |
| element | 无 |

父子边由 `--validate` 强校验，违反即失败。

## 锚点与引用

`quots` 元素只有两种合法形式：

| 形式 | 含义 | 示例 |
|---|---|---|
| `src:<相对路径>#L<行>` 或 `#L<a>-L<b>` | 指向 `source.md` 中标注的原文行 | `src:order.html#L142-L150` |
| `node:<ID>` | 指向另一个节点 | `node:M001` |

建树阶段可写符号引用，`--assign-ids` 会解析成真实编号：

- `quots` 里写 `node:@订单` → 解析为 `node:M001`
- `triggerBy` 里写 `@新建订单` → 解析为 `F0004`

命中 0 个或多个同名节点都会报错，不猜。

`quoteds` 由脚本反推，形如 `["F0011"]`；不要手工维护，改了也会被覆盖。

## id-map.json

```json
{
  "version": 1,
  "counters": { "D": 3, "L": 4, "M": 4, "F": 21 },
  "keys": {
    "module:/订单管理": { "id": "D001", "firstSeen": "...", "status": "active" }
  },
  "tombstones": ["F0032"]
}
```

- 键 = `kind:父编号/归一化名称`，模块的父编号为空。
- 命中即复用编号；新增取 `counters+1`；消失的键默认只提示，加 `--prune` 才标墓碑。
- 墓碑编号永不复用；同名节点回来时会复活原编号。
- **节点改名 = 新编号**。改名会让旧编号进墓碑、新编号进注册表，`review.md` 里按旧编号记录的裁决需要人工迁移——这是刻意的取舍：宁可编号变，也不能把编号错配给另一个业务含义。

## issues.json

```json
{
  "schemaVersion": "1.0",
  "issues": [
    {
      "id": "ISS-001",
      "title": "金额的口径未定义",
      "nodes": ["F0002"],
      "severity": "blocker",
      "observed": "观察到什么（引用原文，不评价）",
      "impact": "不解决会怎样",
      "options": [{ "key": "A", "desc": "方案", "tradeoff": "代价" }],
      "recommend": "A",
      "decision": "",
      "status": "open",
      "createdAt": "2026-11-25T18:40:00+08:00"
    }
  ]
}
```

`severity`：`blocker`（阻断开工）/ `impact`（影响体验或返工）/ `minor`（可后置）
`effort`：`confirm`（一句话问清）/ `decide`（要出规则）/ `redesign`（要改原型）
`blocks`：挡住哪条场景（`SC-xxx`）。标 `blocker` 却说不出的，降级。
**`models.json`**：模型盘点，`models[]` 每项含 `key`、`name`、`status`（`known` / `assumed` / `missing`）。

- `known`：`pages`（层 id）、`data`（BD id）。
- `assumed`：另要 `basis`（假设依据）、`fields`（字段清单）、`why`（原型缺了什么）、`revert`（回退成本）。
- `missing`：另要 `cannotAssume`（为什么连假设都不敢给）。

三态的意义：`known` 是底子，`assumed` 让流程先跑起来，`missing` 才是必须中断的地方。

**`resolution`（必填，open 状态）**：`decide` = 必须人定，`assume` = 可以先按假设走。

- `assume` 必须带 `assumption`：`value`（暂定成什么）、`basis`（依据哪句话/什么惯例）、`risk`（假设错了会怎样）、`revert`（回退成本）。
- `decide` 必须带 `cannotReason`，取值见 `rules.json` 的 `resolution.cannotReasons`。再配一句 `cannotAssume` 说明具体卡在哪。
- **归不进这五类的，就不是硬约束。** 校验器会对归不进去的 `decide` 报 `W-NOCANNOT`——这时候应该改成 `assume` 并给出假设，而不是硬标成堵点。

**判断标准只有一条：假设错了，是不是只改配置或文案？** 是 → `assume`；要改表结构、审批链、对接层 → `decide`。以下几类默认 `decide`：金额与财务口径、权限与审批链、跨系统契约、不可逆操作（报废/删除/发布）、法律法规阈值。

`prd.scope`：本次检查范围，形如 `{"edition": "标准版", "industry": "通用版"}`。缺省表示不限定。
节点上的 `outOfScope: true`：不属于本次范围（行业专版、客户定制、其他版本）。这类节点照常记录，但不计入明确度与 P0 待确认，只在报告里单列数量。

`object`：具体事物——哪个控件、哪个字段、哪句话，带位置。和 `observed`（问题）、`impact`（风险）一起构成三段式，缺一段读者就不知道该看哪儿。
`question`：一句话问法，给清单和会议用。**必须能让没看过原型的人听懂**，例如「出站开关到底能不能关？」而不是「出站同步总开关语义未闭合」。
`status`：`open` / `decided` / `waived`

`decision` 与 `status` 由用户裁决后填写。裁决后同步把相关节点的 `certainty` 置 2、`source` 置 `user`，并在 `review.md` 的裁决记录里追加一行。

## stats.json

```json
{
  "counts": { "module": 3, "layer": 4, "model": 4, "element": 20, "total": 31 },
  "maxDepth": 5,
  "clarity": 68.7,
  "byCertainty": { "0": 2, "1": 9, "2": 20 },
  "unscored": [],
  "p0Blocked": [{ "id": "F0017", "name": "取消订单", "certainty": 0, "missing": ["..."], "issues": ["ISS-002"] }],
  "modules": [{ "id": "D001", "name": "订单管理", "clarity": 76.3, "nodes": 19, "p0Blocked": 3 }],
  "coverage": { "units": 27, "covered": 21, "gaps": [], "unparsed": [] }
}
```

计算口径：

```
权重 w：要素按 P0=3 / P1=2 / P2=1；容器（模块/层/模型）固定 2
明确度 = Σ(w × certainty) / (2 × Σw) × 100
P0 阻断 = priority=P0 且 certainty<2 的节点数（含模块/层/模型容器）
覆盖缺口 = inventory 中 control/column/button/link 未被任何 quots 覆盖的数量
```

覆盖判定有三条护栏，避免指标被稀释或误报：

- 同一标签在 **3 个及以上文件**重复出现的单元（如每个抽屉都有的「文档编号」列）视为平台模板，单列进 `templated`，不计入分母也不计入缺口；
- 行选择框、分页按钮、抽屉底部按钮、纯占位符（「请选择」）不计入；
- **脚本行锚点只做溯源，不进覆盖分母**：`extract.py` 不抽 `<script>`，所以锚在脚本行（`src:x.html#L8117`）的节点在 `source.md` 里查不到原文、也不参与覆盖率统计。这是正常的——它证明的是「这行代码里有这个字段」，不是「这个页面有这个控件」。
- **范围外页面的缺口单独报**：统计时按节点 `quots` 区间剔除，输出「缺口 N（其中 M 处在范围外页面）」。单文件原型里一个模块只建了几个代表节点，区间盖不住整页，剔除会不完整——这种情况在第九节写明「范围外页面缺口未完全剔除」。
- 缺口超过 30 条时，`review.md` 里按容器分组列前 10 组，其余写一句归因——逐条罗列没人会看到第 47 条；
- 单条 `quots` 区间跨行超过 `rules.json` 的 `coverage.bigRangeLines` 会触发 `W-BIGRANGE`——用整页区间可以把覆盖率刷到接近 100%，但那不说明任何问题。

容器权重固定 2，避免一个大模块的边界问题压过它下面几十个字段。`certainty` 缺失按 0 计入并列入 `unscored`，不做分母剔除——剔除会虚高。

## inventory.json（extract.py 产物）

```json
{
  "files": [{ "path": "order-list.html", "kind": "html", "lines": 84, "hash": "sha256:..." }],
  "containers": [{ "id": "C0003", "kind": "dialog", "label": "createordermodal", "anchor": "src:order-list.html#L41" }],
  "units": [{ "id": "U0012", "anchor": "src:order-list.html#L46", "unit": "control", "label": "orderDate", "attrs": { "type": "date", "required": true } }]
}
```

`unit` 取值：`heading` `column` `control` `button` `link` `label` `image`
`containers` 只是候选提示，建树时以业务判断为准。

## data-map.json（业务数据清单）

回答一个问题：**这个系统里有哪些数据，哪些是基础数据，谁主责，被谁用。**

```json
{
  "schemaVersion": "1.0",
  "generatedAt": "2026-11-25T19:30:00+08:00",
  "records": [
    {
      "id": "BD-001",
      "name": "物料类型",
      "category": "master",
      "owner": "PLM",
      "persistence": "main",
      "keys": ["类型编码"],
      "nodes": ["M013"],
      "dependsOn": ["BD-003"],
      "volume": "约 24 条",
      "certainty": 1,
      "missing": ["PLM 与本应用的字段级归属"],
      "notes": "本应用维护归属应用与回同步，SN 管理由 PLM 管控"
    }
  ]
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | `BD-001`，三位序号，稳定不复用 |
| `name` | 是 | 中文业务名，全局唯一 |
| `category` | 是 | `master` 主数据 / `dictionary` 字典 / `config` 配置参数 / `document` 业务单据 / `log` 流水 |
| `owner` | 是 | 主责系统：`本应用` 或外部系统名（PLM / EAM / MES / 平台） |
| `persistence` | 是 | `main` 本应用主存 / `snapshot` 只读快照 / `index` 仅留索引 |
| `keys` | 是 | 业务主键，用于判定唯一性是否说清 |
| `nodes` | 是 | 对应的模型节点编号，至少一个 |
| `dependsOn` | 否 | 依赖的其它 BD 编号；不允许成环 |
| `volume` | 否 | 量级，用于判断分页与性能需求 |
| `certainty` | 是 | 0/1/2，这条数据本身是否说清（口径同判断模型，但不要求 ECX 归因） |
| `missing` | 否 | 缺什么，直接进报告 |
| `notes` | 否 | 补充说明 |

**分类判据**

- `master`：被两种以上业务引用、变更慢、有主责系统。例：物料、设备、物料类型。
- `dictionary`：枚举值集合，供其它数据取值。例：检测项、不良原因。
- `config`：影响系统行为的参数，不是业务实体。例：同步控制策略、接入参数。
- `document`：有生命周期与状态机的业务单据。例：检验单、不合格品单。
- `log`：只追加、不改写。例：同步日志、操作审计。

## flows.json（业务场景与数据流转）

回答另一个问题：**数据怎么走，从一个状态/系统到另一个状态/系统，中间经过谁。**

```json
{
  "schemaVersion": "1.0",
  "scenarios": [
    {
      "id": "SC-001",
      "name": "扫码检验与判定锁定",
      "trigger": "车间扫码或手工新建",
      "actor": ["质检员"],
      "nodes": ["L003", "M003"],
      "steps": [
        { "no": 1, "act": "扫码识别物料与限值方案", "data": ["BD-002", "BD-005"], "from": "QCT", "to": "QCT" },
        { "no": 2, "act": "读取设备测点或手工录入检测值", "data": ["BD-007"], "from": "设备", "to": "QCT" },
        { "no": 3, "act": "判定、生成指纹并锁定", "data": ["BD-010"], "from": "QCT", "to": "QCT" }
      ],
      "states": ["待录入 → 已冻结 → 已关闭"],
      "outputs": ["BD-010"],
      "downstream": ["SC-004"],
      "certainty": 1,
      "missing": ["五维状态的组合规则"],
      "issues": ["ISS-002"]
    }
  ]
}
```

| 字段 | 必填 | 说明 |
|---|---|---|
| `id` | 是 | `SC-001` |
| `name` | 是 | 场景名，用「动词 + 对象」写法，如「不合格品处置」 |
| `trigger` | 是 | 什么触发这个场景 |
| `actor` | 是 | 参与角色 |
| `nodes` | 是 | 落在这个场景的节点（层或模型） |
| `steps` | 是 | ≥2 步；每步含 `act`（动作）、`data`（读写哪些 BD）、`from`/`to`（系统或角色边界） |
| `states` | 否 | 状态流转，写成 `A → B → C` |
| `outputs` | 否 | 产出的 BD |
| `downstream` | 否 | 下游场景编号，形成链路 |
| `certainty` | 是 | 0/1/2 |
| `missing` | 否 | 断点在哪 |
| `issues` | 否 | 关联问题项 |

**拆场景的判据**

1. 一次「触发」到一次「可见结果」算一个场景，不要按页面拆；
2. 跨系统（出站/入站）必须单独成场景——它是最容易漏定义的一类；
3. 有状态机的单据至少要有一个「状态推进」场景；
4. 纯查询（无写入）最多一个场景，不要为每个筛选条件建场景。

**`from` / `to` 的写法**：**只写系统边界词**（`本应用`、`主模块`、`PLM`、`EAM`、`平台`、`设备`、`车间`、`打印机`），不写角色名，也不写页面名。角色放 `actor`。写成「质检员→本应用」会让「跨系统场景数」虚高——统计口径就是数 `from ≠ to` 的步。
