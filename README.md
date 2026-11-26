# skills
custom common skills

## 技能索引

| 技能 | 路径 | 用途 | 触发场合 |
|---|---|---|---|
| [foundation](skills/foundation/SKILL.md) | `skills/foundation` | 项目入口与落点文档基建：认领并维护 AGENTS.md（入口与文档路由）与 DMS.md（产物落点与生命周期），登记项目自有的其它基础设施文档，结构可反哺回模板 | 梳理／搭建／体检项目文档基建、"文档该放哪"、补 AGENTS.md 或 DMS.md |
| [domain-recon](skills/domain-recon/SKILL.md) | `skills/domain-recon` | 领域侦察：进入陌生领域前建立「前置知识 + 领域知识 + 历史线」三层理解，产出可支撑决策的领域简报 | "先了解一下 X"、"X 是怎么回事"、"帮我调研 X"、要进入某行业/技术方向、选型/架构/尽调前的补课 |

`domain-recon` 按**不可逆性 × 不熟悉度 × 影响面**分三档（L1 快扫 / L2 标准侦察 / L3 全景档案），带来源置信度纪律、受监管领域免责声明，以及"关系与流程必须出可渲染的图（Mermaid），不接受 ASCII 字符画"的图示规范。

## 安装

```bash
npx skills@latest add huadongzhou/skills --list   # 先列出可安装技能，验证格式
npx skills@latest add huadongzhou/skills          # 安装全部
npx skills@latest add huadongzhou/skills/skills/domain-recon   # 只装一个
```

## 约定

- 文档写法判据见 `writing-for-agents` 技能；发布与目录约定见 [skills.sh 发布指南](skills-sh-发布指南.md)；上游方法论研究见 `mattpocock-skills-仓库研究.md`。
