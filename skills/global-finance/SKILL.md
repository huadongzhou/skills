---
name: global-finance
description: 全球金融量化风向日报：覆盖全球主要股指、代表性基金/ETF、中美国债收益率及宏观风向标（黄金/原油/美元指数/人民币汇率/VIX），按日/月/年同比（1D/1M/YoY/YTD）全量化计算，自动识别风险信号与跨资产传染，结合风向应对姿态与三情景未来推演每日产出单文件可离线查看的图文 HTML 风向报告。当用户说「生成今天的全球金融报告」「看看今天全球市场风向」「量化一下股债基近期波动」「跑一遍 global-finance」或要求按日/月/年同比跟踪金融风险与未来预估时使用。不适用于：个股荐股/买卖点指导、实盘交易下单、财报精读或财务审计。
---

# global-finance — 全球金融量化风向日报

> 回答三件事：**今天全球金融市场发生了什么（日/月/年同比与 52 周分位全量化）、风险在哪（信号灯与跨资产传染）、接下来怎么演（风向应对姿态与三情景推演）**。
> 对象：默认资产池中的全球主要股指、代表性基金/ETF、中美国债收益率与宏观风向标（见 `references/assets.json`）。
> 产出：每日单文件自包含图文 HTML 报告（`reports/global-finance/<YYYY-MM-DD>/<YYYY-MM-DD>-global-finance.html`）及配套结构化事实文件。
>
> 本文只写主流程与边界，细则与阈值只引用：
>
> | 要查什么 | 看哪里 |
> |---|---|
> | 默认监控标的与数据源映射（唯一来源） | `references/assets.json` |
> | 窗口天数、风险阈值、覆盖率门槛与产物清单（唯一来源） | `references/rules.json` |
> | 日/月/年同比公式、bp 口径、风险信号与风向判定 | `references/metrics-and-risk.md` §1–§3 |
> | 风向应对姿态、未来三情景推演、催化日历与合规免责要求 | `references/forecast-guide.md` §1–§4 |
> | HTML 页面区块、配色切换、图表选型与验收红线 | `references/html-spec.md` §1–§3 |

## 0. 一页速查

```text
S0 定日期与工作目录 ─► S1 脚本优先拉数（fetch_data.py）─► [缺失过多？] ──► 联网补数（或过停点 C1）
                                                              │
                                                              ▼
S2 量化计算与风险判定（analyze.py）─► S3 撰写姿态分析与三情景推演（analysis.json）
                                                              │
                                                              ▼
                                     S4 渲染单文件 HTML（render_html.py）─► S5 核验交付
```

| 问题 | 答案 |
|---|---|
| 数据怎么来 | 脚本优先（`fetch_data.py` 调 FRED / AkShare / Yahoo 公开接口），单标的失败再由 Agent 联网补齐；仍拿不到记 `unavailable`（§2.1） |
| 数字谁来算 | 全部由 `scripts/analyze.py` 计算并写入 `metrics.json`，**禁止**手工心算或凭记忆补数（§5） |
| 每日产出什么 | 1 份离线可读的单文件 HTML（8 标的速览条 + 红绿配色切换 + 应对姿态 + 跨周期热力矩阵 + 交互柱状图 + 52 周分位表 + 风险矩阵 + 三情景推演）+ 3 份 JSON 事实文件（§4） |
| 给不给买卖建议 | **禁止**荐股、喊单或承诺收益，只给量化风向姿态与三情景推演并附合规免责声明（§5） |

## 1. 范围与入口

### 1.1 入口

| 入口 | 用户信号 | 走哪几步 |
|---|---|---|
| **每日完整风向报告（默认）** | 「生成今天全球金融报告」「跑一遍 global-finance」「看看全球股债基风向」 | S0 → S1 → S2 → S3 → S4 → S5 |
| **自定义标的扩展报告** | 「在日报里加上恒生科技 / 比特币 / 某只 ETF」 | 先在 S0 确认临时追加标的，再走 S1–S5（不改写技能默认 `assets.json`，除非用户明确要求） |
| **仅重渲染 HTML** | 「我改了 analysis.json，重新出一下 HTML」「调整一下文案重跑报告」 | 跳过 S1–S2，直接走 S4 → S5 |

### 1.2 不适用

| 情形 | 去哪 |
|---|---|
| 单个股票深度基本面研究、财报拆解或估值建模 | 交由专门的个股研究或财务分析流程 |
| 明确要求给出买卖点、仓位指令或收益保证 | 拒绝给出投资建议，转为本技能的客观量化风向与三情景推演 |
| 实盘券商接口下单、账户持仓同步 | 不执行，本技能只做公开市场量化风向研究 |

