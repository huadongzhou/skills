# 量化口径与风险判定细则

所有具体数值阈值与窗口长度的唯一来源为 `references/rules.json`，标的清单唯一来源为 `references/assets.json`；本文件只说明计算公式、异常处理与风险归因逻辑。

## 1. 日 / 月 / 年同比计算口径

按资产类型分为「价格/点位类」与「收益率类」，所有计算由 `scripts/analyze.py` 完成，禁止手工心算。

| 类别 | 适用资产 | 日变动（1D） | 月变动（1M） | 年同比（YoY） | 年初至今（YTD） |
|---|---|---|---|---|---|
| 价格 / 点位类 | `equities`、`funds`、`macro`（除 `VIX` 外） | `(close - prev_1d) / prev_1d * 100`（%） | `(close - prev_1m) / prev_1m * 100`（%） | `(close - prev_1y) / prev_1y * 100`（%） | `(close - prev_ytd) / prev_ytd * 100`（%） |
| 收益率类 | `bonds`（`US10Y`、`US2Y`、`CN10Y`） | `(close - prev_1d) * 100`（bp） | `(close - prev_1m) * 100`（bp） | `(close - prev_1y) * 100`（bp） | `(close - prev_ytd) * 100`（bp） |
| 波动率指数 | `VIX` | 同价格类（%），同时在风险判定中直接看 `close` 绝对值 | 同价格类（%） | 同价格类（%） | 同价格类（%） |

**基准日对齐规则**（窗口天数见 `rules.json` 的 `windows`）：
- `prev_1d`：上一有效交易日收盘值。
- `prev_1m`：向前第 `monthly_trading_days` 个有效交易日（默认 21 个交易日，约 1 个自然月）。
- `prev_1y`：向前第 `yearly_trading_days` 个有效交易日（默认 252 个交易日，约 1 个自然年，即年同比 YoY）。
- `prev_ytd`：上一公历年最后一个交易日收盘值。

**缺失与休市处理**：
- 若某市场当日休市，`status` 记 `closed`，沿用最近有效交易日数据并在 `as_of` 标明实际日期。
- 若脚本与联网检索均无法取得某标的，`status` 记 `unavailable`，数值字段填 `null`，报告展示 `N/A`，**禁止用模型记忆估算填补**。
- 当有效覆盖率低于 `rules.json` 的 `data_quality.min_coverage_pct` 时，`analyze.py` 标记 `coverage_warning: true`，流程进入停点。

## 2. 风险信号灯与传染判定

`scripts/analyze.py` 按 `rules.json` 的 `risk_thresholds` 自动产出每条风险信号，每条信号包含 `level`（`high` / `medium`）、`category`、`asset_id`、`metric`、`value` 与 `reason`。

1. **波动率风险（VIX）**：`VIX.close >= high` 判高风险；`>= medium` 判中风险。
2. **权益回撤风险（`equities`）**：任一主要股指日跌幅 `<= equity_daily_drop_pct.high` 或月跌幅 `<= equity_monthly_drop_pct.high` 判高风险；触及 `medium` 阈值判中风险。
3. **利率冲击风险（`bonds`）**：任一国债收益率单日绝对波动 `>= bond_daily_move_bp.high` 或月度绝对波动 `>= bond_monthly_move_bp.high` 判高风险；触及 `medium` 阈值判中风险。
4. **期限利差风险（US10Y - US2Y）**：以 `(US10Y.close - US2Y.close) * 100`（bp）计算；`<= inverted_high` 判倒挂高风险，`<= flat_medium` 判平坦化中风险。
5. **宏观商品与汇率风险（`macro` 中 `XAU`、`WTI`、`DXY`、`USDCNY`）**：单日绝对涨跌幅 `>= macro_daily_move_pct.high` 判高风险；`>= medium` 判中风险。
6. **跨资产传染判定（`contagion`）**：当触发 `high` 或 `medium` 信号的独立资产大类数 `>= contagion_min_categories` 时，标记 `contagion: true`，提示已从单一市场波动演变为跨资产联动。

## 3. 综合风向与综合风险定级

- **综合风险等级**：按 `rules.json` 的 `overall_risk_levels` 判定（高风险 / 中风险 / 低风险）。
- **市场风向（`wind_direction`）**：基于 `equities` 有效标的的月变动均值与综合风险等级共同决定：
  - 综合风险为 `high` 或权益月均值 `<= risk_off_max_equity_1m_avg_pct` → **偏空防御（Risk-Off）**
  - 综合风险为 `low` 且权益月均值 `>= risk_on_min_equity_1m_avg_pct` → **偏暖进攻（Risk-On）**
  - 其余情形 → **中性震荡（Neutral）**
