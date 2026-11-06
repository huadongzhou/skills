# skills
custom common skills

## 技能清单

| 技能 | 用途 | 触发场合 |
|---|---|---|
| [project-stable](skills/project-stable/SKILL.md) | 项目五文档基建：初始化/更新/同步仓库根目录的 AGENTS.md、PRODUCT.md、DESIGN.md、TODO.md、PROMPT.md | 搭建全新项目、旧项目接入 Vibe Coding、生成或反哺任一份上下文文档 |
| [domain-recon](skills/domain-recon/SKILL.md) | 领域侦察：进入陌生领域前建立「前置知识 + 领域知识 + 历史线」三层理解，产出可支撑决策的领域简报 | "先了解一下 X"、"X 是怎么回事"、"帮我调研 X"、要进入某行业/技术方向、选型/架构/尽调前的补课 |

`domain-recon` 按**不可逆性 × 不熟悉度 × 影响面**分三档（L1 快扫 / L2 标准侦察 / L3 全景档案），带来源置信度纪律、受监管领域免责声明，以及"关系与流程必须出可渲染的图（Mermaid），不接受 ASCII 字符画"的图示规范。

## 安装

```bash
npx skills add huadongzhou/skills --list   # 先列出可安装技能，验证格式
npx skills add huadongzhou/skills          # 安装全部
npx skills add huadongzhou/skills/skills/domain-recon   # 只装一个
```

发布与目录约定见 [skills.sh 发布指南](skills-sh-发布指南.md)。