### 1.3 做到哪算完

- `raw-data.json` 中每个默认标的都有明确 `status`（`ok` / `closed` / `unavailable`），有效覆盖率 ≥ `rules.json` 的 `data_quality.min_coverage_pct`（或已过停点 C1 获用户放行）。
- `metrics.json` 由 `scripts/analyze.py` 生成，无手算数值；`analysis.json` 中引用的所有点位与涨跌幅与 `metrics.json` 一致，含 `stance_matrix` 与 `today_watchlist`，`scenarios` 恰好 3 条且概率之和为 100%，`disclaimer` 非空。
- `<YYYY-MM-DD>-global-finance.html` 由 `scripts/render_html.py` 生成，无未替换占位符、缺失项渲染为 `N/A`，且已在对话中给出风向总判断与产物路径。

## 2. 口径

### 2.1 数据源优先级与冲突裁决

1. **脚本优先**：始终先运行 `scripts/fetch_data.py` 拉取 `references/assets.json` 全量标的。
2. **缺失补齐**：对 `status == "unavailable"` 的标的，按需通过联网检索官方交易所、央行或权威财经公开数据补填 `raw-data.json`，并将 `source` 标为 `web_search`、填写 `source_url`、顶部 `source_mode` 改为 `mixed`（全靠联网时为 `web_fallback`）。
3. **冲突以谁为准**：同一标的在不同来源存在差异时，按 **官方交易所/央行（FRED、中债网等） > 主流聚合接口（Yahoo / AkShare） > 财经新闻转引** 裁决；仍无法消除差异时取高优先级来源并在 `note` 写明口径差异。
4. **兜底记法**：休市沿用最近交易日并标 `status: "closed"`；脚本与联网均无法取得时必须保持 `status: "unavailable"` 与 `null`，**禁止**使用模型记忆填充数字。

### 2.2 量化、风险与预估口径

- 日 / 月 / 年同比计算口径（价格类 `%` 与国债 `bp`）、风险阈值与跨资产传染判定见 `references/metrics-and-risk.md` §1–§3。
- 风向应对姿态、未来三情景推演、催化事件与免责声明口径见 `references/forecast-guide.md` §1–§4。

## 3. 步骤

`<SKILL>` 指本技能目录的绝对路径；`<DATE>` 为报告日期 `YYYY-MM-DD`；`<OUT_DIR>` 默认为 `reports/global-finance/<DATE>`。

### 3.1 步骤表

| 步 | 做什么 | 产出 | 完成判据 |
|---|---|---|---|
| **S0 定日期与目录** | 确认 `<DATE>`（默认当前本地日期）与 `<OUT_DIR>`；若当日目录已存在，按 §4 决定覆写或归档；若用户临时增减标的，生成临时 `assets` 副本 | 确定的 `<DATE>` 与 `<OUT_DIR>` | 日期与输出目录明确无歧义 |
| **S1 脚本拉数** | 运行 `python3 <SKILL>/scripts/fetch_data.py --date <DATE> --out <OUT_DIR>/raw-data.json`；检查输出中的 `coverage_pct` 与 `unavailable` 列表，对缺失标的尝试联网补齐；覆盖率仍低于 `rules.json` 的 `min_coverage_pct` 时过停点 C1 | `<OUT_DIR>/raw-data.json` | 文件存在且覆盖率达标（或已过 C1 确认） |
| **S2 量化与风险计算** | 运行 `python3 <SKILL>/scripts/analyze.py --raw <OUT_DIR>/raw-data.json --out <OUT_DIR>/metrics.json` | `<OUT_DIR>/metrics.json` | 命令退出码为 0，产出包含 `summary`、`category_summary`、`risk_signals` 与 `items` |
| **S3 撰写分析与预估** | 对照 `metrics.json` 与 `templates/analysis.json`，按 `references/forecast-guide.md` §1–§4 编写 `<OUT_DIR>/analysis.json`（含一句话总判断、核心摘要、风向应对姿态、今日盯盘清单、四大类解读、风险解读、三情景推演、催化日历与免责声明） | `<OUT_DIR>/analysis.json` | JSON 合法，`scenarios` 恰好 3 条且概率和为 100%，`disclaimer` 非空 |
| **S4 渲染每日 HTML** | 运行 `python3 <SKILL>/scripts/render_html.py --metrics <OUT_DIR>/metrics.json --analysis <OUT_DIR>/analysis.json --out <OUT_DIR>/<DATE>-global-finance.html` | `<OUT_DIR>/<DATE>-global-finance.html` | 命令退出码为 0，文件字节数 > 0 且无未替换占位符 |
| **S5 核验交付** | 核对 HTML 是否符合 `references/html-spec.md` §3 验收红线；在对话中汇报风向、综合风险等级、覆盖率与报告路径；若用户要求推送或发布至远端，过停点 C2 | 交付结论 + HTML 文件 | 满足 §1.3 全部条款 |

