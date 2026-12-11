#!/usr/bin/env python3
"""
全球金融量化计算与风险信号引擎（零手算）
读取 raw-data.json、assets.json、rules.json，计算日/月/年同比、52周区间分位与风险信号灯，输出 metrics.json。
"""

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def calc_delta(curr: Optional[float], prev: Optional[float], is_bond: bool) -> Optional[float]:
    if curr is None or prev is None:
        return None
    if is_bond:
        return round((curr - prev) * 100.0, 2)
    if prev == 0:
        return None
    return round((curr - prev) / prev * 100.0, 2)


def calc_pos_52w(curr: Optional[float], low: Optional[float], high: Optional[float]) -> Optional[float]:
    if curr is None or low is None or high is None or high <= low:
        return None
    pct = (curr - low) / (high - low) * 100.0
    return round(max(0.0, min(100.0, pct)), 1)


def days_between(d1: Optional[str], d2: str) -> Optional[int]:
    if not d1:
        return None
    try:
        dt1 = datetime.strptime(d1[:10], "%Y-%m-%d")
        dt2 = datetime.strptime(d2[:10], "%Y-%m-%d")
        return (dt2 - dt1).days
    except ValueError:
        return None


def mean_or_none(vals: List[Optional[float]]) -> Optional[float]:
    valid = [v for v in vals if v is not None]
    if not valid:
        return None
    return round(sum(valid) / len(valid), 2)


