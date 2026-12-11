# skills
custom common skills

## 技能索引

| 技能 | 路径 | 用途 | 触发场合 |
|---|---|---|---|
| [prd-check](skills/prd-check/SKILL.md) | `skills/prd-check` | 需求原型走查：把 PRD / 原型文档 / HTML 原型 / MD 需求说明拆成「模块→层→模型→要素」树，逐节点判定确定性（0 未确定 / 1 暂不确定 / 2 已确定），输出明确度、P0 阻断项与待确认问题及建议方案，并在 `review/` 目录留痕 | 发来原型文件或目录、「看看这份需求还缺什么」、「评审 / 走查这个原型」、「梳理字段和待确认项」、「需求明确度多少」、「跑一遍 prd-check」 |
| [global-finance](skills/global-finance/SKILL.md) | `skills/global-finance` | 全球金融风向报告（量化风向日报）：覆盖全球主要股指、代表性基金/ETF、中美国债收益率及宏观风向标（黄金/原油/美元指数/人民币汇率/VIX），按日/月/年同比（1D/1M/YoY/YTD）全量化计算，自动识别风险信号与跨资产传染，结合风向应对姿态与三情景推演每日产出单文件可离线查看的图文 HTML 报告 | 「生成今天的全球金融报告」、「看看今天全球市场风向」、「量化一下股债基近期波动」、「跑一遍 global-finance」或按日/月/年同比跟踪金融风险与未来预估 |

## 安装

```bash
npx skills@latest add huadongzhou/skills --list   # 先列出可安装技能，验证格式
npx skills@latest add huadongzhou/skills          # 安装全部
npx skills@latest add huadongzhou/skills/skills/prd-check   # 只装一个
```

## 约定

- 技能审查与文档评分口径见 [文档评分机制](文档评分机制.md)；发布与目录约定见 [skills.sh 发布指南](skills-sh-发布指南.md)；上游方法论研究见 [mattpocock-skills-仓库研究.md](mattpocock-skills-仓库研究.md)。