### 3.2 停点

| # | 位置 | 停下的条件 | 交给用户什么 |
|---|---|---|---|
| C1 | S1 之后 | 脚本拉数加联网补齐后，有效覆盖率仍低于 `rules.json` 的 `min_coverage_pct`（默认 70%） | 已拉到的标的数、缺失标的清单及失败原因；给出倾向（继续生成带 `N/A` 标注的报告，或先排查网络/接口）由用户决定 |
| C2 | S5 之后 | 需要把报告或修改后的 `assets.json` 提交/推送到远程仓库，或发送给外部渠道 | 变更文件清单与目标分支/渠道，经用户确认后再执行 |

### 3.3 失败分支

| # | 触发 | 处理 | 出口 |
|---|---|---|---|
| F1 | 运行环境无外网或公开接口被限流，`fetch_data.py` 全部或部分失败 | 保留已成功标的，对其余标的改用 Agent 联网检索补齐并更新 `source_mode` | 补齐后仍低于覆盖率门槛则进停点 C1 |
| F2 | 未安装 `akshare` 导致 `CN10Y` 无法由脚本拉取 | `fetch_data.py` 自动标记 `CN10Y` 为 `unavailable`，由 Agent 联网检索中债 10 年期国债收益率补齐 | 仍无法取得时保留 `unavailable`（页面显示 `N/A`） |
| F3 | `render_html.py` 校验报错（缺免责声明、情景不足 3 条、概率和不为 100% 或 JSON 语法错误） | 按报错信息修正 `analysis.json` 后重跑 S4 | 连续修正两次仍失败时汇报具体报错交用户定 |
| F4 | 用户要求的特定标的在免费公开接口中不存在 | 告知用户该标的无法自动拉取，询问是否改用相近 ETF/指数替代或手动提供数值 | 按用户回复更新本次输入或跳过该标的 |

## 4. 产出

- **默认目录**：`reports/global-finance/<YYYY-MM-DD>/`（与 `references/rules.json` 的 `artifacts` 一致）。
- **固定文件清单**（共 4 个）：
  1. `raw-data.json`（模板见 `templates/raw-data.json`）
  2. `metrics.json`（由 `scripts/analyze.py` 生成）
  3. `analysis.json`（模板见 `templates/analysis.json`）
  4. `<YYYY-MM-DD>-global-finance.html`（模板见 `templates/report.html`）
- **同日重跑规则**：若当日目录已存在，默认保留原 `raw-data.json` 中已人工补齐的数据或按用户指令重新拉取并覆盖当日产物；不同日期按日期目录自然归档，互不覆盖。

## 5. 边界

- **能动什么**：读取公开行情接口与联网公开财经信息，在工作区 `reports/global-finance/` 下读写每日数据文件与 HTML 报告。
- **不能动什么**：未经用户明确要求，**禁止**修改 `references/assets.json` 与 `references/rules.json`；**禁止**访问任何券商交易接口或执行下单；**禁止**在任何文件中写入 API Key、令牌或明文凭证。
- **硬性纪律**：
  - **禁止**编造行情数字或用训练记忆冒充当日实时数据，缺失项必须显式标 `N/A`。
  - **禁止**在文字解读或预估中给出具体买卖建议、目标收益承诺或喊单措辞；报告底部**必须**保留合规免责声明。
  - 涉及向外部仓库推送或对外分发报告时，**必须**先经停点 C2 获用户确认。

## 附录：技能文件结构

```text
global-finance/
├── SKILL.md                      主流程、口径、停点与边界
├── references/
│   ├── assets.json               默认资产池清单（唯一来源）
│   ├── rules.json                窗口、风险阈值与覆盖率门槛（唯一来源）
│   ├── metrics-and-risk.md       日/月/年同比与风险判定细则
│   ├── forecast-guide.md         应对姿态、三情景推演与合规免责指南
│   └── html-spec.md              单文件 HTML 报告规范
├── scripts/
│   ├── fetch_data.py             脚本优先行情拉取（FRED / AkShare / Yahoo）
│   ├── analyze.py                量化指标与风险信号引擎（零手算）
│   └── render_html.py            单文件交互 HTML 渲染器
└── templates/
    ├── raw-data.json             原始行情骨架
    ├── analysis.json             分析与预估骨架
    └── report.html               自包含 HTML 报告模板
```
