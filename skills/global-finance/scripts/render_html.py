#!/usr/bin/env python3
"""
每日 HTML 风向报告渲染脚本
将 metrics.json 与 analysis.json 注入 templates/report.html，产出零外部依赖的单文件 HTML。
"""

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict


def load_json(path: Path) -> Dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def parse_prob(val: Any) -> float:
    m = re.search(r"(\d+(?:\.\d+)?)", str(val or ""))
    if not m:
        raise ValueError(f"情景概率格式无效: {val}")
    return float(m.group(1))


def validate_inputs(metrics: Dict[str, Any], analysis: Dict[str, Any]) -> None:
    if not analysis.get("headline"):
        raise ValueError("analysis.json 缺少 headline")
    if not analysis.get("disclaimer"):
        raise ValueError("analysis.json 缺少合规免责声明 disclaimer")
    scenarios = analysis.get("scenarios") or []
    if len(scenarios) != 3:
        raise ValueError(f"analysis.json 的 scenarios 必须包含 3 个情景（基准/乐观/悲观），当前为 {len(scenarios)} 个")
    prob_sum = sum(parse_prob(s.get("probability")) for s in scenarios)
    if abs(prob_sum - 100.0) > 0.5:
        raise ValueError(f"analysis.json 的 scenarios 概率之和必须为 100%，当前为 {prob_sum}%")
    if not metrics.get("items"):
        raise ValueError("metrics.json 缺少 items")


def main() -> int:
    skill_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="渲染全球金融每日 HTML 风向报告")
    parser.add_argument("--metrics", type=Path, required=True, help="输入 metrics.json 路径")
    parser.add_argument("--analysis", type=Path, required=True, help="输入 analysis.json 路径")
    parser.add_argument("--template", type=Path, default=skill_root / "templates" / "report.html")
    parser.add_argument("--out", type=Path, required=True, help="输出 HTML 文件路径")
    args = parser.parse_args()

    metrics = load_json(args.metrics)
    analysis = load_json(args.analysis)
    validate_inputs(metrics, analysis)

    template = args.template.read_text(encoding="utf-8")
    payload = json.dumps({"metrics": metrics, "analysis": analysis}, ensure_ascii=False)
    safe_payload = payload.replace("</", "<\\/")

    report_date = metrics.get("report_date") or analysis.get("report_date") or "unknown"
    html = template.replace("{{REPORT_DATE}}", str(report_date)).replace("{{REPORT_DATA}}", safe_payload)

    if "{{REPORT_DATA}}" in html or "{{REPORT_DATE}}" in html:
        raise RuntimeError("HTML 模板中存在未替换占位符")

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(html, encoding="utf-8")

    print(json.dumps({
        "status": "ok",
        "out": str(args.out),
        "bytes": args.out.stat().st_size,
        "report_date": report_date,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
