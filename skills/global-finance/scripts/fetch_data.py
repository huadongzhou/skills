#!/usr/bin/env python3
"""
全球金融行情拉取脚本（脚本优先模式）
支持免费公开接口：FRED CSV、Yahoo Finance Chart API、可选 AkShare。
无强制第三方依赖；单标的失败自动记为 unavailable 并保留原因，供 Agent 联网兜底。
"""

import argparse
import csv
import io
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

USER_AGENT = "Mozilla/5.0 (compatible; GlobalFinanceSkill/1.0)"


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def http_get_text(url: str, timeout: int = 15) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def extract_windows(
    series: List[Tuple[str, float]],
    report_date: str,
    w_1d: int,
    w_1m: int,
    w_1y: int,
) -> Optional[Dict[str, Any]]:
    """从按日期升序排列的 [(YYYY-MM-DD, close), ...] 提取基准点位与 52 周高低区间。"""
    filtered = [(d, v) for d, v in series if d <= report_date and v is not None]
    if not filtered:
        return None
    latest_date, latest_val = filtered[-1]
    n = len(filtered)

    def get_back(steps: int) -> Optional[float]:
        idx = n - 1 - steps
        return filtered[idx][1] if idx >= 0 else None

    target_year = int(latest_date[:4])
    prev_year_vals = [v for d, v in filtered if int(d[:4]) < target_year]
    prev_ytd = prev_year_vals[-1] if prev_year_vals else None

    tail_52w = [v for _, v in filtered[max(0, n - w_1y):]]
    high_52w = round(max(tail_52w), 4) if tail_52w else None
    low_52w = round(min(tail_52w), 4) if tail_52w else None

    return {
        "as_of": latest_date,
        "close": round(latest_val, 4),
        "prev_1d": round(get_back(w_1d), 4) if get_back(w_1d) is not None else None,
        "prev_1m": round(get_back(w_1m), 4) if get_back(w_1m) is not None else None,
        "prev_1y": round(get_back(w_1y), 4) if get_back(w_1y) is not None else None,
        "prev_ytd": round(prev_ytd, 4) if prev_ytd is not None else None,
        "high_52w": high_52w,
        "low_52w": low_52w,
    }


def fetch_fred(series_id: str, timeout: int) -> Tuple[List[Tuple[str, float]], str]:
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={urllib.parse.quote(series_id)}"
    text = http_get_text(url, timeout=timeout)
    reader = csv.reader(io.StringIO(text))
    rows: List[Tuple[str, float]] = []
    header = next(reader, None)
    if not header or len(header) < 2:
        raise ValueError("FRED CSV 格式异常")
    for row in reader:
        if len(row) < 2 or not row[0] or row[1] in ("", "."):
            continue
        try:
            rows.append((row[0].strip(), float(row[1])))
        except ValueError:
            continue
    rows.sort(key=lambda x: x[0])
    return rows, url


