"""Reproducible synthetic association checks; no private records or model calls."""

from __future__ import annotations

import argparse
import hashlib
import json
import platform
from pathlib import Path

from healthzip.analytics.body_questions import sleep_sdnn_associations
from tests.science.test_repair_association_training import association_inputs


def summarize(result):
    return {
        "status": result["status"],
        "groups": [{
            "status": g["status"], "direction": g["direction"],
            "coefficient_ms_per_sleep_hour": g.get("coefficient"), "interval": g.get("interval"),
            "reason": g.get("reason"), "paired_dates": g["identity"]["paired_dates"],
            "scope": g["identity"]["date_range"], "identity": g["identity"],
            "max_gap_days": g.get("diagnostics", {}).get("max_gap_days"),
        } for g in result["groups"]],
        "unmatched_count": len(result["unmatched"]),
        "unmatched_reasons": result["coverage"]["unmatched_reasons"],
    }


def validate():
    results = {}
    for label, coefficient, expected in (
        ("positive", 4.3, "positive"), ("negative", -3.7, "negative"),
        ("zero", 0, "uncertain"),
    ):
        episodes, points = association_inputs(coefficient)
        result = sleep_sdnn_associations(episodes, points, timezone_name="Asia/Shanghai")
        group = result["groups"][0]
        assert group["status"] == "estimated" and group["direction"] == expected
        assert abs(group["coefficient"] - coefficient) < .3
        results[label] = {"known_synthetic_coefficient": coefficient, **summarize(result)}
    episodes, points = association_inputs(4.3, time_trend=True)
    result = sleep_sdnn_associations(episodes, points, timezone_name="Asia/Shanghai")
    assert result["groups"][0]["status"] == "descriptive_only"
    assert "时间" in result["groups"][0]["reason"]
    results["time_confounding"] = summarize(result)
    episodes, points = association_inputs(-3.7)
    stream, days = next(iter(points.items()))
    retained = [p for i, p in enumerate(days) if i % 13 not in {3, 4, 5}]
    result = sleep_sdnn_associations(episodes, {stream: retained}, timezone_name="Asia/Shanghai")
    assert result["groups"][0]["direction"] == "negative"
    assert result["groups"][0]["diagnostics"]["max_gap_days"] == 4
    results["structured_missingness"] = summarize(result)
    unknown = (stream[0], stream[1], "context:posture-only", stream[3])
    result = sleep_sdnn_associations(episodes, {unknown: retained}, timezone_name="Asia/Shanghai")
    assert result["groups"][0]["status"] == "descriptive_only"
    assert len(result["groups"][0]["pairs"]) == len(retained)
    results["unknown_protocol"] = summarize(result)
    conflicts = [{**e, "protocol": (source, "sleep device", "declared", "1"),
                  "episode_id": source + e["episode_id"]}
                 for e in episodes for source in ("synthetic-sleep-A", "synthetic-sleep-B")]
    result = sleep_sdnn_associations(conflicts, points, timezone_name="Asia/Shanghai")
    assert not result["groups"] and len(result["unmatched"]) == len(days)
    results["multiple_sleep_sources"] = summarize(result)
    root = Path(__file__).resolve().parents[1]
    files = ("src/healthzip/analytics/body_questions.py", "src/healthzip/analytics/body_metrics.py",
             "src/healthzip/science/calendar_trend.py", "tests/science/test_product_period_context.py",
             "tests/science/test_repair_association_training.py", "tools/product_association_validation.py")
    return {
        "verification_scope": "simulation_only",
        "verified": "指定合成记录中的条件关联方向、时间混淆及资料不足时的降级；不是独立支持票数。",
        "not_validated": ["人体效度", "当前设备的个人误差", "个人预测误差", "训练处方"],
        "privacy": "合成记录；未读私人数据库；无网络/外部模型。",
        "model": "SDNN 与经过时间、已记录睡眠事件时长；按实际日间隔处理残差相关。",
        "unadjusted_factors": ["实际训练", "压力", "感染", "其他未观测生活因素"],
        "python": platform.python_version(),
        "source_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in files},
        "scenarios": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    receipt = validate()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"scenarios": len(receipt["scenarios"]), "status": "passed",
                      "scope": receipt["verification_scope"]}, ensure_ascii=False))


if __name__ == "__main__":
    main()