def main() -> int:
    skill_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="计算日/月/年同比、52周分位与风险信号灯，输出 metrics.json")
    parser.add_argument("--raw", type=Path, required=True, help="输入 raw-data.json 路径")
    parser.add_argument("--assets", type=Path, default=skill_root / "references" / "assets.json")
    parser.add_argument("--rules", type=Path, default=skill_root / "references" / "rules.json")
    parser.add_argument("--out", type=Path, required=True, help="输出 metrics.json 路径")
    args = parser.parse_args()

    raw = load_json(args.raw)
    assets_cfg = load_json(args.assets)
    rules = load_json(args.rules)

    report_date = raw.get("report_date", datetime.now().strftime("%Y-%m-%d"))
    stale_warn_days = int(rules.get("data_quality", {}).get("stale_days_warn", 3))
    min_cov = float(rules.get("data_quality", {}).get("min_coverage_pct", 70))
    rt = rules.get("risk_thresholds", {})

    cat_meta = {c["id"]: c for c in assets_cfg.get("categories", [])}
    asset_meta: Dict[str, Dict[str, Any]] = {}
    for c in assets_cfg.get("categories", []):
        for it in c.get("items", []):
            asset_meta[it["id"]] = {**it, "category": c["id"], "category_name": c["name"], "change_unit": c["change_unit"], "unit": c["unit"]}

    computed_items: List[Dict[str, Any]] = []
    by_id: Dict[str, Dict[str, Any]] = {}
    signals: List[Dict[str, Any]] = []

    for item in raw.get("items", []):
        aid = item["id"]
        meta = asset_meta.get(aid, {})
        cat_id = item.get("category") or meta.get("category", "unknown")
        is_bond = cat_id == "bonds"
        change_unit = "bp" if is_bond else "%"

        status = item.get("status", "unavailable")
        close = item.get("close") if status != "unavailable" else None
        c1d = calc_delta(close, item.get("prev_1d"), is_bond)
        c1m = calc_delta(close, item.get("prev_1m"), is_bond)
        c1y = calc_delta(close, item.get("prev_1y"), is_bond)
        cytd = calc_delta(close, item.get("prev_ytd"), is_bond)
        h52 = item.get("high_52w")
        l52 = item.get("low_52w")
        pos_52w = calc_pos_52w(close, l52, h52)

        lag = days_between(item.get("as_of"), report_date)
        stale = lag is not None and lag > stale_warn_days

        rec = {
            "id": aid,
            "category": cat_id,
            "category_name": meta.get("category_name", cat_meta.get(cat_id, {}).get("name", cat_id)),
            "name": item.get("name") or meta.get("name", aid),
            "market": meta.get("market", "GLOBAL"),
            "currency": meta.get("currency", ""),
            "unit": meta.get("unit", ""),
            "change_unit": change_unit,
            "is_inverse_sentiment": aid == "VIX",
            "as_of": item.get("as_of"),
            "status": status,
            "stale": stale,
            "source": item.get("source", "none"),
            "source_url": item.get("source_url", ""),
            "close": close,
            "change_1d": c1d,
            "change_1m": c1m,
            "change_1y": c1y,
            "change_ytd": cytd,
            "high_52w": h52,
            "low_52w": l52,
            "pos_52w_pct": pos_52w,
            "note": item.get("note", ""),
        }
        computed_items.append(rec)
        by_id[aid] = rec

        if status == "unavailable" or close is None:
            continue

        if aid == "VIX":
            vix_r = rt.get("vix", {})
            if close >= float(vix_r.get("high", 25)):
                signals.append({"level": "high", "category": "macro", "asset_id": aid, "metric": "VIX", "value": close, "reason": f"VIX 升至 {close}，高于高风险阈值 {vix_r.get('high', 25)}"})
            elif close >= float(vix_r.get("medium", 18)):
                signals.append({"level": "medium", "category": "macro", "asset_id": aid, "metric": "VIX", "value": close, "reason": f"VIX 处于 {close}，高于警惕阈值 {vix_r.get('medium', 18)}"})
        elif cat_id == "equities":
            eq_d = rt.get("equity_daily_drop_pct", {})
            eq_m = rt.get("equity_monthly_drop_pct", {})
            if c1d is not None and c1d <= float(eq_d.get("high", -2.5)):
                signals.append({"level": "high", "category": "equities", "asset_id": aid, "metric": "1D", "value": c1d, "reason": f"{rec['name']} 单日下跌 {c1d}%，触及高风险回撤线"})
            elif c1d is not None and c1d <= float(eq_d.get("medium", -1.5)):
                signals.append({"level": "medium", "category": "equities", "asset_id": aid, "metric": "1D", "value": c1d, "reason": f"{rec['name']} 单日下跌 {c1d}%，触及中风险回撤线"})
            if c1m is not None and c1m <= float(eq_m.get("high", -8.0)):
                signals.append({"level": "high", "category": "equities", "asset_id": aid, "metric": "1M", "value": c1m, "reason": f"{rec['name']} 月度下跌 {c1m}%，进入深度调整区间"})
            elif c1m is not None and c1m <= float(eq_m.get("medium", -4.0)):
                signals.append({"level": "medium", "category": "equities", "asset_id": aid, "metric": "1M", "value": c1m, "reason": f"{rec['name']} 月度下跌 {c1m}%，短期承压"})
        elif cat_id == "bonds":
            bd_d = rt.get("bond_daily_move_bp", {})
            bd_m = rt.get("bond_monthly_move_bp", {})
            if c1d is not None and abs(c1d) >= float(bd_d.get("high", 15)):
                signals.append({"level": "high", "category": "bonds", "asset_id": aid, "metric": "1D", "value": c1d, "reason": f"{rec['name']} 单日波动 {c1d:+.1f} bp，利率冲击显著"})
            elif c1d is not None and abs(c1d) >= float(bd_d.get("medium", 8)):
                signals.append({"level": "medium", "category": "bonds", "asset_id": aid, "metric": "1D", "value": c1d, "reason": f"{rec['name']} 单日波动 {c1d:+.1f} bp，波动放大"})
            if c1m is not None and abs(c1m) >= float(bd_m.get("high", 40)):
                signals.append({"level": "high", "category": "bonds", "asset_id": aid, "metric": "1M", "value": c1m, "reason": f"{rec['name']} 月度变动 {c1m:+.1f} bp，中枢显著迁移"})
            elif c1m is not None and abs(c1m) >= float(bd_m.get("medium", 20)):
                signals.append({"level": "medium", "category": "bonds", "asset_id": aid, "metric": "1M", "value": c1m, "reason": f"{rec['name']} 月度变动 {c1m:+.1f} bp，趋势偏离常态"})
        elif cat_id == "macro":
            mc_d = rt.get("macro_daily_move_pct", {})
            if c1d is not None and abs(c1d) >= float(mc_d.get("high", 3.0)):
                signals.append({"level": "high", "category": "macro", "asset_id": aid, "metric": "1D", "value": c1d, "reason": f"{rec['name']} 单日波动 {c1d:+.2f}%，出现剧烈异动"})
            elif c1d is not None and abs(c1d) >= float(mc_d.get("medium", 1.8)):
                signals.append({"level": "medium", "category": "macro", "asset_id": aid, "metric": "1D", "value": c1d, "reason": f"{rec['name']} 单日波动 {c1d:+.2f}%，波动偏高"})

    us10 = by_id.get("US10Y", {}).get("close")
    us2 = by_id.get("US2Y", {}).get("close")
    spread_10y_2y_bp: Optional[float] = None
    if us10 is not None and us2 is not None:
        spread_10y_2y_bp = round((us10 - us2) * 100.0, 1)
        sp_r = rt.get("yield_spread_10y_2y_bp", {})
        if spread_10y_2y_bp <= float(sp_r.get("inverted_high", -10)):
            signals.append({"level": "high", "category": "bonds", "asset_id": "US10Y-US2Y", "metric": "spread", "value": spread_10y_2y_bp, "reason": f"美债 10Y-2Y 利差为 {spread_10y_2y_bp:+.1f} bp，收益率曲线深度倒挂"})
        elif spread_10y_2y_bp <= float(sp_r.get("flat_medium", 10)):
            signals.append({"level": "medium", "category": "bonds", "asset_id": "US10Y-US2Y", "metric": "spread", "value": spread_10y_2y_bp, "reason": f"美债 10Y-2Y 利差收窄至 {spread_10y_2y_bp:+.1f} bp，曲线偏平坦"})

    total = len(computed_items)
    available = sum(1 for r in computed_items if r["status"] in ("ok", "closed") and r["close"] is not None)
    coverage_pct = round(available / total * 100.0, 1) if total else 0.0

    cat_summary: Dict[str, Dict[str, Any]] = {}
    for c in assets_cfg.get("categories", []):
        cid = c["id"]
        c_items = [r for r in computed_items if r["category"] == cid and r["status"] in ("ok", "closed") and not r["is_inverse_sentiment"]]
        cat_summary[cid] = {
            "name": c["name"],
            "change_unit": c["change_unit"],
            "count": len(c_items),
            "avg_1d": mean_or_none([r["change_1d"] for r in c_items]),
            "avg_1m": mean_or_none([r["change_1m"] for r in c_items]),
            "avg_1y": mean_or_none([r["change_1y"] for r in c_items]),
            "avg_ytd": mean_or_none([r["change_ytd"] for r in c_items]),
        }

    high_cnt = sum(1 for s in signals if s["level"] == "high")
    med_cnt = sum(1 for s in signals if s["level"] == "medium")
    signal_cats = {s["category"] for s in signals}
    contagion = len(signal_cats) >= int(rt.get("contagion_min_categories", 2))

    rl = rules.get("overall_risk_levels", {})
    if high_cnt >= int(rl.get("high", {}).get("min_high_signals", 2)) or (contagion and high_cnt >= 1 and rl.get("high", {}).get("or_contagion_high", True)):
        overall_risk = "high"
        overall_risk_label = rl.get("high", {}).get("label", "高风险（防御）")
    elif high_cnt >= int(rl.get("medium", {}).get("min_high_signals", 1)) or med_cnt >= int(rl.get("medium", {}).get("min_medium_signals", 3)):
        overall_risk = "medium"
        overall_risk_label = rl.get("medium", {}).get("label", "中风险（警惕）")
    else:
        overall_risk = "low"
        overall_risk_label = rl.get("low", {}).get("label", "低风险（常态）")

    eq_1m_avg = cat_summary.get("equities", {}).get("avg_1m")
    wd = rules.get("wind_direction", {})
    if overall_risk == "high" or (eq_1m_avg is not None and eq_1m_avg <= float(wd.get("risk_off_max_equity_1m_avg_pct", -1.5))):
        wind_code, wind_label = "risk_off", "偏空防御（Risk-Off）"
    elif overall_risk == "low" and eq_1m_avg is not None and eq_1m_avg >= float(wd.get("risk_on_min_equity_1m_avg_pct", 1.5)):
        wind_code, wind_label = "risk_on", "偏暖进攻（Risk-On）"
    else:
        wind_code, wind_label = "neutral", "中性震荡（Neutral）"

    metrics = {
        "report_date": report_date,
        "generated_at": raw.get("generated_at"),
        "source_mode": raw.get("source_mode", "script"),
        "coverage": {
            "total": total,
            "available": available,
            "unavailable": total - available,
            "coverage_pct": coverage_pct,
            "coverage_warning": coverage_pct < min_cov,
            "min_coverage_pct": min_cov,
        },
        "summary": {
            "wind_code": wind_code,
            "wind_label": wind_label,
            "overall_risk": overall_risk,
            "overall_risk_label": overall_risk_label,
            "high_signal_count": high_cnt,
            "medium_signal_count": med_cnt,
            "contagion": contagion,
            "contagion_categories": sorted(signal_cats),
            "us_10y_2y_spread_bp": spread_10y_2y_bp,
            "vix_close": by_id.get("VIX", {}).get("close"),
        },
        "category_summary": cat_summary,
        "risk_signals": signals,
        "items": computed_items,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(metrics, f, ensure_ascii=False, indent=2)

    print(json.dumps({
        "out": str(args.out),
        "coverage_pct": coverage_pct,
        "wind_label": wind_label,
        "overall_risk_label": overall_risk_label,
        "high_signals": high_cnt,
        "medium_signals": med_cnt,
        "contagion": contagion,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