def fetch_yahoo(symbol: str, scale: float, timeout: int) -> Tuple[List[Tuple[str, float]], str]:
    encoded = urllib.parse.quote(symbol, safe="")
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=2y&interval=1d"
    data = json.loads(http_get_text(url, timeout=timeout))
    result = data.get("chart", {}).get("result")
    if not result:
        err = data.get("chart", {}).get("error")
        raise ValueError(f"Yahoo 返回空结果: {err}")
    node = result[0]
    timestamps = node.get("timestamp") or []
    closes = (node.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
    rows: List[Tuple[str, float]] = []
    for ts, c in zip(timestamps, closes):
        if c is None:
            continue
        d = datetime.fromtimestamp(ts, tz=timezone.utc).strftime("%Y-%m-%d")
        rows.append((d, float(c) * scale))
    rows.sort(key=lambda x: x[0])
    return rows, f"https://finance.yahoo.com/quote/{encoded}"


def fetch_akshare_cn10y() -> Tuple[List[Tuple[str, float]], str]:
    import akshare as ak  # type: ignore

    df = ak.bond_zh_us_rate()
    date_col = "日期"
    val_col = "中国国债收益率10年"
    rows: List[Tuple[str, float]] = []
    for _, r in df.iterrows():
        val = r.get(val_col)
        if val is None or str(val) in ("", "nan", "None"):
            continue
        rows.append((str(r[date_col])[:10], float(val)))
    rows.sort(key=lambda x: x[0])
    return rows, "https://akshare.akfamily.xyz/data/bond/bond.html"


def fetch_item(
    item: Dict[str, Any],
    category_id: str,
    report_date: str,
    windows: Dict[str, int],
    timeout: int,
) -> Dict[str, Any]:
    errors: List[str] = []
    w_1d = int(windows.get("daily_trading_days", 1))
    w_1m = int(windows.get("monthly_trading_days", 21))
    w_1y = int(windows.get("yearly_trading_days", 252))

    if item.get("fred"):
        try:
            series, url = fetch_fred(item["fred"], timeout=timeout)
            win = extract_windows(series, report_date, w_1d, w_1m, w_1y)
            if win:
                status = "ok" if win["as_of"] == report_date else "closed"
                return {
                    "id": item["id"],
                    "category": category_id,
                    "name": item["name"],
                    "status": status,
                    "source": "fred",
                    "source_url": url,
                    "note": "" if status == "ok" else f"截至最近有效交易日 {win['as_of']}",
                    **win,
                }
        except Exception as exc:
            errors.append(f"fred:{exc}")

    if item.get("akshare") == "bond_zh_us_rate":
        try:
            series, url = fetch_akshare_cn10y()
            win = extract_windows(series, report_date, w_1d, w_1m, w_1y)
            if win:
                status = "ok" if win["as_of"] == report_date else "closed"
                return {
                    "id": item["id"],
                    "category": category_id,
                    "name": item["name"],
                    "status": status,
                    "source": "akshare",
                    "source_url": url,
                    "note": "" if status == "ok" else f"截至最近有效交易日 {win['as_of']}",
                    **win,
                }
        except Exception as exc:
            errors.append(f"akshare:{exc}")

    if item.get("yahoo"):
        scale = float(item.get("yahoo_scale", 1.0))
        try:
            series, url = fetch_yahoo(item["yahoo"], scale=scale, timeout=timeout)
            win = extract_windows(series, report_date, w_1d, w_1m, w_1y)
            if win:
                status = "ok" if win["as_of"] == report_date else "closed"
                return {
                    "id": item["id"],
                    "category": category_id,
                    "name": item["name"],
                    "status": status,
                    "source": "yahoo",
                    "source_url": url,
                    "note": "" if status == "ok" else f"截至最近有效交易日 {win['as_of']}",
                    **win,
                }
        except Exception as exc:
            errors.append(f"yahoo:{exc}")

    return {
        "id": item["id"],
        "category": category_id,
        "name": item["name"],
        "as_of": None,
        "status": "unavailable",
        "source": "none",
        "source_url": "",
        "close": None,
        "prev_1d": None,
        "prev_1m": None,
        "prev_1y": None,
        "prev_ytd": None,
        "high_52w": None,
        "low_52w": None,
        "note": "; ".join(errors) if errors else "未配置可用公开数据源，需联网补齐",
    }


def main() -> int:
    skill_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="拉取全球金融默认资产池行情并输出 raw-data.json")
    parser.add_argument("--assets", type=Path, default=skill_root / "references" / "assets.json")
    parser.add_argument("--rules", type=Path, default=skill_root / "references" / "rules.json")
    parser.add_argument("--date", default=datetime.now().strftime("%Y-%m-%d"), help="报告日期 YYYY-MM-DD")
    parser.add_argument("--out", type=Path, required=False, help="输出 raw-data.json 路径")
    parser.add_argument("--timeout", type=int, default=15, help="单次请求超时秒数")
    parser.add_argument("--validate-assets", action="store_true", help="仅校验 assets.json 与 rules.json 格式")
    args = parser.parse_args()

    assets_cfg = load_json(args.assets)
    rules_cfg = load_json(args.rules)

    total_items = sum(len(cat.get("items", [])) for cat in assets_cfg.get("categories", []))
    if args.validate_assets:
        print(json.dumps({
            "status": "ok",
            "categories": len(assets_cfg.get("categories", [])),
            "total_assets": total_items,
            "windows": rules_cfg.get("windows"),
        }, ensure_ascii=False, indent=2))
        return 0

    if not args.out:
        parser.error("非 --validate-assets 模式下必须指定 --out")

    windows = rules_cfg.get("windows", {})
    results: List[Dict[str, Any]] = []
    for cat in assets_cfg.get("categories", []):
        cat_id = cat["id"]
        for item in cat.get("items", []):
            results.append(fetch_item(item, cat_id, args.date, windows, args.timeout))

    ok_count = sum(1 for r in results if r["status"] in ("ok", "closed"))
    payload = {
        "report_date": args.date,
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source_mode": "script",
        "items": results,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    print(json.dumps({
        "out": str(args.out),
        "total": len(results),
        "fetched": ok_count,
        "unavailable": len(results) - ok_count,
        "coverage_pct": round(ok_count / len(results) * 100, 1) if results else 0.0,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
